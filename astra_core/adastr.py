"""
AdaSTR: Adaptive Semantic Tree Reconstruction with the Evaluator-Guided Refinement Loop
(ASTRA paper, Sections 3.2.1-3.2.3 and Appendices A.2 / F).

    1. Header Identification & Normalization (HIN)  -> normalized headers
    2. Hierarchy Identification (HID)                -> hierarchy definition D_hier
    3. Adaptive synthesis: DSP ("normal") / SRE ("enhanced") / PSS ("code_based"), chosen by the
       Appendix F.1 policy (alpha=0.6, mu=80, eta=0.3, n_high=1000)
    4. Evaluator: Information Coverage and Structural Integrity
       accept if coverage >= 0.80 and structure >= 0.70 (paper thresholds), at most 3 attempts;
       structural deficiency -> redo HID with feedback and rebuild;
       information omission -> keep the tree and ask the LLM to add the missing values;
       if no attempt passes, keep the attempt with the best average of the two scores.
"""

import json
import time
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import Workbook

from table2tree import (
    convert_cell_positions_to_values,
    excel_to_markdown_with_cell_ref,
    llm_based_converter,
    select_adaptive_tree_mode,
)
from model_clients import InsufficientBalanceError
from tree_quality_evaluator import evaluate_tree_quality

COVERAGE_THRESHOLD = 0.80
STRUCTURE_THRESHOLD = 0.70
MAX_ATTEMPTS = 3

SUPPLEMENT_PROMPT = """You are a data transformation engine. A table was converted into a nested JSON tree, but
some cell values from the table are MISSING from the tree.

Rewrite the COMPLETE JSON tree so that every non-empty table cell is represented, while strictly keeping the
existing hierarchy (same top-level structure, same key naming style). Only add what is missing; do not
remove or rename existing keys.

[Table]
{table}

[Hierarchy definition]
{hierarchy}

[Current JSON tree]
{tree}

[Examples of values missing from the tree] (not exhaustive: about {n_missing} unique values are missing)
{missing}

Output only the complete corrected JSON tree inside a ```json code block."""

STRUCTURE_FEEDBACK = """

[EVALUATOR FEEDBACK FROM A PREVIOUS ATTEMPT]
The tree built from your previous hierarchy definition had structural errors: {pct:.0%} of its root-to-leaf
paths did not match the row/column layout of the table. Examples of broken paths:
{examples}
Re-examine which headers are true hierarchy keys (row/column groupings) and which are value leaves, and
produce a corrected hierarchy definition."""


try:
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
except Exception:  # pragma: no cover
    import re as _re
    ILLEGAL_CHARACTERS_RE = _re.compile(r"[\000-\010]|[\013-\014]|[\016-\037]")


def sheet_from_table(table: List[List[Any]]):
    """In-memory openpyxl sheet for tables that come as lists (HiTab, AIT-QA, ...), so SRE can address cells."""
    wb = Workbook()
    ws = wb.active
    for r, row in enumerate(table, start=1):
        for c, val in enumerate(row or [], start=1):
            if val is None:
                continue
            if not isinstance(val, (str, int, float, bool)):
                val = str(val)
            if isinstance(val, str):
                val = ILLEGAL_CHARACTERS_RE.sub("", val)  # control characters are not allowed in worksheets
            ws.cell(row=r, column=c, value=val)
    return ws


def _scores(table, tree) -> Tuple[float, float, Dict]:
    try:
        m = evaluate_tree_quality(table, tree)
        cov = float(m.get("coverage", {}).get("coverage_rate", 0.0))
        struct = float(m.get("positioning", {}).get("positioning_accuracy", 0.0))
        return cov, struct, m
    except Exception as e:  # evaluator must never kill a run
        print(f"⚠️  quality evaluation failed: {e}")
        return 0.0, 0.0, {}


