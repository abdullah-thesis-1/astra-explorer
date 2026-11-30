"""Read-only queries over data/astra.db (built by tools/export_db.py). Plain sqlite3, no ORM."""

import json
import os
import random
import sqlite3
import threading
import zlib
from functools import lru_cache

DB_PATH = os.environ.get("ASTRA_DB", os.path.join(os.path.dirname(__file__), "..", "..", "data", "astra.db"))
_local = threading.local()


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None:
        if not os.path.exists(DB_PATH):
            raise FileNotFoundError(f"database not found: {os.path.abspath(DB_PATH)} (run tools/export_db.py)")
        c = sqlite3.connect(f"file:{os.path.abspath(DB_PATH)}?mode=ro", uri=True, check_same_thread=False)
        c.row_factory = sqlite3.Row
        _local.conn = c
    return c


def rows(sql, params=()):
    return [dict(r) for r in conn().execute(sql, params).fetchall()]


def one(sql, params=()):
    r = conn().execute(sql, params).fetchone()
    return dict(r) if r else None


# ----------------------------------------------------------------------------- overview

def health():
    meta = {r["key"]: r["value"] for r in rows("SELECT key, value FROM meta")}
    return {"questions": one("SELECT COUNT(*) n FROM questions")["n"], "runs": one("SELECT COUNT(*) n FROM runs")["n"],
            "trees": one("SELECT COUNT(*) n FROM trees")["n"], "exported_at": meta.get("exported_at")}


def runs(main_only=False):
    sql = "SELECT * FROM runs" + (" WHERE is_main = 1" if main_only else "") + " ORDER BY dataset, method, model_short, tag"
    out = rows(sql)
    for r in out:
        r["tree_modes"] = json.loads(r["tree_modes"] or "{}")
    return out


def datasets():
    return rows("""SELECT q.dataset, COUNT(*) AS questions, COUNT(DISTINCT q.table_key) AS tables,
                   SUM(q.language = 'zh') AS zh FROM questions q GROUP BY q.dataset ORDER BY q.dataset""")


def default_run(dataset, model_short=None, method="astra"):
    """The run shown by default for a dataset: a main run, preferring V3 authors' code, then our code."""
    cands = rows("SELECT tag, model_short, qa_impl FROM runs WHERE dataset = ? AND method = ? ORDER BY is_main DESC",
                 (dataset, method))
    if model_short:
        cands = [c for c in cands if c["model_short"] == model_short] or cands
    order = {"original": 0, "astra": 1}
    cands.sort(key=lambda c: (c["model_short"] != "V3", order.get(c["qa_impl"], 2)))
    return cands[0]["tag"] if cands else None


# ----------------------------------------------------------------------------- explorer

def list_questions(dataset=None, run=None, query_type=None, family=None, outcome=None, q=None, mode_disagree=None,
                   page=1, size=25):
    where, params = [], []
    if dataset:
        where.append("q.dataset = ?")
        params.append(dataset)
    if query_type:
        where.append("q.query_type = ?")
        params.append(query_type)
    if family:
        where.append("q.qt_family = ?")
        params.append(family)
    if q:  # substring search (works for Chinese too); every word must appear in the question or gold answer
        for word in q.split()[:6]:
            where.append("(q.question LIKE ? OR q.gold LIKE ? OR q.uid = ?)")
            params += [f"%{word}%", f"%{word}%", word]
    join = ""
    if run:
        join = "JOIN predictions p ON p.uid = q.uid AND p.run = ?"
        params.insert(0, run)
        if outcome == "correct":
            where.append("p.final_ok = 1")
        elif outcome == "wrong":
            where.append("p.final_ok = 0")
        if mode_disagree:
            where.append("p.conflict = 1")
    w = (" WHERE " + " AND ".join(where)) if where else ""
    total = one(f"SELECT COUNT(*) n FROM questions q {join}{w}", params)["n"]
    cols = "q.uid, q.dataset, q.question, q.gold, q.query_type, q.qt_family, q.language"
    if run:
        cols += ", p.textual_ok, p.symbolic_ok, p.final_ok, p.final_answer, p.strategy, p.conflict, p.qa_s"
    size = max(1, min(int(size), 100))
    page = max(1, int(page))
    items = rows(f"SELECT {cols} FROM questions q {join}{w} ORDER BY q.dataset, q.rowid LIMIT ? OFFSET ?",
                 params + [size, (page - 1) * size])
    return {"total": total, "page": page, "size": size, "items": items}


def random_uid(dataset=None, query_type=None):
    where, params = [], []
    if dataset:
        where.append("dataset = ?")
        params.append(dataset)
    if query_type:
        where.append("query_type = ?")
        params.append(query_type)
    w = (" WHERE " + " AND ".join(where)) if where else ""
    n = one(f"SELECT COUNT(*) n FROM questions{w}", params)["n"]
    if not n:
        return None
    return one(f"SELECT uid FROM questions{w} LIMIT 1 OFFSET ?", params + [random.randrange(n)])["uid"]


