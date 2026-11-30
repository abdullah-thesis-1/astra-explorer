"""
ASTRA reproduction driver: builds semantic trees (AdaSTR) and answers questions with both
textual and symbolic reasoning (DuTR). Results are appended to results/<tag>/predictions.jsonl
after every question, so the run can be stopped and resumed at any time.

Examples
    python run_astra.py --dataset sstqa --limit 20                      # quick test, prints cost projection
    python run_astra.py --dataset hitab --workers 4                     # full run
    python run_astra.py --dataset realhitbench --sample 1000 --workers 4
    python run_astra.py --dataset sstqa --method direct                 # "DeepSeek direct prompting" baseline row
    python run_astra.py --dataset sstqa --model local/qwen3-8b --no-embedding --limit 5   # free smoke test via LM Studio

Then:  python run_selector.py --tag <tag>   and   python make_table2.py
"""

import argparse
import hashlib
import json
import os
import re
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

from astra_config import get_default_llm, get_project_root
from datasets_astra import DatasetNotReady, load_dataset
from model_clients import USAGE, InsufficientBalanceError, OpenaimodelClient

RESULTS_ROOT = os.path.join(str(get_project_root()), "results")
TREE_CACHE = os.path.join(str(get_project_root()), "cache", "trees")
_write_lock = threading.Lock()
_tree_locks: dict = {}
_tree_locks_guard = threading.Lock()
STOP = threading.Event()


def extract_bracket_answer(text: str) -> str:
    if not text:
        return ""
    matches = re.findall(r"\[([^\[\]]*)\]", text)
    if matches:
        return matches[-1].strip()
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    return lines[-1] if lines else ""


def answer_to_str(ans) -> str:
    if ans is None:
        return ""
    if isinstance(ans, float):
        return str(int(ans)) if ans.is_integer() else str(round(ans, 6))
    if isinstance(ans, (list, tuple, set)):
        return ", ".join(answer_to_str(a) for a in ans)
    if isinstance(ans, dict):
        return json.dumps(ans, ensure_ascii=False, default=str)
    return str(ans)


# ----------------------------------------------------------------------------- tree cache

def tree_key(sample, args) -> str:
    h = hashlib.md5(json.dumps(sample["table"], ensure_ascii=False, default=str).encode("utf-8")).hexdigest()
    variant = f"{args.model}|{args.tree_mode}|refine={not args.no_refine}"
    return f"{sample['dataset']}_{h[:16]}_{hashlib.md5(variant.encode()).hexdigest()[:8]}"


def get_tree(sample, args, builder):
    key = tree_key(sample, args)
    path = os.path.join(TREE_CACHE, key + ".json")
    with _tree_locks_guard:
        lock = _tree_locks.setdefault(key, threading.Lock())
    with lock:  # several questions share a table: build it only once
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            return cached["tree"], cached["info"], True
        sheet = None
        if sample.get("sheet_path"):
            from openpyxl import load_workbook
            sheet = load_workbook(sample["sheet_path"], data_only=True).active
        tree, info = builder.build(sample["table"], sheet)
        os.makedirs(TREE_CACHE, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"tree": tree, "info": info, "table_id": sample["table_id"]}, f, ensure_ascii=False,
                      default=str)
        return tree, info, False


# ----------------------------------------------------------------------------- direct baseline

DIRECT_PROMPT = """You are a table analysis expert. Answer the question based on the table.
Put the final answer in square brackets at the end, e.g. [answer]. For "which/what" questions give the
name, for "how much/how many" questions give the number (apply units if stated). Answer in the language
of the question.

## Table (JSON rows):
{table}

## Question:
{question}

## Final answer:"""


# ----------------------------------------------------------------------------- per-question work

REUSE_SYMBOLIC: dict = {}
REUSE_TAG = [""]