def rule_based_tree(table: List[List[Any]]) -> Dict:
    """Last-resort deterministic tree (no LLM): the first row of each block is the header, every following row
    becomes {first cell: {header: value}}. Blocks start at rows like "sub_table_name: X" (MMQA)."""
    def clean(v):
        return "" if v is None else str(v).strip()

    blocks, current_name, current = [], None, []
    for row in table:
        cells = [clean(c) for c in (row or [])]
        if len([c for c in cells if c]) == 1 and cells and cells[0].lower().startswith("sub_table_name:"):
            if current:
                blocks.append((current_name, current))
            current_name, current = cells[0].split(":", 1)[1].strip() or None, []
            continue
        if any(cells):
            current.append(cells)
    if current:
        blocks.append((current_name, current))

    def block_tree(rows):
        header = rows[0]
        out: Dict[str, Any] = {}
        for i, r in enumerate(rows[1:], 1):
            key = r[0] if r and r[0] else f"row {i}"
            while key in out:
                key = f"{key} ({i})"
            out[key] = {(header[j] if j < len(header) and header[j] else f"column {j + 1}"): r[j]
                        for j in range(1, len(r)) if r[j] != ""}
            if not out[key]:
                out[key] = r[0]
        return out if out else {"columns": header}

    if not blocks:
        return {"table": "empty"}
    if len(blocks) == 1 and blocks[0][0] is None:
        return block_tree(blocks[0][1])
    return {(name or f"table {k + 1}"): block_tree(rows) for k, (name, rows) in enumerate(blocks)}