# ----------------------------------------------------------------------------- one question

@lru_cache(maxsize=256)
def _tree(tree_key):
    r = one("SELECT info, tree, n_nodes FROM trees WHERE tree_key = ?", (tree_key,))
    if not r:
        return None
    return {"info": json.loads(r["info"] or "{}"), "tree": json.loads(zlib.decompress(r["tree"]).decode("utf-8")),
            "n_nodes": r["n_nodes"]}


def question_detail(uid, run=None):
    qrow = one("SELECT * FROM questions WHERE uid = ?", (uid,))
    if not qrow:
        return None
    if not run:
        run = default_run(qrow["dataset"])
    table = one("SELECT * FROM tables_ WHERE table_key = ?", (qrow["table_key"],))
    if table:
        table["grid"] = json.loads(table["grid"])
    pred = one("SELECT * FROM predictions WHERE run = ? AND uid = ?", (run, uid)) if run else None
    run_info = one("SELECT * FROM runs WHERE tag = ?", (run,)) if run else None
    tree = None
    if pred:
        if pred.get("nav"):
            pred["nav"] = json.loads(pred["nav"])
        if pred.get("tree_key"):
            tree = _tree(pred["tree_key"])
    others = rows("""SELECT p.run, r.label, r.method, r.model_short, r.qa_impl, p.final_answer, p.final_ok,
                     p.textual_answer, p.symbolic_answer, p.textual_ok, p.symbolic_ok, p.direct_answer, p.direct_ok
                     FROM predictions p JOIN runs r ON r.tag = p.run WHERE p.uid = ? ORDER BY r.is_main DESC, r.tag""", (uid,))
    return {"question": qrow, "run": run_info, "prediction": pred, "table": table, "tree": tree, "all_runs": others}


# ----------------------------------------------------------------------------- statistics

def query_type_stats(run=None, dataset=None):
    if run:
        return rows("""SELECT q.query_type, q.qt_family, COUNT(*) n, ROUND(100.0 * AVG(p.final_ok), 1) acc,
                       ROUND(100.0 * AVG(p.textual_ok), 1) textual, ROUND(100.0 * AVG(p.symbolic_ok), 1) symbolic
                       FROM questions q JOIN predictions p ON p.uid = q.uid AND p.run = ?
                       GROUP BY q.query_type ORDER BY n DESC""", (run,))
    w, params = ("WHERE dataset = ?", (dataset,)) if dataset else ("", ())
    return rows(f"SELECT query_type, qt_family, COUNT(*) n FROM questions {w} GROUP BY query_type ORDER BY n DESC", params)


def doc(name):
    r = one("SELECT content FROM docs WHERE name = ?", (name,))
    return r["content"] if r else None


# ----------------------------------------------------------------------------- error gallery

_GAVE_UP = ("无法", "不能确定", "cannot", "can't", "unable", "not enough", "not provided", "not available", "insufficient", "none")


