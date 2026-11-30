"""Live mode: run the real ASTRA pipeline (your D:\\ASTRA-repro code) on a new question and stream each step.

Settings (environment variables, all optional):
    ASTRA_REPRO            path to the ASTRA-repro folder           (default D:\\ASTRA-repro)
    LIVE_MODEL             model for live runs                      (default: ASTRA_MODEL from ASTRA-repro\\.env)
    LIVE_DAILY_LIMIT       live questions per day                   (default 50)
    LIVE_DAILY_BUDGET_USD  stop live runs after this spend per day  (default 1.00)
API keys are read by your ASTRA code from ASTRA-repro\\.env; this module never stores or prints them.
"""

import base64
import csv
import io
import json
import re
import os
import queue
import sys
import threading
import time
import uuid

from .query_types import classify

REPRO = os.environ.get("ASTRA_REPRO", r"D:\ASTRA-repro")
DAILY_LIMIT = int(os.environ.get("LIVE_DAILY_LIMIT", "50"))
DAILY_BUDGET = float(os.environ.get("LIVE_DAILY_BUDGET_USD", "1.0"))
USAGE_FILE = os.environ.get("LIVE_USAGE_FILE") or os.path.join(os.path.dirname(__file__), "..", "..", "data", "live_usage.json")
MAX_ROWS, MAX_COLS = 2000, 100
SELECTOR_TABLE_TOKENS = 12000

_uploads: dict = {}
_run_lock = threading.Lock()     # one live run at a time (keeps cost accounting simple and safe)
_usage_lock = threading.Lock()
_modules = None


def _astra():
    """Import the ASTRA code from the repro folder once."""
    global _modules
    if _modules is None:
        if not os.path.isdir(REPRO):
            raise RuntimeError(f"ASTRA code not found at {REPRO} (set ASTRA_REPRO)")
        if REPRO not in sys.path:
            sys.path.insert(0, REPRO)
        import adastr  # noqa: E402
        import model_clients  # noqa: E402
        import run_astra  # noqa: E402
        import run_selector  # noqa: E402
        import table2tree  # noqa: E402
        import treeqa  # noqa: E402
        from astra_config import get_default_llm  # noqa: E402
        _modules = {"adastr": adastr, "treeqa": treeqa, "mc": model_clients, "run_astra": run_astra,
                    "sel": run_selector, "t2t": table2tree, "default_model": get_default_llm}
    return _modules


def live_model():
    return os.environ.get("LIVE_MODEL") or _astra()["default_model"]()


# ----------------------------------------------------------------------------- usage cap

def _today():
    return time.strftime("%Y-%m-%d")


def _load_usage():
    try:
        with open(USAGE_FILE, encoding="utf-8") as f:
            u = json.load(f)
    except (OSError, ValueError):
        u = {}
    if u.get("date") != _today():
        u = {"date": _today(), "runs": 0, "cost_usd": 0.0, "log": []}
    return u


def _save_usage(u):
    os.makedirs(os.path.dirname(USAGE_FILE), exist_ok=True)
    with open(USAGE_FILE, "w", encoding="utf-8") as f:
        json.dump(u, f, ensure_ascii=False, indent=1)


def status():
    out = {"limit": DAILY_LIMIT, "budget_usd": DAILY_BUDGET, "repro": REPRO}
    with _usage_lock:
        u = _load_usage()
    out.update({"used_today": u["runs"], "spent_today_usd": round(u["cost_usd"], 4), "busy": _run_lock.locked()})
    try:
        m = _astra()
        out["model"] = live_model()
        try:
            m["mc"].OpenaimodelClient(out["model"])  # validates that a key is configured, without calling the API
            out["available"] = True
        except Exception as e:
            out["available"] = False
            out["reason"] = f"API key not configured for {out['model']}: {str(e)[:160]}"
    except Exception as e:
        out["available"] = False
        out["reason"] = str(e)[:300]
    return out


# ----------------------------------------------------------------------------- uploads

def _trim(grid):
    grid = [[("" if c is None else str(c).strip()) for c in row[:MAX_COLS]] for row in grid[:MAX_ROWS]]
    while grid and not any(grid[-1]):
        grid.pop()
    width = max((max((i + 1 for i, c in enumerate(r) if c), default=0) for r in grid), default=0)
    return [r[:width] + [""] * (width - len(r[:width])) for r in grid]