class AdaSTRBuilder:
    def __init__(self, model_name: str, model_type: str = "oai", temperature: float = 0.0,
                 mode: str = "adaptive", refine: bool = True, context_limit: int = 32768,
                 coverage_threshold: float = COVERAGE_THRESHOLD,
                 structure_threshold: float = STRUCTURE_THRESHOLD, max_attempts: int = MAX_ATTEMPTS,
                 verbose: bool = False):
        self.model_name = model_name
        self.model_type = model_type
        self.temperature = temperature
        self.mode = mode
        self.refine = refine
        self.context_limit = context_limit
        self.cov_th = coverage_threshold
        self.struct_th = structure_threshold
        self.max_attempts = max_attempts if refine else 1
        self.conv = llm_based_converter(model_type, model_name)
        self.conv.if_print_prompt = verbose

    # ---------------- stages ----------------

    def _hin_hid(self, mode: str, table, md_table, feedback: str = "") -> Tuple[str, str]:
        if mode == "enhanced":
            headers = self.conv.header_analysis_norm_enhance(md_table, self.temperature)
            hierarchy = self.conv.hierarchy_definition_enhance(md_table, headers + feedback, self.temperature)
        else:
            headers = self.conv.header_analysis_norm(table, self.temperature)
            hierarchy = self.conv.hierarchy_definition(table, headers + feedback, self.temperature)
        return headers, hierarchy

    def _redo_hid(self, mode: str, table, md_table, headers: str, feedback: str) -> str:
        if mode == "enhanced":
            return self.conv.hierarchy_definition_enhance(md_table, headers + feedback, self.temperature)
        return self.conv.hierarchy_definition(table, headers + feedback, self.temperature)

    def _synthesize(self, mode: str, table, sheet, md_table, headers: str, hierarchy: str) -> Dict:
        if mode == "normal":
            out = self.conv.final_json_tree_construction(table, headers, hierarchy, self.temperature)
            return self.conv.parse_json_with_merge_oai(out)
        if mode == "enhanced":
            out = self.conv.final_json_tree_construction_enhance(md_table, headers, hierarchy, self.temperature)
            tree = self.conv.parse_json_with_merge_oai(out)
            return convert_cell_positions_to_values(tree, sheet)
        tree = self.conv.code_based_tree_construction(table=table, Normalized_headers=headers,
                                                      Hierarchy_definition=hierarchy,
                                                      temperature=self.temperature)
        if not tree:
            raise RuntimeError("PSS code generation produced an empty tree")
        return tree

    def _supplement(self, table, hierarchy: str, tree: Dict, metrics: Dict) -> Optional[Dict]:
        tree_json = json.dumps(tree, ensure_ascii=False, default=str)
        if len(tree_json) > 120000:
            return None  # too large to rewrite token-by-token; rebuild instead
        cov = metrics.get("coverage", {})
        prompt = SUPPLEMENT_PROMPT.format(
            table=json.dumps(table, ensure_ascii=False, default=str), hierarchy=hierarchy, tree=tree_json,
            n_missing=cov.get("missing_values", "?"),
            missing=json.dumps(cov.get("missing_cells_list", []), ensure_ascii=False))
        out = self.conv.oaimodel.generate(prompt, temperature=self.temperature)
        return self.conv.parse_json_with_merge_oai(out)

    # ---------------- main entry ----------------

    def build(self, table: List[List[Any]], sheet=None) -> Tuple[Dict, Dict]:
        t0 = time.time()
        if sheet is None:
            sheet = sheet_from_table(table)
        mode = self.mode
        stats = {}
        if mode == "adaptive":
            mode, stats = select_adaptive_tree_mode(table=table, sheet=sheet, model_name=self.model_name,
                                                    context_limit=self.context_limit)
            print(f"🧠 AdaSTR mode: {mode.upper()} ({stats.get('decision_reason', '')[:120]})")
        md_table = excel_to_markdown_with_cell_ref(sheet) if mode == "enhanced" else None

        attempts: List[Dict] = []
        refinement_tried = False
        headers = hierarchy = None
        tree = None
        action = "initial"
        for attempt in range(1, self.max_attempts + 1):
            try:
                if headers is None:
                    headers, hierarchy = self._hin_hid(mode, table, md_table)
                if action == "supplement" and tree is not None:
                    new_tree = self._supplement(table, hierarchy, tree, attempts[-1]["metrics"])
                    tree = new_tree if new_tree else self._synthesize(mode, table, sheet, md_table, headers, hierarchy)
                else:
                    tree = self._synthesize(mode, table, sheet, md_table, headers, hierarchy)
            except InsufficientBalanceError:
                raise  # out of money: stop the run, never record it as a failed tree
            except Exception as e:
                print(f"⚠️  attempt {attempt} ({mode}) failed: {e}")
                if attempts:
                    # a refinement attempt failed (e.g. malformed JSON): keep the best tree built so far
                    print("↩️  keeping the best tree from the previous attempts")
                    refinement_tried = True
                    break
                if mode != "code_based":
                    print("🔄 falling back to PSS (code_based)")
                    mode, headers, hierarchy, action = "code_based", None, None, "initial"
                    continue
                print("🔄 falling back to DSP (normal)")
                mode, headers, hierarchy, action = "normal", None, None, "initial"
                continue

            cov, struct, metrics = _scores(table, tree) if self.refine else (None, None, {})
            attempts.append({"tree": tree, "mode": mode, "coverage": cov, "structure": struct,
                             "action": action, "metrics": metrics})
            if not self.refine:
                break
            print(f"📊 attempt {attempt}: coverage={cov:.3f} structure={struct:.3f} ({action})")
            if cov >= self.cov_th and struct >= self.struct_th:
                break
            if len(attempts) >= 2:
                prev = attempts[-2]
                no_gain = ((action == "rebuild_hierarchy" and struct <= prev["structure"] + 0.02) or
                           (action == "supplement" and cov <= prev["coverage"] + 0.02))
                if no_gain:  # cost control: the targeted fix did not help, keep the best tree so far
                    print("⏹️  refinement did not improve the score; keeping the best attempt")
                    break
            if attempt == self.max_attempts:
                break
            refinement_tried = True
            if struct < self.struct_th:
                pos = metrics.get("positioning", {})
                examples = json.dumps([e.get("path") for e in pos.get("invalid_paths_examples", [])][:5],
                                      ensure_ascii=False, default=str)
                feedback = STRUCTURE_FEEDBACK.format(pct=1 - struct, examples=examples)
                hierarchy = self._redo_hid(mode, table, md_table, headers, feedback)
                action = "rebuild_hierarchy"
            else:
                action = "supplement"

        if not attempts:
            # every LLM mode failed (malformed JSON, odd characters ...): never lose the question
            print("🧱 all LLM modes failed; using the deterministic rule-based tree")
            tree = rule_based_tree(table)
            cov, struct, metrics = _scores(table, tree) if self.refine else (None, None, {})
            attempts.append({"tree": tree, "mode": "rule_fallback", "coverage": cov or 0.0,
                             "structure": struct or 0.0, "action": "rule_fallback", "metrics": metrics})
        if self.refine:
            passed = [a for a in attempts if a["coverage"] >= self.cov_th and a["structure"] >= self.struct_th]
            best = passed[-1] if passed else max(attempts, key=lambda a: (a["coverage"] + a["structure"]) / 2)
        else:
            best = attempts[-1]
        info = {
            "mode": best["mode"],
            "initial_mode": stats.get("selected_mode", self.mode),
            "attempts": len(attempts),
            "refined": refinement_tried,
            "coverage": best["coverage"],
            "structure": best["structure"],
            "actions": [a["action"] for a in attempts],
            "seconds": round(time.time() - t0, 2),
            "table_stats": {k: stats.get(k) for k in ("n", "total_tokens_S", "budget_B", "avg_cell_tokens",
                                                       "long_cell_ratio")} if stats else {},
        }
        return best["tree"], info