def _nums(s):
    import re
    out = []
    for m in re.findall(r"-?\d[\d,]*\.?\d*", str(s or "")):
        try:
            out.append(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def categorize(row, dataset):
    """Rule-based cause of a wrong final answer (free, no API)."""
    ans, gold = str(row.get("final_answer") or ""), str(row.get("gold") or "")
    if row.get("fatal_error"):
        return "Run error"
    if dataset == "mmqa":
        return "Multi-table question"
    if row.get("conflict") and row.get("oracle_ok") and not row.get("final_ok"):
        return "Selector chose the wrong mode"
    if not ans.strip() or any(w in ans.lower() for w in _GAVE_UP):
        return "Gave up / no answer"
    if row.get("final_mode") == "symbolic" and row.get("symbolic_error"):
        return "Code failed"
    a, g = _nums(ans), _nums(gold)
    if a and g:
        x, y = a[0], g[0]
        if y != 0 and x == -y:
            return "Sign error"
        if y != 0 and (abs(x - y * 100) < 1e-6 * max(1, abs(x)) or abs(x * 100 - y) < 1e-6 * max(1, abs(y))):
            return "Percent vs fraction"
        if y != 0 and abs(x - y) / abs(y) < 0.02:
            return "Rounding / precision"
    sep = ("、", ",", "，", ";", " and ")
    ng = sum(gold.count(s) for s in sep) + 1
    na = sum(ans.count(s) for s in sep) + 1
    if ng >= 2 and na < ng:
        return "Partial list (missing items)"
    if a and g:
        return "Wrong value or row"
    return "Wrong entity / text"


def errors(run, category=None, page=1, size=12):
    r = one("SELECT dataset FROM runs WHERE tag = ?", (run,))
    if not r:
        return None
    wrong = rows("""SELECT p.*, q.question, q.gold, q.query_type FROM predictions p JOIN questions q ON q.uid = p.uid
                    WHERE p.run = ? AND (p.final_ok = 0 OR p.fatal_error IS NOT NULL)""", (run,))
    counts = {}
    for w in wrong:
        w["category"] = categorize(w, r["dataset"])
        counts[w["category"]] = counts.get(w["category"], 0) + 1
    items = [w for w in wrong if not category or w["category"] == category]
    page, size = max(1, int(page)), max(1, min(int(size), 50))
    keep = ("uid", "question", "gold", "query_type", "category", "textual_answer", "symbolic_answer", "final_answer",
            "final_mode", "textual_ok", "symbolic_ok", "conflict", "symbolic_error")
    return {"run": run, "dataset": r["dataset"], "total_wrong": len(wrong),
            "total": one("SELECT COUNT(*) n FROM predictions WHERE run = ?", (run,))["n"],
            "counts": sorted(([k, v] for k, v in counts.items()), key=lambda x: -x[1]),
            "items": [{k: it.get(k) for k in keep} for it in items[(page - 1) * size: page * size]],
            "matching": len(items)}


# ----------------------------------------------------------------------------- analysis

ABLATIONS = [("sstqa_astra_v2", "Full system"), ("sstqa_astra_wo_refine", "w/o refinement"),
             ("sstqa_astra_wo_embedding", "w/o embedding"), ("sstqa_astra_root2leaf", "Root → leaf only"),
             ("sstqa_astra_leaf2root", "Leaf → root only"), ("sstqa_astra_wo_skeleton", "w/o skeleton"),
             ("sstqa_astra_normal", "DSP only (no adaptive mode)"), ("sstqa_astra_wo_code_examples", "w/o code examples"),
             ("sstqa_astra_wo_self_correction", "w/o self-correction")]


def analysis():
    rs = {r["tag"]: r for r in runs()}
    abl = [{"tag": t, "label": l, **{k: rs[t][k] for k in ("textual", "symbolic", "selection", "oracle")}}
           for t, l in ABLATIONS if t in rs]
    # accuracy by tree coverage / structure bins, from each prediction's tree
    bins = [(0, 0.6, "<0.6"), (0.6, 0.8, "0.6–0.8"), (0.8, 0.9, "0.8–0.9"), (0.9, 1.01, "≥0.9")]
    fig7 = []
    for tag in ("hitab_astra_dsv3_origqa", "sstqa_astra_dsv3_origqa", "aitqa_astra_dsv3_origqa", "realhitbench_astra_fix", "mmqa_astra_fix"):
        if tag not in rs:
            continue
        data = rows("""SELECT p.final_ok, json_extract(t.info, '$.coverage') cov, json_extract(t.info, '$.structure') st
                       FROM predictions p JOIN trees t ON t.tree_key = p.tree_key WHERE p.run = ?""", (tag,))
        series = {}
        for metric in ("cov", "st"):
            pts = []
            for lo, hi, lab in bins:
                xs = [d["final_ok"] for d in data if d[metric] is not None and lo <= float(d[metric]) < hi]
                pts.append({"bin": lab, "n": len(xs), "acc": round(100.0 * sum(xs) / len(xs), 1) if xs else None})
            series["coverage" if metric == "cov" else "structure"] = pts
        fig7.append({"tag": tag, "dataset": rs[tag]["dataset"], **series})
    return {"ablations": abl, "fig7": fig7, "stats_report": doc("stats_report.md"), "size_analysis": doc("size_analysis.md")}


def compare_pick(dataset=None):
    """A question where ASTRA (main V3/V4.1 run) and direct prompting disagree in correctness."""
    w, params = "", []
    if dataset:
        w, params = "AND ra.dataset = ?", [dataset]
    r = one(f"""SELECT a.uid FROM predictions a JOIN runs ra ON ra.tag = a.run AND ra.is_main = 1 AND ra.method = 'astra'
               JOIN predictions d ON d.uid = a.uid JOIN runs rd ON rd.tag = d.run AND rd.method = 'direct'
               AND rd.model_short = ra.model_short WHERE a.final_ok != d.final_ok {w} ORDER BY RANDOM() LIMIT 1""", params)
    return r["uid"] if r else None


def table_and_tree(uid, model=None):
    """For live mode on a stored question: its (display) table and a stored tree, preferring the same model."""
    q = one("SELECT question, table_key FROM questions WHERE uid = ?", (uid,))
    if not q:
        return None
    t = one("SELECT grid, truncated FROM tables_ WHERE table_key = ?", (q["table_key"],))
    trees = rows("SELECT tree_key, model FROM trees WHERE table_key = ?", (q["table_key"],))
    pick = next((x for x in trees if model and x["model"] == model), trees[0] if trees else None)
    return {"question": q["question"], "grid": json.loads(t["grid"]) if t else None,
            "truncated": bool(t and t["truncated"]), "tree": _tree(pick["tree_key"]) if pick else None,
            "tree_model": pick["model"] if pick else None}
