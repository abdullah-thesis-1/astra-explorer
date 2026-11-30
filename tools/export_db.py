"""
Pack every experiment from D:\\ASTRA-repro into ONE database file for the website (free, no API calls).

    conda activate D:\\envs\\astra
    cd /d D:\\astra-explorer
    python tools\\export_db.py --repro D:\\ASTRA-repro

Reads (never changes) results\\<tag>\\predictions.jsonl, judgments_gpt-5.jsonl, selector_output.jsonl, config.json,
cache\\trees\\*.json and the datasets. Writes data\\astra.db (SQLite). Safe to run again: it rebuilds the file.
"""

import argparse
import glob
import hashlib
import json
import os
import sqlite3
import sys
import time
import zlib
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "backend"))
from app.query_types import classify  # noqa: E402

# Runs the website highlights. Every other run (ablations, v2, ...) is exported too, with is_main = 0.
MAIN_RUNS = {
    # paper model DeepSeek-V3
    "aitqa_astra_dsv3_origqa": "ASTRA · authors' code · V3",
    "sstqa_astra_dsv3_origqa": "ASTRA · authors' code · V3",
    "hitab_astra_dsv3_origqa": "ASTRA · authors' code · V3",
    "aitqa_astra_dsv3_fix": "ASTRA · our code · V3",
    "sstqa_astra_dsv3_fix": "ASTRA · our code · V3",
    "hitab_astra_dsv3": "ASTRA · our code · V3",
    "aitqa_direct_dsv3": "Direct prompting · V3",
    "sstqa_direct_dsv3": "Direct prompting · V3",
    "hitab_direct_dsv3": "Direct prompting · V3",
    # DeepSeek V4.1 Flash
    "aitqa_astra": "ASTRA · our code · V4.1",
    "sstqa_astra": "ASTRA · our code · V4.1",
    "hitab_astra": "ASTRA · our code · V4.1",
    "realhitbench_astra_fix": "ASTRA · our code · V4.1",
    "mmqa_astra_fix": "ASTRA · our code · V4.1",
    "aitqa_direct": "Direct prompting · V4.1",
    "sstqa_direct": "Direct prompting · V4.1",
    "hitab_direct": "Direct prompting · V4.1",
    "realhitbench_direct_s1000": "Direct prompting · V4.1",
    "mmqa_direct_s1000": "Direct prompting · V4.1",
}
SKIP_TAGS = {"smoke_test_local"}
MAX_ROWS, MAX_COLS, MAX_CELL = 300, 60, 200
MAX_RAW = 4000

SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE runs(tag TEXT PRIMARY KEY, dataset TEXT, method TEXT, model TEXT, model_short TEXT, qa_impl TEXT,
  label TEXT, is_main INTEGER, judge TEXT, n INTEGER, textual REAL, symbolic REAL, selection REAL, oracle REAL,
  direct REAL, conflicts INTEGER, selector_acc REAL, tree_modes TEXT, coverage_avg REAL, structure_avg REAL);
CREATE TABLE tables_(table_key TEXT PRIMARY KEY, dataset TEXT, table_id TEXT, n_rows INTEGER, n_cols INTEGER,
  approx_tokens INTEGER, truncated INTEGER, grid TEXT);
CREATE TABLE trees(tree_key TEXT PRIMARY KEY, table_key TEXT, model TEXT, info TEXT, tree BLOB, n_nodes INTEGER);
CREATE TABLE questions(uid TEXT PRIMARY KEY, dataset TEXT, table_key TEXT, question TEXT, gold TEXT,
  query_type TEXT, qt_family TEXT, language TEXT);
CREATE TABLE predictions(run TEXT, uid TEXT, textual_answer TEXT, symbolic_answer TEXT, final_answer TEXT,
  final_mode TEXT, conflict INTEGER, selector_choice TEXT, selector_fallback INTEGER,
  textual_ok INTEGER, symbolic_ok INTEGER, final_ok INTEGER, oracle_ok INTEGER, judged INTEGER,
  strategy TEXT, nav TEXT, tree_key TEXT, symbolic_code TEXT, symbolic_error TEXT, textual_raw TEXT,
  direct_answer TEXT, direct_raw TEXT, direct_ok INTEGER, fatal_error TEXT,
  textual_s REAL, symbolic_s REAL, qa_s REAL, PRIMARY KEY(run, uid));