def parse_upload(name: str, content_b64: str):
    data = base64.b64decode(content_b64)
    if len(data) > 5 * 1024 * 1024:
        raise ValueError("file is larger than 5 MB")
    low = name.lower()
    if low.endswith(".csv") or low.endswith(".tsv"):
        for enc in ("utf-8-sig", "gbk", "latin-1"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        grid = list(csv.reader(io.StringIO(text), delimiter="\t" if low.endswith(".tsv") else ","))
    elif low.endswith((".xlsx", ".xlsm")):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        ws = wb.active
        grid = [[c for c in row] for row in ws.iter_rows(values_only=True)]
        for rng in ws.merged_cells.ranges:  # fill merged cells so every header cell carries its label
            v = ws.cell(rng.min_row, rng.min_col).value
            for r in range(rng.min_row, rng.max_row + 1):
                for c in range(rng.min_col, rng.max_col + 1):
                    if r - 1 < len(grid) and c - 1 < len(grid[r - 1]):
                        grid[r - 1][c - 1] = v
    elif low.endswith(".xls"):
        raise ValueError("old .xls files are not supported: open it in Excel and save as .xlsx")
    else:
        raise ValueError("please upload a .xlsx, .csv or .tsv file")
    grid = _trim(grid)
    if len(grid) < 2 or not grid[0]:
        raise ValueError("the file has no table (need at least a header row and one data row)")
    header_rows = 0
    for row in grid[:6]:
        cells = [c for c in row if c]
        nums = sum(1 for c in cells if c.replace(",", "").replace(".", "", 1).lstrip("-").isdigit())
        if cells and nums / len(cells) < 0.3:
            header_rows += 1
        else:
            break
    uid = uuid.uuid4().hex[:12]
    _uploads[uid] = {"name": name, "grid": grid, "t": time.time()}
    for k in [k for k, v in _uploads.items() if time.time() - v["t"] > 6 * 3600]:  # forget files after 6 h
        _uploads.pop(k, None)
    text = json.dumps(grid, ensure_ascii=False)
    return {"upload_id": uid, "name": name, "n_rows": len(grid), "n_cols": len(grid[0]),
            "header_rows": max(1, header_rows), "approx_tokens": len(text) // 4, "preview": grid[:30]}


# ----------------------------------------------------------------------------- the pipeline

def _sse(obj):
    return "data: " + json.dumps(obj, ensure_ascii=False, default=str) + "\n\n"


def stream(question: str, grid=None, upload_id=None, cached_tree=None, model=None, also_direct=True):
    """Generator of server-sent events. Runs the pipeline in a worker thread."""
    q: "queue.Queue" = queue.Queue()
    question = (question or "").strip()
    if upload_id:
        up = _uploads.get(upload_id)
        if not up:
            yield _sse({"type": "error", "message": "uploaded file expired, please upload it again"})
            return
        grid = up["grid"]
    if not question or not grid:
        yield _sse({"type": "error", "message": "a question and a table are needed"})
        return
    with _usage_lock:
        u = _load_usage()
    if u["runs"] >= DAILY_LIMIT:
        yield _sse({"type": "error", "message": f"today's limit of {DAILY_LIMIT} live questions is reached; replay mode still works"})
        return
    if u["cost_usd"] >= DAILY_BUDGET:
        yield _sse({"type": "error", "message": f"today's live budget of ${DAILY_BUDGET:.2f} is used up; replay mode still works"})
        return
    if not _run_lock.acquire(blocking=False):
        yield _sse({"type": "error", "message": "another live question is running; try again in a minute"})
        return

    def emit(**kw):
        q.put(kw)

    def worker():
        try:
            _pipeline(question, grid, cached_tree, model, also_direct, emit)
        except Exception as e:  # noqa: BLE001
            emit(type="error", message=f"{type(e).__name__}: {str(e)[:300]}")
        finally:
            q.put(None)

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    try:
        yield _sse({"type": "start", "question": question, **classify(question)})
        while True:
            try:
                item = q.get(timeout=15)
            except queue.Empty:
                yield ": keep-alive\n\n"
                continue
            if item is None:
                break
            yield _sse(item)
    finally:
        t.join(timeout=1)
        _run_lock.release()


_CJK = re.compile(r"[\u3400-\u9fff]")


def _to_question_language(mc, model, question, text):
    """ASTRA's tree prompts are written in Chinese (the original authors' prompts), so the model sometimes
    answers an English question in Chinese. For an English question, translate a Chinese answer back to
    English with one short LLM call. Numbers and English text are left untouched."""
    if not text or _CJK.search(question) or not _CJK.search(str(text)):
        return text
    try:
        out = mc.OpenaimodelClient(model).generate(
            "Translate this short answer to English. Keep every number, name and unit exactly as it is. "
            "Reply with the translated answer only, no explanation.\n\nAnswer: " + str(text),
            max_length=200, temperature=0.0)
        out = str(out).strip().strip('"').strip()
        return out or text
    except Exception:  # noqa: BLE001
        return text


def _pipeline(question, grid, cached_tree, model, also_direct, emit):
    m = _astra()
    mc, ra, sel = m["mc"], m["run_astra"], m["sel"]
    model = model or live_model()
    usage0 = mc.USAGE.snapshot()
    t_all = time.time()

    def cost():
        return round(mc.USAGE.snapshot()["cost_usd"] - usage0["cost_usd"], 5)

    def step(i, status, **data):
        emit(type="step", step=i, status=status, cost_usd=cost(), seconds=round(time.time() - t_all, 1), **data)

    # 0 load
    step(0, "start")
    step(0, "done", n_rows=len(grid), n_cols=len(grid[0]) if grid else 0, grid=grid[:300], model=model)

    # 1-2 tree + evaluation
    step(1, "start")
    if cached_tree is not None:
        tree, info = cached_tree["tree"], dict(cached_tree.get("info") or {})
        info["reused"] = True
    else:
        import contextlib
        builder = m["adastr"].AdaSTRBuilder(model)
        with contextlib.redirect_stdout(io.StringIO()):  # the tree evaluator prints long reports
            tree, info = builder.build(grid, m["adastr"].sheet_from_table(grid))
    step(1, "done", tree=tree, mode=info.get("mode"), reused=bool(info.get("reused")))
    step(2, "start")
    step(2, "done", coverage=info.get("coverage"), structure=info.get("structure"), refined=info.get("refined"),
         attempts=info.get("attempts"))

    # 3 route
    import contextlib
    with contextlib.redirect_stdout(io.StringIO()):
        tq = m["treeqa"].TreeQA(model_name=model, using_embedding=False)
    norm = m["t2t"].normalize_tree_none_values(tree)
    if not isinstance(norm, dict):
        norm = {"table": norm}
    step(3, "start")
    strategy = tq.choose_strategy(norm, question)
    step(3, "done", strategy=strategy)

    # 4 textual
    step(4, "start")
    if strategy == "leaf2root":
        paths, raw, nav = tq.leaf_to_root(norm, question, "")
    else:
        paths, raw, nav = tq.root_to_leaf(norm, question, "")
    textual = _to_question_language(mc, model, question, ra.extract_bracket_answer(raw))
    step(4, "done", answer=textual, raw=str(raw)[-3000:], paths=[list(p) for p in paths[:60]],
         nav=json.loads(json.dumps(nav, default=str)))

    # 5 symbolic
    step(5, "start")
    sym = tq.symbolic_tree_qa(tree, grid, question)
    symbolic = _to_question_language(mc, model, question, sym.get("answer") or "")
    step(5, "done", answer=symbolic, code=sym.get("generated_code"), error=sym.get("error"), attempts=sym.get("attempts"))

    # 6 selector (A = symbolic, B = textual, as in the paper's prompt)
    step(6, "start")
    conflict = not (sel.same_answer(symbolic, textual) or sel.is_empty(symbolic) or sel.is_empty(textual))
    choice, chooser = None, None
    if conflict:
        chooser = model
        table_txt = sel.truncate_to_tokens(json.dumps(grid, ensure_ascii=False, default=str), SELECTOR_TABLE_TOKENS)
        out = mc.OpenaimodelClient(model).generate(
            sel.SELECTOR_PROMPT.format(table=table_txt, question=question, answerA=symbolic, answerB=textual),
            max_length=16, temperature=0.0)
        letters = [ch for ch in str(out).upper() if ch in "AB"]
        choice = letters[-1] if letters else "B"
        final, final_mode = (symbolic, "symbolic") if choice == "A" else (textual, "textual")
    else:
        use_sym = (not sel.is_empty(symbolic)) and (sel.is_empty(textual) or not sel.same_answer(symbolic, textual))
        final, final_mode = (symbolic, "symbolic") if use_sym else (textual, "textual")
    step(6, "done", conflict=conflict, choice=choice, chooser=chooser, final_mode=final_mode)

    # 7 answer (+ optional direct prompting for comparison)
    step(7, "start")
    direct = None
    if also_direct:
        try:
            out = mc.OpenaimodelClient(model).generate(
                ra.DIRECT_PROMPT.format(table=json.dumps(grid, ensure_ascii=False, default=str), question=question))
            direct = _to_question_language(mc, model, question, ra.extract_bracket_answer(out))
        except Exception as e:  # noqa: BLE001
            direct = f"(direct prompting failed: {str(e)[:80]})"
    total = cost()
    step(7, "done", answer=final, final_mode=final_mode, direct=direct)
    with _usage_lock:
        u = _load_usage()
        u["runs"] += 1
        u["cost_usd"] += total
        u["log"].append({"t": time.strftime("%H:%M:%S"), "question": question[:120], "cost_usd": total,
                         "seconds": round(time.time() - t_all, 1), "model": model})
        u["log"] = u["log"][-200:]
        _save_usage(u)
    emit(type="done", answer=final, final_mode=final_mode, textual=textual, symbolic=symbolic, direct=direct,
         cost_usd=total, seconds=round(time.time() - t_all, 1), model=model)
