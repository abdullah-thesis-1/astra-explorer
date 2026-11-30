"""
Unified dataset loading for the reproduction.

Every loader returns a list of samples:
    {"uid", "dataset", "index", "table_id", "table" (list of rows), "sheet_path" (xlsx or None),
     "question", "answer" (str), "paragraphs" (list[str]), "meta" (dict)}

Datasets
    hitab        HiTab test set (paper: 1,584 questions). Uses test_samples.jsonl if present, else the
                 repo's test_samples_clean.jsonl (1,412).
    aitqa        AIT-QA (paper: 367-question subset; see prepare_data.py)
    sstqa        SSTQA Chinese (764)       sstqa_en  SSTQA English (764)
    realhitbench RealHiTBench (extension; QA-style question types only)
    mmqa         MMQA multi-table (extension)
Use --sample N in run_astra.py to evaluate a fixed random subset (seed 42).
"""

import csv
import glob
import json
import os
import random
import re
from typing import Any, Dict, List, Optional

from astra_config import get_dataset_root

DATASETS = ["hitab", "aitqa", "sstqa", "sstqa_en", "realhitbench", "mmqa"]


class DatasetNotReady(RuntimeError):
    pass


# ----------------------------------------------------------------------------- helpers

def _read_json_any(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        if path.endswith(".jsonl"):
            return [json.loads(line) for line in f if line.strip()]
        return json.load(f)


def _answer_to_str(ans: Any) -> str:
    if isinstance(ans, list):
        return ", ".join(_answer_to_str(a) for a in ans)
    if isinstance(ans, float) and ans.is_integer():
        return str(int(ans))
    return "" if ans is None else str(ans)


def _cell(v: Any) -> Any:
    if v is None:
        return ""
    if isinstance(v, (int, float, str, bool)):
        return v
    return str(v)


def to_grid(table: Any) -> List[List[Any]]:
    """Normalise many table encodings into a list of rows."""
    if table is None:
        return []
    if isinstance(table, str):
        lines = [l for l in table.splitlines() if l.strip().startswith("|")]
        rows = []
        for l in lines:
            cells = [c.strip() for c in l.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            rows.append(cells)
        return rows or [[table]]
    if isinstance(table, dict):
        if "table_content" in table:  # MMQA: {"table_columns": [...], "table_content": [[...], ...]}
            header = table.get("table_columns") or []
            body = [[_cell(c) for c in r] for r in (table.get("table_content") or [])]
            return ([list(map(_cell, header))] if header else []) + body
        for key in ("texts", "table", "rows", "data"):
            if key in table and isinstance(table[key], list):
                header = table.get("header") or table.get("columns") or table.get("column_names")
                body = to_grid(table[key])
                if header and isinstance(header, list) and (not body or body[0] != header):
                    return [list(map(_cell, header))] + body
                return body
        if "columns" in table and isinstance(table["columns"], dict):  # pandas "dict" orient
            cols = list(table["columns"].keys())
            n = max(len(v) for v in table["columns"].values())
            return [cols] + [[_cell(table["columns"][c][i]) for c in cols] for i in range(n)]
        return [[k, _cell(v)] for k, v in table.items()]
    if isinstance(table, list):
        if not table:
            return []
        if all(isinstance(r, dict) for r in table):
            cols = []
            for r in table:
                for k in r:
                    if k not in cols:
                        cols.append(k)
            return [cols] + [[_cell(r.get(c)) for c in cols] for r in table]
        if all(isinstance(r, (list, tuple)) for r in table):
            return [[_cell(c) for c in r] for r in table]
        return [[_cell(c)] for c in table]
    return [[str(table)]]


def load_xlsx_grid(path: str) -> List[List[Any]]:
    from openpyxl import load_workbook
    ws = load_workbook(path, data_only=True).active
    return [[_cell(v) for v in row] for row in ws.iter_rows(values_only=True)]


def load_csv_grid(path: str) -> List[List[Any]]:
    for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
        try:
            with open(path, "r", encoding=enc, newline="") as f:
                return [row for row in csv.reader(f)]
        except UnicodeDecodeError:
            continue
    raise DatasetNotReady(f"could not decode {path}")


def _first_existing(*paths: str) -> Optional[str]:
    for p in paths:
        if p and os.path.exists(p):
            return p
    return None


def _find_files(root: str, patterns: List[str]) -> List[str]:
    out = []
    for pat in patterns:
        out.extend(glob.glob(os.path.join(root, "**", pat), recursive=True))
    return sorted(set(out))


def _pick(d: Dict, *keys, default=None):
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return default


# ----------------------------------------------------------------------------- loaders

def load_hitab(root: str) -> List[Dict]:
    d = os.path.join(root, "hitab")
    qfile = _first_existing(os.path.join(d, "test_samples.jsonl"), os.path.join(d, "test_samples_clean.jsonl"))
    if not qfile:
        raise DatasetNotReady("HiTab questions missing: run  python prepare_data.py --dataset hitab")
    tdir = os.path.join(d, "tables", "raw")
    if not os.path.isdir(tdir):
        raise DatasetNotReady("HiTab tables missing (dataset/hitab/tables/raw): run  python prepare_data.py --dataset hitab")
    rows = _read_json_any(qfile)
    out = []
    for i, s in enumerate(rows):
        tid = str(s["table_id"])
        with open(os.path.join(tdir, tid + ".json"), "r", encoding="utf-8") as f:
            t = json.load(f)
        out.append({"uid": f"hitab-{s.get('id', i)}", "dataset": "hitab", "index": i, "table_id": tid,
                    "table": to_grid(t.get("texts", t)), "sheet_path": None, "question": s["question"],
                    "answer": _answer_to_str(s.get("answer")), "paragraphs": [],
                    "meta": {"aggregation": s.get("aggregation"), "file": os.path.basename(qfile),
                             "title": t.get("title")}})
    return out


def load_aitqa(root: str) -> List[Dict]:
    path = os.path.join(root, "AIT-QA", "aitqa_clean_questions.json")
    if not os.path.exists(path):
        raise DatasetNotReady("AIT-QA missing: run  python prepare_data.py --dataset aitqa")
    rows = _read_json_any(path)
    return [{"uid": f"aitqa-{s.get('id', i)}", "dataset": "aitqa", "index": i, "table_id": s["table_id"],
             "table": to_grid(s["table"]), "sheet_path": None, "question": s["question"],
             "answer": _answer_to_str(s.get("answers")), "paragraphs": [],
             "meta": {k: s.get(k) for k in ("type", "row_hierarchy_needed", "paraphrase_group")}}
            for i, s in enumerate(rows)]


def load_sstqa(root: str, lang: str = "zh") -> List[Dict]:
    d = os.path.join(root, f"SSTQA-{lang}")
    qfile = os.path.join(d, "test.jsonl")
    if not os.path.exists(qfile):
        raise DatasetNotReady(f"{qfile} not found")
    out = []
    grids: Dict[str, List] = {}
    for i, s in enumerate(_read_json_any(qfile)):
        tid = str(s["table_id"])
        tpath = os.path.join(d, "table", tid + ".xlsx")
        if tid not in grids:
            grids[tid] = load_xlsx_grid(tpath)
        out.append({"uid": f"sstqa_{lang}-{s.get('id', i)}", "dataset": "sstqa" if lang == "zh" else "sstqa_en",
                    "index": i, "table_id": tid, "table": grids[tid], "sheet_path": tpath,
                    "question": s["query"], "answer": _answer_to_str(s.get("label")), "paragraphs": [], "meta": {}})
    return out


# RealHiTBench question types that have a short gold answer (LLM-judge accuracy makes sense).
# "Data Analysis" (open-ended) and "Visualization" (chart code) are excluded by default.
REALHITBENCH_KEEP = ("fact checking", "numerical reasoning", "structure comprehending")


def load_realhitbench(root: str, keep_types=REALHITBENCH_KEEP) -> List[Dict]:
    d = os.path.join(root, "RealHiTBench")
    if not os.path.isdir(d):
        raise DatasetNotReady("RealHiTBench missing: run  python prepare_data.py --dataset realhitbench")
    qfile = _first_existing(os.path.join(d, "QA_final_filter.json"), os.path.join(d, "QA_final.json"))
    if not qfile:
        cands = [p for p in _find_files(d, ["QA*.json"]) if "long" not in os.path.basename(p).lower()]
        qfile = cands[0] if cands else None
    if not qfile:
        raise DatasetNotReady(f"No QA json found under {d}. Files: {os.listdir(d)[:30]}")
    data = _read_json_any(qfile)
    queries = data.get("queries", data) if isinstance(data, dict) else data
    if not isinstance(queries, list):
        raise DatasetNotReady(f"Unexpected structure in {qfile}: top-level keys {list(data)[:10]}")
    xlsx = {os.path.splitext(os.path.basename(p))[0]: p for p in _find_files(d, ["*.xlsx"])}
    csvs = {os.path.splitext(os.path.basename(p))[0]: p for p in _find_files(d, ["*.csv"])}
    out, skipped_type, missing_table = [], 0, 0
    grids: Dict[str, List] = {}
    for i, q in enumerate(queries):
        qtype = str(_pick(q, "QuestionType", "question_type", "Type", default="")).lower()
        if keep_types and qtype and not any(t in qtype for t in keep_types):
            skipped_type += 1
            continue
        fname = str(_pick(q, "FileName", "file_name", "table_id", "TableName", default=""))
        fname = os.path.splitext(os.path.basename(fname))[0]
        sheet_path = xlsx.get(fname)
        if fname not in grids:
            if sheet_path:
                grids[fname] = load_xlsx_grid(sheet_path)
            elif fname in csvs:
                grids[fname] = load_csv_grid(csvs[fname])
            else:
                missing_table += 1
                continue
        answer = _pick(q, "ProcessedAnswer", "FinalAnswer", "Answer", "answer", default="")
        out.append({"uid": f"realhitbench-{_pick(q, 'id', 'QuestionID', default=i)}", "dataset": "realhitbench",
                    "index": i, "table_id": fname, "table": grids[fname], "sheet_path": sheet_path,
                    "question": _pick(q, "Question", "question"), "answer": _answer_to_str(answer),
                    "paragraphs": [], "meta": {"type": qtype, "subtype": _pick(q, "SubQType", "sub_type")}})
    print(f"RealHiTBench: {len(out)} usable questions from {os.path.basename(qfile)} "
          f"(skipped {skipped_type} non-QA types, {missing_table} with missing tables)")
    if not out:
        raise DatasetNotReady("RealHiTBench: no usable questions. Send the printed message to your assistant.")
    return out


def _mmqa_tables(raw) -> List[Any]:
    """Return a list of sub-tables from the many encodings MMQA mirrors use."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return [raw]  # markdown / plain text table
    if isinstance(raw, dict):
        # {"name": table, ...} mapping of several tables, or a single table dict
        if raw and all(isinstance(v, (dict, list)) for v in raw.values()) and not any(
                k in raw for k in ("header", "rows", "columns", "data", "texts", "table")):
            return list(raw.values())
        return [raw]
    if isinstance(raw, list) and raw:
        first = raw[0]
        if isinstance(first, dict) and any(k in first for k in ("header", "rows", "columns", "data", "texts", "table",
                                                                "table_content")):
            return raw  # list of table dicts
        if isinstance(first, list) and first and isinstance(first[0], list):
            return raw  # list of grids
        if isinstance(first, str) and all(isinstance(x, str) for x in raw) and any("|" in x for x in raw[:1]):
            return raw  # list of markdown tables
    return [raw]


def load_mmqa(root: str) -> List[Dict]:
    d = os.path.join(root, "MMQA")
    files = [p for p in (_find_files(d, ["*three_table*.json", "*three_table*.jsonl"]) if os.path.isdir(d) else [])]
    if not files:
        raise DatasetNotReady("MMQA missing: run  python prepare_data.py --dataset mmqa")
    data = _read_json_any(files[0])
    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list)), [])
    out = []
    skipped = 0
    for i, s in enumerate(data):
        q = _pick(s, "Question", "question", "query")
        a = _pick(s, "answer", "Answer", "answers", "gold_answer")
        if a in ([], {}):
            a = None
        raw = _pick(s, "tables", "table", default=[])
        names = _pick(s, "table_names", "table_name", "table_title", default=[])
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                pass
        if isinstance(raw, dict) and isinstance(raw.get("tables"), list):
            # HF processed MMQA wraps the tables together with keys and the gold SQL query;
            # keep ONLY the tables (the SQL would leak the answer)
            names = raw.get("table_names") or names
            raw = raw["tables"]
        if isinstance(names, str):
            try:
                parsed = json.loads(names)
                names = parsed if isinstance(parsed, list) else [names]
            except json.JSONDecodeError:
                names = [names]
        names = [n for n in (names or []) if n not in (None, "None")]
        if q is None or a is None:
            skipped += 1  # records without a question or gold answer cannot be evaluated
            continue
        if isinstance(raw, dict) and not any(k in raw for k in ("header", "rows", "columns", "data", "texts", "table")) \
                and all(isinstance(v, (dict, list)) for v in raw.values()):
            names = list(raw.keys())
        tables = _mmqa_tables(raw)
        # concatenate sub-tables vertically with a name row, keeping each one's header
        grid: List[List[Any]] = []
        for j, t in enumerate(tables):
            if len(tables) > 1 or names:
                name = names[j] if j < len(names) else f"table_{j + 1}"
                grid.append([f"sub_table_name: {name}"])
            grid.extend(to_grid(t))
        text = _pick(s, "text", "paragraphs", default=[])
        paragraphs = [text] if isinstance(text, str) and text.strip() else (text if isinstance(text, list) else [])
        out.append({"uid": f"mmqa-{_pick(s, 'id_', 'id', 'original_dataset_id', default=i)}-{i}", "dataset": "mmqa",
                    "index": i, "table_id": f"mmqa-{i}", "table": grid, "sheet_path": None, "question": q,
                    "answer": _answer_to_str(a), "paragraphs": [str(p) for p in paragraphs],
                    "meta": {"source_file": os.path.basename(files[0]), "source": s.get("dataset_name")}})
    if skipped:
        print(f"MMQA: skipped {skipped} records without a question/answer")
    if not out:
        first = data[0] if data else {}
        sample = {k: str(v)[:200] for k, v in first.items()} if isinstance(first, dict) else str(first)[:400]
        raise DatasetNotReady(f"MMQA: no usable records. First record (shortened): {sample}")
    if out and not any(len(x["table"]) > 1 for x in out[:20]):
        sample = json.dumps(data[0].get("table", data[0]), ensure_ascii=False, default=str)[:600]
        raise DatasetNotReady(f"MMQA tables could not be parsed. Sample of the table field: {sample}")
    return out


def load_dataset(name: str, sample: Optional[int] = None, seed: int = 42) -> List[Dict]:
    root = str(get_dataset_root())
    name = name.lower()
    if name == "hitab":
        data = load_hitab(root)
    elif name == "aitqa":
        data = load_aitqa(root)
    elif name == "sstqa":
        data = load_sstqa(root, "zh")
    elif name == "sstqa_en":
        data = load_sstqa(root, "en")
    elif name == "realhitbench":
        data = load_realhitbench(root)
    elif name == "mmqa":
        data = load_mmqa(root)
    else:
        raise ValueError(f"unknown dataset {name}; choose from {DATASETS}")
    if sample and sample < len(data):
        rng = random.Random(seed)
        keep = sorted(rng.sample(range(len(data)), sample))
        data = [data[i] for i in keep]
    return data