CREATE INDEX idx_pred_uid ON predictions(uid);
CREATE INDEX idx_q_dataset ON questions(dataset);
CREATE INDEX idx_q_type ON questions(query_type);
CREATE TABLE docs(name TEXT PRIMARY KEY, content TEXT);
"""


def load_jsonl(path):
    out = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    return out


def md5(s):
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def judge_key(q, g, p):
    return md5(json.dumps([q, g, str(p)], ensure_ascii=False))


def model_short(model):
    m = (model or "").lower()
    if "v3" in m:
        return "V3"
    if "flash" in m or "v4" in m:
        return "V4.1"
    return model or "?"


def tree_key_for(sample, cfg):
    # identical to run_astra.tree_key
    h = md5(json.dumps(sample["table"], ensure_ascii=False, default=str))
    variant = f"{cfg.get('model')}|{cfg.get('tree_mode', 'adaptive')}|refine={not cfg.get('no_refine', False)}"
    return f"{sample['dataset']}_{h[:16]}_{md5(variant)[:8]}"


def trim_grid(grid):
    rows = grid[:MAX_ROWS]
    out = [[(str(c)[:MAX_CELL] if c is not None else "") for c in r[:MAX_COLS]] for r in rows]
    n_cols = max((len(r) for r in grid), default=0)
    truncated = int(len(grid) > MAX_ROWS or n_cols > MAX_COLS)
    return out, len(grid), n_cols, truncated


def approx_tokens(grid):
    text = json.dumps(grid, ensure_ascii=False, default=str)
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    return int(cjk + (len(text) - cjk) / 4)


def count_nodes(tree):
    n, stack = 0, [tree]
    while stack:
        x = stack.pop()
        n += 1
        if isinstance(x, dict):
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repro", default=r"D:\ASTRA-repro", help="your ASTRA-repro folder")
    ap.add_argument("--out", default=os.path.join(HERE, "..", "data", "astra.db"))
    args = ap.parse_args()
    repro = os.path.abspath(args.repro)
    if not os.path.isdir(os.path.join(repro, "results")):
        sys.exit(f"❌ no results folder in {repro}. Pass --repro with your ASTRA-repro path.")
    sys.path.insert(0, repro)
    os.chdir(repro)
    from datasets_astra import load_dataset  # noqa: E402
    from make_table2 import exact_match  # noqa: E402
    from run_selector import is_empty, same_answer  # noqa: E402

    t0 = time.time()
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = out + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    db = sqlite3.connect(tmp)
    db.executescript(SCHEMA)

    tags = sorted(os.path.basename(os.path.dirname(p)) for p in glob.glob(os.path.join(repro, "results", "*", "predictions.jsonl")))
    tags = [t for t in tags if t not in SKIP_TAGS]
    print(f"📦 {len(tags)} result folders found")

    datasets_cache = {}

    def samples_for(cfg):
        key = (cfg["dataset"], cfg.get("sample"))
        if key not in datasets_cache:
            print(f"   loading dataset {key[0]}" + (f" (sample {key[1]})" if key[1] else "") + " …")
            datasets_cache[key] = {s["uid"]: s for s in load_dataset(cfg["dataset"], sample=cfg.get("sample"))}
        return datasets_cache[key]

    seen_tables, seen_trees, seen_q = set(), set(), set()
    tree_dir = os.path.join(repro, "cache", "trees")

    for tag in tags:
        d = os.path.join(repro, "results", tag)
        cfg_path = os.path.join(d, "config.json")
        cfg = json.load(open(cfg_path, encoding="utf-8")) if os.path.exists(cfg_path) else {}
        preds = {}
        for r in load_jsonl(os.path.join(d, "predictions.jsonl")):
            preds[r["uid"]] = r
        if not preds:
            continue
        first = next(iter(preds.values()))
        cfg.setdefault("dataset", first.get("dataset"))
        cfg.setdefault("method", first.get("method", "astra"))
        cfg.setdefault("model", first.get("model"))
        method = cfg.get("method", "astra")
        judge = "gpt-5" if os.path.exists(os.path.join(d, "judgments_gpt-5.jsonl")) else "deepseek"
        jfile = "judgments_gpt-5.jsonl" if judge == "gpt-5" else "judgments.jsonl"
        cache = {r["key"]: r["correct"] for r in load_jsonl(os.path.join(d, jfile))}
        sel = {r["uid"]: r for r in load_jsonl(os.path.join(d, "selector_output.jsonl"))}
        try:
            samples = samples_for(cfg)
        except Exception as e:  # dataset missing on this PC: still export answers
            print(f"   ⚠️ {tag}: dataset not loaded ({e}); tables/trees skipped")
            samples = {}
        is_main = tag in MAIN_RUNS
        keep_raw = is_main

        def ok(q, g, p):
            if is_empty(p):
                return 0, 1
            if exact_match(p, g):
                return 1, 1
            v = cache.get(judge_key(q, g, p))
            return (1 if v else 0), (0 if v is None else 1)

        agg = defaultdict(int)
        trees_info = {}
        rows = []
        for uid, r in preds.items():
            q, g = r.get("question", ""), r.get("gold", "")
            s = samples.get(uid)
            table_key = f"{cfg['dataset']}:{(s or r).get('table_id', '')}"
            if uid not in seen_q:
                seen_q.add(uid)
                qt = classify(q, cfg["dataset"])
                db.execute("INSERT OR REPLACE INTO questions VALUES (?,?,?,?,?,?,?,?)",
                           (uid, cfg["dataset"], table_key, q, str(g), qt["type"], qt["family"], qt["language"]))
            if s is not None and table_key not in seen_tables:
                seen_tables.add(table_key)
                grid, nr, nc, trunc = trim_grid(s["table"])
                db.execute("INSERT OR REPLACE INTO tables_ VALUES (?,?,?,?,?,?,?,?)",
                           (table_key, cfg["dataset"], str(s.get("table_id", "")), nr, nc, approx_tokens(s["table"]),
                            trunc, json.dumps(grid, ensure_ascii=False)))
            tkey = None
            if method != "direct" and s is not None:
                tkey = tree_key_for(s, cfg)
                if tkey not in seen_trees:
                    p = os.path.join(tree_dir, tkey + ".json")
                    if os.path.exists(p):
                        try:
                            obj = json.load(open(p, encoding="utf-8"))
                            tree_json = json.dumps(obj.get("tree"), ensure_ascii=False, default=str)
                            db.execute("INSERT OR REPLACE INTO trees VALUES (?,?,?,?,?,?)",
                                       (tkey, table_key, cfg.get("model"), json.dumps(obj.get("info", {}), ensure_ascii=False, default=str),
                                        zlib.compress(tree_json.encode("utf-8"), 6), count_nodes(obj.get("tree"))))
                            seen_trees.add(tkey)
                        except Exception:
                            tkey = None
                    else:
                        tkey = None
            if "fatal_error" in r:
                rows.append((tag, uid, None, None, None, None, 0, None, 0, 0, 0, 0, 0, 1, None, None, tkey, None, None, None,
                             None, None, 0, str(r["fatal_error"])[:500], None, None, None))
                agg["n"] += 1
                continue
            agg["n"] += 1
            if method == "direct":
                da = r.get("direct_answer", "")
                dok, judged = ok(q, g, da)
                agg["direct"] += dok
                agg["unjudged"] += 1 - judged
                rows.append((tag, uid, None, None, da, "direct", 0, None, 0, None, None, dok, dok, judged, None, None,
                             None, None, None, None, da, (r.get("direct_raw") or "")[:MAX_RAW] if keep_raw else None, dok, None,
                             None, None, r.get("qa_seconds")))
                continue
            t, sa = r.get("textual_answer", ""), r.get("symbolic_answer", "")
            tok, j1 = ok(q, g, t)
            sok, j2 = ok(q, g, sa)
            conflict = not (same_answer(sa, t) or is_empty(sa) or is_empty(t))
            choice, fallback = None, 0
            if not conflict:
                chosen_sym = (not is_empty(sa)) and (is_empty(t) or not same_answer(sa, t))
            else:
                sr = sel.get(uid)
                choice = sr.get("choice") if sr else None
                fallback = int(bool(sr and sr.get("fallback")))
                chosen_sym = choice == "A"
            fok = sok if chosen_sym else tok
            agg["textual"] += tok
            agg["symbolic"] += sok
            agg["selection"] += fok
            agg["oracle"] += int(tok or sok)
            agg["conflicts"] += int(conflict)
            if conflict and tok != sok and choice is not None:
                agg["one_right"] += 1
                agg["sel_right"] += fok
            agg["unjudged"] += (1 - j1) + (1 - j2)
            ti = r.get("tree_info") or {}
            if r.get("table_id") not in trees_info:
                trees_info[r.get("table_id")] = ti
            rows.append((tag, uid, t, sa, sa if chosen_sym else t, "symbolic" if chosen_sym else "textual", int(conflict),
                         choice, fallback, tok, sok, fok, int(tok or sok), int(j1 and j2), r.get("strategy"),
                         json.dumps(r.get("nav_info"), ensure_ascii=False, default=str)[:4000] if r.get("nav_info") else None,
                         tkey, (r.get("symbolic_code") or "")[:MAX_RAW] or None, (str(r.get("symbolic_error"))[:500] if r.get("symbolic_error") else None),
                         (r.get("textual_raw") or "")[:MAX_RAW] if keep_raw else None, None, None, None, None,
                         r.get("textual_seconds"), r.get("symbolic_seconds"), r.get("qa_seconds")))
        db.executemany("INSERT OR REPLACE INTO predictions VALUES (" + ",".join("?" * 27) + ")", rows)
        n = max(agg["n"], 1)
        pct = lambda k: round(100.0 * agg[k] / n, 1)
        modes = defaultdict(int)
        covs, sts = [], []
        for ti in trees_info.values():
            modes[ti.get("mode")] += 1
            if ti.get("coverage") is not None:
                covs.append(ti["coverage"])
            if ti.get("structure") is not None:
                sts.append(ti["structure"])
        label = MAIN_RUNS.get(tag) or (("Direct prompting" if method == "direct" else "ASTRA") + f" · {tag}")
        db.execute("INSERT OR REPLACE INTO runs VALUES (" + ",".join("?" * 20) + ")",
                   (tag, cfg["dataset"], method, cfg.get("model"), model_short(cfg.get("model")), cfg.get("qa_impl", "astra"),
                    label, int(is_main), judge, agg["n"],
                    None if method == "direct" else pct("textual"), None if method == "direct" else pct("symbolic"),
                    None if method == "direct" else pct("selection"), None if method == "direct" else pct("oracle"),
                    pct("direct") if method == "direct" else None, agg["conflicts"] if method != "direct" else None,
                    round(100.0 * agg["sel_right"] / agg["one_right"], 1) if agg["one_right"] else None,
                    json.dumps(dict(modes)), round(sum(covs) / len(covs), 3) if covs else None,
                    round(sum(sts) / len(sts), 3) if sts else None))
        main_mark = "⭐" if is_main else "  "
        acc = f"direct {pct('direct')}" if method == "direct" else \
            f"T {pct('textual')} · S {pct('symbolic')} · Sel {pct('selection')} · Or {pct('oracle')}"
        warn = f"  ⚠️ {agg['unjudged']} unjudged" if agg["unjudged"] else ""
        print(f" {main_mark} {tag:34s} {agg['n']:5d}  {acc}  [{judge}]{warn}")
        db.commit()

    for name in ("stats_report.md", "size_analysis.md", "table2_gpt-5.md", "table2_gpt-5.csv"):
        p = os.path.join(repro, "results", name)
        if os.path.exists(p):
            db.execute("INSERT OR REPLACE INTO docs VALUES (?,?)", (name, open(p, encoding="utf-8").read()))
    db.execute("INSERT INTO meta VALUES ('exported_at', ?)", (time.strftime("%Y-%m-%d %H:%M:%S"),))
    db.execute("INSERT INTO meta VALUES ('schema_version', '1')")
    db.commit()
    nq = db.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    nt = db.execute("SELECT COUNT(*) FROM tables_").fetchone()[0]
    ntr = db.execute("SELECT COUNT(*) FROM trees").fetchone()[0]
    types = db.execute("SELECT query_type, COUNT(*) FROM questions GROUP BY query_type ORDER BY 2 DESC").fetchall()
    db.execute("VACUUM")
    db.close()
    if os.path.exists(out):
        os.remove(out)
    os.replace(tmp, out)
    print(f"\n✅ {out}  ({os.path.getsize(out) / 1e6:.1f} MB) in {time.time() - t0:.0f} s")
    print(f"   {nq} questions · {nt} tables · {ntr} trees · {len(tags)} runs")
    print("   query types: " + ", ".join(f"{t} {c}" for t, c in types))


if __name__ == "__main__":
    main()