def run_one(sample, args, builder, tree_qa, direct_client):
    rec = {"uid": sample["uid"], "dataset": sample["dataset"], "table_id": sample["table_id"],
           "question": sample["question"], "gold": sample["answer"], "meta": sample.get("meta", {}),
           "method": args.method, "model": args.model}
    t0 = time.time()
    if args.method == "direct":
        table_txt = json.dumps(sample["table"], ensure_ascii=False, default=str)
        out = direct_client.generate(DIRECT_PROMPT.format(table=table_txt, question=sample["question"]),
                                     temperature=args.qa_temperature)
        rec.update({"direct_raw": out, "direct_answer": extract_bracket_answer(out),
                    "qa_seconds": round(time.time() - t0, 2)})
        return rec

    tree, tinfo, cached = get_tree(sample, args, builder)
    rec["tree_info"] = tinfo
    rec["tree_cached"] = cached
    t1 = time.time()
    try:
        result, raw = tree_qa.process_question(tree, sample["table"], sample["question"], sample.get("paragraphs"))
        rec.update({"textual_raw": raw[-3000:], "textual_answer": extract_bracket_answer(raw),
                    "strategy": result.get("strategy"), "nav_info": result.get("nav_info"),
                    "n_paths": len(result.get("relevant_paths", []))})
    except InsufficientBalanceError:
        raise
    except Exception as e:
        rec.update({"textual_answer": "", "textual_error": f"{type(e).__name__}: {e}"})
    t2 = time.time()
    prev = REUSE_SYMBOLIC.get(sample["uid"])
    if prev is not None and not prev.get("fatal_error") and "symbolic_answer" in prev:
        for f in ("symbolic_answer", "symbolic_error", "symbolic_code", "symbolic_attempts", "symbolic_seconds"):
            if f in prev:
                rec[f] = prev[f]
        rec["symbolic_reused_from"] = REUSE_TAG[0]
        rec.update({"textual_seconds": round(t2 - t1, 2),
                    "qa_seconds": round(t2 - t1 + float(prev.get("symbolic_seconds") or 0), 2)})
        return rec
    try:
        sym = tree_qa.symbolic_tree_qa(tree, sample["table"], sample["question"])
        rec.update({"symbolic_answer": answer_to_str(sym.get("answer")), "symbolic_error": sym.get("error"),
                    "symbolic_code": sym.get("generated_code"), "symbolic_attempts": sym.get("attempts")})
    except InsufficientBalanceError:
        raise
    except Exception as e:
        rec.update({"symbolic_answer": "", "symbolic_error": f"{type(e).__name__}: {e}"})
    t3 = time.time()
    rec.update({"textual_seconds": round(t2 - t1, 2), "symbolic_seconds": round(t3 - t2, 2),
                "qa_seconds": round(t3 - t1, 2)})
    return rec


# ----------------------------------------------------------------------------- main

def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", required=True, help="hitab | aitqa | sstqa | sstqa_en | realhitbench | mmqa")
    ap.add_argument("--method", default="astra", choices=["astra", "direct"])
    ap.add_argument("--model", default=None, help="LLM for tree construction + QA (default: ASTRA_MODEL in .env)")
    ap.add_argument("--tag", default=None, help="results folder name (default: <dataset>_<method>[_ablation])")
    ap.add_argument("--sample", type=int, default=None, help="evaluate a fixed random subset of N questions")
    ap.add_argument("--limit", type=int, default=None, help="only the first N questions (for testing)")
    ap.add_argument("--workers", type=int, default=1, help="questions processed in parallel")
    ap.add_argument("--retry-errors", action="store_true", help="redo questions that ended with an error")
    ap.add_argument("--reuse-symbolic-from", default="",
                    help="tag of an earlier run with the same model: copy its symbolic answers, redo only textual QA")
    # AdaSTR
    ap.add_argument("--tree-mode", default="adaptive", choices=["adaptive", "normal", "enhanced", "code_based"])
    ap.add_argument("--tree-temperature", type=float, default=0.0)
    ap.add_argument("--no-refine", action="store_true", help="ablation: w/o evaluator-guided refinement")
    ap.add_argument("--context-limit", type=int, default=32768, help="L_max for the adaptive mode policy")
    # DuTR
    ap.add_argument("--qa-temperature", type=float, default=0.3)
    ap.add_argument("--qa-impl", default="astra", choices=["astra", "original"],
                    help="original = the authors' released QA module (treeqa_original.py), paper temperature 0.3")
    ap.add_argument("--strategy", default="adaptive", choices=["adaptive", "root2leaf", "leaf2root"])
    ap.add_argument("--no-embedding", action="store_true", help="ablation: w/o embedding model")
    ap.add_argument("--embedding-model", default=None, help="path or HF id (default intfloat/multilingual-e5-large)")
    ap.add_argument("--k1", type=int, default=50)
    ap.add_argument("--k2", type=int, default=5)
    ap.add_argument("--kmax", type=int, default=5)
    ap.add_argument("--no-code-examples", action="store_true", help="ablation: symbolic w/o code examples")
    ap.add_argument("--no-skeleton", action="store_true", help="ablation: symbolic w/o structural skeleton")
    ap.add_argument("--no-self-correction", action="store_true", help="ablation: symbolic w/o self-correction")
    ap.add_argument("--verbose", action="store_true")
    return ap


def default_tag(args) -> str:
    parts = [args.dataset, args.method]
    for flag in ("no_refine", "no_embedding", "no_code_examples", "no_skeleton", "no_self_correction"):
        if getattr(args, flag):
            parts.append(flag.replace("no_", "wo_"))
    if args.strategy != "adaptive":
        parts.append(args.strategy)
    if args.tree_mode != "adaptive":
        parts.append(args.tree_mode)
    if args.sample:
        parts.append(f"s{args.sample}")
    if getattr(args, "qa_impl", "astra") == "original":
        parts.append("origqa")
    return "_".join(parts)


def main():
    args = build_parser().parse_args()
    args.model = args.model or get_default_llm()
    tag = args.tag or default_tag(args)
    out_dir = os.path.join(RESULTS_ROOT, tag)
    os.makedirs(out_dir, exist_ok=True)
    pred_path = os.path.join(out_dir, "predictions.jsonl")
    with open(os.path.join(out_dir, "config.json"), "w", encoding="utf-8") as f:
        json.dump(vars(args), f, indent=1)

    try:
        data = load_dataset(args.dataset, sample=args.sample)
    except DatasetNotReady as e:
        sys.exit(f"❌ {e}")
    n_total = len(data)
    if args.limit:
        data = data[: args.limit]

    done = {}
    if os.path.exists(pred_path):
        with open(pred_path, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    done[r["uid"]] = r
                except Exception:
                    pass
    def failed(r):
        return bool(r.get("fatal_error"))
    todo = [s for s in data if s["uid"] not in done or (args.retry_errors and failed(done[s["uid"]]))]
    if args.reuse_symbolic_from:
        src = os.path.join(RESULTS_ROOT, args.reuse_symbolic_from, "predictions.jsonl")
        if not os.path.exists(src):
            sys.exit(f"❌ --reuse-symbolic-from: {src} not found")
        with open(src, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    REUSE_SYMBOLIC[r["uid"]] = r
        REUSE_TAG[0] = args.reuse_symbolic_from
        n_reuse = sum(1 for s in todo if s["uid"] in REUSE_SYMBOLIC)
        print(f"♻️  reusing symbolic answers of {n_reuse} questions from {args.reuse_symbolic_from} (only textual QA is redone)")
    print(f"📋 {args.dataset}: {len(data)} questions, {len(data) - len(todo)} already done, {len(todo)} to run "
          f"-> {pred_path}")
    if not todo:
        return

    builder = tree_qa = direct_client = None
    if args.method == "astra":
        import table2tree
        import tree_quality_evaluator
        from adastr import AdaSTRBuilder
        from treeqa import TreeQA
        if not args.verbose:  # the original modules print every prompt/response; keep the console readable
            table2tree.print = lambda *a, **k: None
            tree_quality_evaluator.print = lambda *a, **k: None
        builder = AdaSTRBuilder(model_name=args.model, temperature=args.tree_temperature, mode=args.tree_mode,
                                refine=not args.no_refine, context_limit=args.context_limit, verbose=args.verbose)
        if args.qa_impl == "original":
            from treeqa_original import TreeQA as OriginalTreeQA
            from astra_config import get_default_embedding_path
            tree_qa = OriginalTreeQA(model_name=args.model, using_embedding=not args.no_embedding,
                                     embedding_path=args.embedding_model or get_default_embedding_path()
                                     or "intfloat/multilingual-e5-large")
            tree_qa.qa_temperature = args.qa_temperature
        else:
          tree_qa = TreeQA(model_name=args.model, using_embedding=not args.no_embedding,
                         embedding_path=args.embedding_model, temperature=args.qa_temperature,
                         strategy=args.strategy, k1=args.k1, k2=args.k2, k_max=args.kmax,
                         use_code_examples=not args.no_code_examples, use_skeleton=not args.no_skeleton,
                         self_correction=not args.no_self_correction)
        if getattr(tree_qa, "embedding_model", None) is not None:  # SentenceTransformer.encode is not thread-safe on GPU
            lock = threading.Lock()
            enc = tree_qa.embedding_model.encode
            def locked_encode(*a, **k):
                with lock:
                    return enc(*a, **k)
            tree_qa.embedding_model.encode = locked_encode
    else:
        direct_client = OpenaimodelClient(model=args.model)

    USAGE.reset()
    start = time.time()
    finished = 0

    def work(sample):
        if STOP.is_set():
            return None
        try:
            return run_one(sample, args, builder, tree_qa, direct_client)
        except InsufficientBalanceError as e:
            STOP.set()
            print(f"\n🛑 {e}")
            return None
        except Exception as e:
            return {"uid": sample["uid"], "dataset": sample["dataset"], "question": sample["question"],
                    "gold": sample["answer"], "fatal_error": f"{type(e).__name__}: {e}",
                    "traceback": traceback.format_exc()[-2000:]}

    def save(rec):
        nonlocal finished
        with _write_lock:
            with open(pred_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            finished += 1
            u = USAGE.snapshot()
            per_q = u["cost_usd"] / finished
            remaining = len(todo) - finished
            elapsed = time.time() - start
            print(f"✅ [{finished}/{len(todo)}] {rec['uid']}  cost so far ${u['cost_usd']:.3f} "
                  f"(${per_q:.4f}/question, ~${per_q * remaining:.2f} more for this run) "
                  f"| {elapsed / finished:.1f}s/question, ~{elapsed / finished * remaining / 3600:.1f}h left"
                  + (f"  ⚠️ {rec['fatal_error'][:100]}" if rec.get("fatal_error") else ""))
            with open(os.path.join(out_dir, "cost.json"), "w", encoding="utf-8") as f:
                json.dump({**u, "questions_this_session": finished,
                           "cost_per_question": round(per_q, 5)}, f, indent=1)

    if args.workers <= 1:
        for s in todo:
            rec = work(s)
            if rec is None:
                break
            save(rec)
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(work, s) for s in todo]
            for fut in as_completed(futures):
                rec = fut.result()
                if rec is not None:
                    save(rec)

    u = USAGE.snapshot()
    print(f"\n🏁 finished {finished} questions in {(time.time() - start) / 60:.1f} min, "
          f"API cost this session ${u['cost_usd']:.3f} ({u['calls']} calls)")
    if finished and args.limit:
        per_q = u["cost_usd"] / finished
        print(f"💰 measured ${per_q:.4f} per question -> projected cost for all {n_total} {args.dataset} "
              f"questions: ${per_q * n_total:.2f} (at the prices set in .env)")
    if STOP.is_set():
        print("🛑 stopped early because the API balance ran out. Top up, then run the same command again.")
    print(f"Next: python run_selector.py --tag {tag}")


if __name__ == "__main__":
    main()
