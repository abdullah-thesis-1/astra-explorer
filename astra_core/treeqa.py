"""
DuTR: Dual-Mode Tree Reasoning (ASTRA paper, Section 3.3 and Algorithms 1-3).

Textual reasoning  = Adaptive Tree Navigation
    Algorithm 1: route each question to Leaf-to-Root or Root-to-Leaf
    Algorithm 2: Leaf-to-Root  (top-k1 leaves by embedding, LLM filter, expand depth k <= Kmax, early stop)
    Algorithm 3: Root-to-Leaf  (top-k2 paths by embedding as guidance G, LLM child selection, early stop)
Symbolic reasoning = Symbolic Tree Manipulation
    structural skeleton + targeted code examples + sandboxed execution + self-correction loop

Paper defaults (Appendix A.2): k1 = 50, k2 = 5, Kmax = 5, QA temperature = 0.3,
embedding model = Multilingual-E5-Large.
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from astra_config import get_default_embedding_path
from model_clients import ModelClient, OpenaimodelClient
from table2tree import normalize_tree_none_values

try:  # heavy deps are optional so the module can be imported without a GPU stack
    import torch
    import torch.nn.functional as F
except Exception:  # pragma: no cover
    torch = None
    F = None


# --------------------------------------------------------------------------------------
# Tree helpers
# --------------------------------------------------------------------------------------

def _is_scalar(v) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def _is_leaf_value(v) -> bool:
    """A value that terminates a path: a scalar or a list of scalars."""
    return _is_scalar(v) or (isinstance(v, list) and all(_is_scalar(x) for x in v))


def iter_leaves(tree: Any, path: Tuple[str, ...] = ()) -> List[Tuple[Tuple[str, ...], Any]]:
    """All (path, value) pairs where value is a scalar / list of scalars. Path includes the leaf key."""
    out = []
    if isinstance(tree, dict):
        for k, v in tree.items():
            p = path + (str(k),)
            if _is_leaf_value(v):
                out.append((p, v))
            else:
                out.extend(iter_leaves(v, p))
    elif isinstance(tree, list):
        for i, item in enumerate(tree):
            p = path + (f"[{i}]",)
            if _is_leaf_value(item):
                out.append((p, item))
            else:
                out.extend(iter_leaves(item, p))
    return out


def iter_internal_paths(tree: Any, path: Tuple[str, ...] = ()) -> List[Tuple[str, ...]]:
    """All paths that end at a dict / list node (internal nodes)."""
    out = []
    if isinstance(tree, dict):
        for k, v in tree.items():
            p = path + (str(k),)
            if not _is_leaf_value(v):
                out.append(p)
                out.extend(iter_internal_paths(v, p))
    elif isinstance(tree, list):
        for i, item in enumerate(tree):
            if not _is_leaf_value(item):
                p = path + (f"[{i}]",)
                out.append(p)
                out.extend(iter_internal_paths(item, p))
    return out


def get_by_path(tree: Any, path: Tuple[str, ...]) -> Any:
    cur = tree
    for key in path:
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        elif isinstance(cur, list) and key.startswith("[") and key.endswith("]"):
            try:
                cur = cur[int(key[1:-1])]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return cur


def leaf_to_text(path: Tuple[str, ...], value: Any) -> str:
    return " | ".join(path) + f": {value}"


def merge_paths(paths: List[Tuple[str, ...]]) -> List[Tuple[str, ...]]:
    """Drop duplicate paths and paths already covered by a shorter (ancestor) path."""
    uniq = sorted(set(paths), key=len)
    kept: List[Tuple[str, ...]] = []
    for p in uniq:
        if not any(p[: len(a)] == a for a in kept):
            kept.append(p)
    return kept


def build_skeleton(tree: Any, max_str: int = 40, max_children: int = 40, keep_children: int = 15,
                   max_list: int = 10) -> Any:
    """Structural skeleton for symbolic reasoning: all keys kept, verbose values truncated, very wide
    homogeneous levels collapsed (the code still runs on the full tree)."""
    if isinstance(tree, dict):
        items = list(tree.items())
        if len(items) > max_children:
            shapes = {json.dumps(sorted(v.keys())) if isinstance(v, dict) else type(v).__name__ for _, v in items}
            if len(shapes) <= 2:
                shown = {k: build_skeleton(v, max_str, max_children, keep_children, max_list)
                         for k, v in items[:keep_children]}
                shown["..."] = (f"<{len(items) - keep_children} more keys with the same structure, e.g. "
                                f"{', '.join(repr(k) for k, _ in items[keep_children:keep_children + 5])}>")
                return shown
        return {k: build_skeleton(v, max_str, max_children, keep_children, max_list) for k, v in items}
    if isinstance(tree, list):
        if len(tree) > max_list:
            return [build_skeleton(x, max_str, max_children, keep_children, max_list) for x in tree[:max_list]] + \
                   [f"<{len(tree) - max_list} more items>"]
        return [build_skeleton(x, max_str, max_children, keep_children, max_list) for x in tree]
    if isinstance(tree, str) and len(tree) > max_str:
        return tree[:max_str] + "…"
    return tree


def _truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + f"\n...[truncated {len(text) - max_chars} characters]"


# --------------------------------------------------------------------------------------
# Prompts
# --------------------------------------------------------------------------------------

ROUTER_PROMPT = """You are planning how to search a table that has been converted into a hierarchical JSON tree.

Two search strategies exist:
A) Root-to-Leaf: start at the root and walk down the branches named in the question. Best for LOOKUP questions
   about specific, named entities/attributes (e.g. "What was the 2019 revenue of segment X?").
B) Leaf-to-Root: first collect all individual values that look relevant anywhere in the tree, then add parent
   context. Best for AGGREGATION questions over scattered data points: counting, summing, averaging, ranking,
   comparing many items, finding max/min, or conditions ("how many ... more than ...", "which ... highest").

Top-level keys of the tree: {top_keys}

Question: {question}

Answer with a single letter, A or B.
Strategy:"""

LEAF_FILTER_PROMPT = """You are a table analysis expert. Below are candidate data points (leaf nodes) from a table
represented as a tree. Each line is: index) path of headers | ... : value

Select the data points that are needed (or possibly needed) to answer the question. When the question involves
counting, ranking, comparison or aggregation, keep ALL data points that could be part of the computation.
Do not answer the question.

Question: {question}

Candidates:
{candidates}

Respond with the indices only, in the format:
Selected: [i, j, k, ...]"""

CHECK_PROMPT = """You are a table analysis expert. Decide whether the evidence below (extracted from a table tree;
each line is a path of headers followed by its data) is SUFFICIENT to answer the question.

Question: {question}

Evidence:
{evidence}
{paragraphs}
Be strict about completeness:
- Questions that COUNT, SUM, AVERAGE, LIST ALL, or find the MAX/MIN/"which is highest" over a group need the
  COMPLETE group (e.g. the whole parent node with all its items). A few scattered values are NOT sufficient,
  unless the evidence clearly contains every item of that group.
- A direct lookup of one value is sufficient once that exact value is present.

If the evidence is sufficient, answer the question. Rules for the answer:
{answer_rules}
Respond ONLY with JSON:
{{"sufficient": true or false, "answer": "<answer, or empty string if not sufficient>"}}"""

ANSWER_RULES = """- For "which/what/who" questions give the item's NAME as written in the table (not a row number such as
  "序号5", and not a path of headers); never pick a total/subtotal row (合计, 总计, 小计, Total) as an item.
- For "how much/how many/what is the value" questions give the number (apply units if stated).
- For "difference / gap / decline / decrease / drop / increase / rise / change" questions give the size of the change
  as a POSITIVE number (e.g. "declined by 12" -> 12), unless the question explicitly asks for a signed value.
- Yes/no questions (是否 / 是不是 / 有没有 / is / are / does) -> answer Yes or No (是 / 否 for Chinese questions).
- "List all" / "what are" questions -> list EVERY matching item, separated by commas.
- When several values are asked "respectively", list them in the order the question names them.
- Keep the answer short and in the language of the question."""

NODE_SELECTION_PROMPT = """You are a table analysis expert. Help me choose which child nodes to search next in a table
that was converted into a hierarchical tree.

Rules:
1. Do NOT answer the question; only choose nodes to explore.
2. Use only the node names and the question; no outside knowledge.
3. Direct lookup (question names specific items) -> select only those nodes.
   Conditional / aggregate question (filters, ranking, "all", "list", "how many", sum, average, max/min)
   -> select ALL child nodes that could contain qualifying items; when unsure, include the node.

Current path: {path}
Children of "{parent}": {children}
Question: {question}
{guide}
Respond in the format:
Selected nodes: ["node name 1", "node name 2", ...]"""

FINAL_ANSWER_PROMPT = """You are a highly skilled table analysis expert. Answer the question using the reasoning
paths (extracted from a table tree; each line is a path of headers followed by its data) and the text.

Rules:
1. Put your final answer in square brackets at the end, for example: [answer].
2. Always give your best answer from the evidence. Do NOT answer "cannot be determined" / "无法确定" / "无法判断".
3. Only for numeric answers: check for units (e.g. thousand, million, %) and give the correctly scaled value.
4. Count, sum or compare carefully, item by item, before writing the answer.
{answer_rules}

## Reasoning paths:
{paths}

## Text:
{paragraphs}

## Question:
{question}

## Final answer:"""

SYMBOLIC_PROMPT = """You are an expert Python programmer who extracts information from nested dictionaries.
Write a safe Python script that answers the question using the dictionary `tree_table`.

# Instructions
1. `tree_table` (a Python dict) already exists in the execution context. Below you see its STRUCTURE
   (all keys, long values shortened, very wide levels abbreviated with "..."). Your code runs on the FULL tree.
2. Use loops, if-statements, helper functions (def) and variables as needed.
3. Assign the final answer to a variable named `final_answer`.
4. Put the script between <python_code> and </python_code> tags.
5. Values are often strings such as "1,234", "(0.13)", "12.5%", "$5,813" or "-": convert them carefully.

# Safety constraints (code violating them is rejected)
* Do NOT use import, eval, exec, open, print, or anything starting with "__".
* Allowed built-ins: sum, len, int, float, str, list, dict, set, min, max, round, sorted, next, abs,
  tuple, range, isinstance, iter, any, all, zip, enumerate, reversed, type, bool, map, filter.
* Do NOT paste the tree or the question into the code.

# Answer type
* "Which/What/Who" questions -> final_answer is the item's NAME string as it appears in the table: if a key looks
  like "header - name", return only the name part; never return a total/subtotal row (合计, 总计, 小计, Total)
  as the answer of a max/min/which question (skip such rows when comparing).
* Yes/no questions (是否 / is / are / does) -> final_answer is "Yes"/"No" ("是"/"否" for Chinese questions).
* "List all / what are" questions -> a list with EVERY matching item.
* "How much/How many/What is the value" questions -> final_answer is the number.
* "difference / gap / decline / decrease / drop / increase / rise / change" questions -> give the size of the change as a POSITIVE number (e.g. use abs()), unless the question explicitly asks for a signed value.
* "Respectively" questions -> a list in the order the question names the items.
{examples}
## tree_table structure:
{tree}

## Question:
{question}

## Your Python code:"""

CODE_EXAMPLES = """
# Code examples (adapt key names to the actual tree)
Example 1 - selection: "What was the fuel cost in 2019?"
<python_code>
final_answer = tree_table["Operating expenses"]["Fuel and oil"]["2019"]
</python_code>

Example 2 - aggregation with number parsing: "What is the total of all quarterly sales for Product A?"
<python_code>
def to_num(s):
    s = str(s).strip().replace(",", "").replace("$", "").replace("%", "")
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v

total = 0
for quarter, value in tree_table["Product A"].items():
    v = to_num(value)
    if v is not None:
        total += v
final_answer = total
</python_code>

Example 3 - comparison / argmax over children: "Which region had the highest percent?"
<python_code>
def to_num(s):
    s = str(s).strip().replace(",", "").replace("%", "")
    try:
        return float(s)
    except ValueError:
        return None

best_name, best_val = None, None
for region, attrs in tree_table["Regional statistics"].items():
    v = to_num(attrs.get("percent"))
    if v is not None and (best_val is None or v > best_val):
        best_name, best_val = region, v
final_answer = best_name
</python_code>

Example 4 - counting children: "How many items are listed under Fixed Expenses in Q1?"
<python_code>
final_answer = len(tree_table["Manufacturing Overhead Budget"]["Fixed Expenses"]["Quarter 1"].keys())
</python_code>
"""

SYMBOLIC_RETRY_SUFFIX = """

# IMPORTANT: your previous code failed. Read the error and fix the code.
## Previous code:
{code}
## Error:
{error}
"""


# --------------------------------------------------------------------------------------
# TreeQA
# --------------------------------------------------------------------------------------

class TreeQA:
    """Tree-based QA (DuTR). Public API used by the pipeline:
        process_question(tree, table, question, paragraphs) -> (result_dict, final_answer_text)
        symbolic_tree_qa(tree, table, question)           -> {"answer", "generated_code", "error"}
    """

    def __init__(
        self,
        model_type="oai",
        model_name="deepseek-flash",
        api_key="",
        base_url="",
        using_embedding=True,
        embedding_path=None,
        embedding_model_name="",
        embedding_api_key="",
        embedding_base_url="",
        temperature: float = 0.3,
        strategy: str = "adaptive",          # adaptive | root2leaf | leaf2root
        k1: int = 50,
        k2: int = 5,
        k_max: int = 5,
        max_checks: int = 5,                 # early-stopping checks per question in Root-to-Leaf
        max_selection_calls: int = 40,       # safety cap on LLM child-selection calls per question
        use_code_examples: bool = True,
        use_skeleton: bool = True,
        self_correction: bool = True,
        max_evidence_chars: int = 60000,
    ):
        self.model_type = model_type
        self.model_name = model_name
        self.using_embedding = using_embedding
        self.temperature = temperature
        self.strategy = strategy
        self.k1, self.k2, self.k_max = k1, k2, k_max
        self.max_checks = max_checks
        self.max_selection_calls = max_selection_calls
        self.use_code_examples = use_code_examples
        self.use_skeleton = use_skeleton
        self.self_correction = self_correction
        self.max_evidence_chars = max_evidence_chars

        self.model_client = ModelClient()
        self.oaimodel_client = OpenaimodelClient(model=model_name, api_key=api_key, base_url=base_url)

        self.embedding_api_mode = bool(embedding_model_name)
        self.embedding_model = None
        if using_embedding:
            if torch is None:
                raise ImportError("Embedding retrieval needs torch + sentence-transformers. Install them or use --no-embedding.")
            if self.embedding_api_mode:
                from openai import OpenAI
                self._embedding_client = OpenAI(api_key=embedding_api_key or api_key,
                                                base_url=embedding_base_url or base_url)
                self._embedding_model_name = embedding_model_name
            else:
                import sentence_transformers
                path = embedding_path or get_default_embedding_path() or "intfloat/multilingual-e5-large"
                self.embedding_model = sentence_transformers.SentenceTransformer(path)
                self._e5 = "e5" in str(path).lower()
        print(f"TreeQA model={model_name} strategy={strategy} embedding={using_embedding} "
              f"k1={k1} k2={k2} Kmax={k_max} T={temperature}")

    # ---------------- LLM / embedding plumbing ----------------

    def _llm(self, prompt: str, temperature: Optional[float] = None, max_length: int = 8192) -> str:
        t = self.temperature if temperature is None else temperature
        if self.model_type == "oai":
            return self.oaimodel_client.generate(prompt, temperature=t, max_length=max_length) or ""
        return self.model_client.test_generate_stream(prompt, temperature=t) or ""

    def _embed_rank(self, query: str, texts: List[str], top_k: int) -> List[int]:
        """Indices of the top_k texts most similar to the query."""
        if not texts:
            return []
        if not self.using_embedding:
            return list(range(min(top_k, len(texts))))
        if self.embedding_api_mode:
            resp = self._embedding_client.embeddings.create(model=self._embedding_model_name, input=[query] + texts)
            emb = torch.tensor([d.embedding for d in sorted(resp.data, key=lambda d: d.index)], dtype=torch.float32)
        else:
            q = ("query: " + query) if self._e5 else query
            p = [("passage: " + t) if self._e5 else t for t in texts]
            emb = torch.tensor(self.embedding_model.encode([q] + p, normalize_embeddings=True, batch_size=64),
                               dtype=torch.float32)
        emb = F.normalize(emb, p=2, dim=1)
        scores = (emb[0:1] @ emb[1:].T).squeeze(0)
        k = min(top_k, len(texts))
        return torch.topk(scores, k).indices.tolist()

    @staticmethod
    def _parse_json_obj(text: str) -> Optional[dict]:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if not m:
            return None
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            s = m.group(0)
            suff = re.search(r'"sufficient"\s*:\s*(true|false)', s, re.I)
            ans = re.search(r'"answer"\s*:\s*"(.*?)"\s*\}?\s*$', s, re.S)
            if suff:
                return {"sufficient": suff.group(1).lower() == "true", "answer": ans.group(1) if ans else ""}
            return None

    def _format_evidence(self, tree: Any, paths: List[Tuple[str, ...]]) -> str:
        lines = []
        for p in paths:
            data = get_by_path(tree, p)
            lines.append(" -> ".join(p) + " : " + json.dumps(data, ensure_ascii=False, default=str))
        return _truncate("\n".join(lines), self.max_evidence_chars)

    def _check(self, question: str, evidence: str, paragraphs: str) -> Tuple[bool, str]:
        para = f"\nText:\n{_truncate(paragraphs, 8000)}\n" if paragraphs else ""
        out = self._llm(CHECK_PROMPT.format(question=question, evidence=evidence, paragraphs=para,
                                               answer_rules=ANSWER_RULES))
        obj = self._parse_json_obj(out) or {}
        ready = bool(obj.get("sufficient")) and str(obj.get("answer", "")).strip() != ""
        return ready, str(obj.get("answer", "")).strip()

    def _final_answer(self, question: str, evidence: str, paragraphs: str) -> str:
        return self._llm(FINAL_ANSWER_PROMPT.format(answer_rules=ANSWER_RULES,
                                                    paths=evidence or "(no evidence found)",
                                                    paragraphs=_truncate(paragraphs or "", 8000) or "(none)",
                                                    question=question))

    # ---------------- Algorithm 1: strategy router ----------------

    def choose_strategy(self, tree: Dict[str, Any], question: str) -> str:
        if self.strategy in ("root2leaf", "leaf2root"):
            return self.strategy
        top = list(tree.keys())[:30] if isinstance(tree, dict) else []
        out = self._llm(ROUTER_PROMPT.format(top_keys=json.dumps(top, ensure_ascii=False), question=question),
                        temperature=0.0, max_length=16).strip()
        # Find a standalone letter A/B (e.g. "B", "**B**", "Strategy: B", "B) Leaf-to-Root"). The old parser took
        # the first A or B anywhere in the upper-cased reply, so "Strategy: B" was read as "A" (from "STRATEGY").
        letters = re.findall(r"(?<![A-Za-z])([AaBb])(?![A-Za-z])", out)
        if letters:
            return "leaf2root" if letters[-1].upper() == "B" else "root2leaf"
        low = out.lower()
        return "leaf2root" if ("leaf" in low and "root-to-leaf" not in low) else "root2leaf"

    # ---------------- Algorithm 2: Leaf-to-Root ----------------

    def leaf_to_root(self, tree: Dict[str, Any], question: str, paragraphs: str = "") -> Tuple[List, str, Dict]:
        leaves = iter_leaves(tree)
        info = {"strategy": "leaf2root", "n_leaves": len(leaves), "checks": 0, "depth_used": None}
        if not leaves:
            return [], self._final_answer(question, "", paragraphs), info

        # EmbSort: top-k1 leaves by query similarity
        texts = [leaf_to_text(p, v) for p, v in leaves]
        order = self._embed_rank(question, texts, self.k1) if self.using_embedding else list(range(len(leaves)))
        candidates = [leaves[i] for i in order][: max(self.k1, 1) if self.using_embedding else 400]

        # LLM_filter
        cand_lines = "\n".join(f"{i}) {_truncate(leaf_to_text(p, v), 400)}" for i, (p, v) in enumerate(candidates))
        out = self._llm(LEAF_FILTER_PROMPT.format(question=question, candidates=cand_lines))
        m = re.search(r"Selected\s*[:：]\s*\[(.*?)\]", out, re.S) or re.search(r"\[(.*?)\]", out, re.S)
        idx = []
        if m:
            for tok in re.findall(r"\d+", m.group(1)):
                i = int(tok)
                if 0 <= i < len(candidates) and i not in idx:
                    idx.append(i)
        relevant = [candidates[i] for i in idx] or candidates[: min(10, len(candidates))]
        info["n_relevant"] = len(relevant)

        evidence_paths: List[Tuple[str, ...]] = []
        evidence = ""
        for k in range(0, self.k_max + 1):
            subpaths = []
            for p, _ in relevant:
                cut = len(p) - k
                if cut < 1:
                    cut = 1
                subpaths.append(p[:cut])
            new_paths = merge_paths(subpaths)
            new_evidence = self._format_evidence(tree, new_paths)
            if k > 0 and len(new_evidence) >= self.max_evidence_chars:
                break  # parent context would overflow; keep the previous depth
            evidence_paths, evidence = new_paths, new_evidence
            info["depth_used"] = k
            info["checks"] += 1
            ready, ans = self._check(question, evidence, paragraphs)
            if ready:
                info["early_stop"] = True
                return evidence_paths, f"[{ans}]", info
            if all(len(p) <= 1 for p in new_paths):
                break  # already at the roots
        info["early_stop"] = False
        return evidence_paths, self._final_answer(question, evidence, paragraphs), info

    # ---------------- Algorithm 3: Root-to-Leaf ----------------

    def _guidance(self, tree: Dict[str, Any], question: str) -> List[str]:
        if not self.using_embedding:
            return []
        paths = iter_internal_paths(tree) + [p for p, _ in iter_leaves(tree)]
        texts = [" | ".join(p) for p in paths]
        top = self._embed_rank(question, texts, self.k2)
        return [texts[i] for i in top]

    def _select_children(self, parent: str, children: List[str], question: str, path: List[str],
                         guide: List[str]) -> List[str]:
        guide_txt = ("Paths that look most related to the question (retrieved by semantic similarity, "
                     "use as hints):\n- " + "\n- ".join(guide) + "\n") if guide else ""
        shown = children if len(children) <= 300 else children[:300]
        out = self._llm(NODE_SELECTION_PROMPT.format(path=" -> ".join(path), parent=parent,
                                                     children=json.dumps(shown, ensure_ascii=False),
                                                     question=question, guide=guide_txt), temperature=0.2)
        m = re.search(r"Selected nodes\s*[:：]\s*(\[.*?\])", out, re.S | re.I)
        chosen: List[str] = []
        if m:
            try:
                for c in json.loads(m.group(1)):
                    if str(c) in children and str(c) not in chosen:
                        chosen.append(str(c))
            except json.JSONDecodeError:
                for c in m.group(1).strip("[]").split(","):
                    c = c.strip().strip("\"'")
                    if c in children and c not in chosen:
                        chosen.append(c)
        if not chosen:
            chosen = [c for c in children if f'"{c}"' in out or f"'{c}'" in out]
        return chosen or children  # conservative fallback: explore everything

    def root_to_leaf(self, tree: Dict[str, Any], question: str, paragraphs: str = "") -> Tuple[List, str, Dict]:
        guide = self._guidance(tree, question)
        info = {"strategy": "root2leaf", "guide": guide, "checks": 0, "selection_calls": 0}
        stack: List[Tuple[str, Any, Tuple[str, ...]]] = [("ROOT", tree, ())]
        evidence_paths: List[Tuple[str, ...]] = []
        while stack:
            name, node, path = stack.pop()
            is_record = isinstance(node, dict) and all(_is_leaf_value(v) for v in node.values())
            if _is_leaf_value(node) or is_record or info["selection_calls"] >= self.max_selection_calls:
                if path:
                    evidence_paths.append(path)
                elif isinstance(node, dict):  # the whole tree is a single flat record
                    evidence_paths.extend((str(k),) for k in node)
                # Early stopping is checked once a whole group of selected siblings has been collected, not after
                # every single record: checking after the first row made models stop with partial evidence
                # (e.g. counting 1 of 9 matching rows).
                if stack and path and stack[-1][2][:-1] == path[:-1]:
                    continue
                if info["checks"] < self.max_checks:
                    info["checks"] += 1
                    ready, ans = self._check(question, self._format_evidence(tree, evidence_paths), paragraphs)
                    if ready:
                        info["early_stop"] = True
                        return evidence_paths, f"[{ans}]", info
                continue
            if isinstance(node, list):
                children = {f"[{i}]": v for i, v in enumerate(node)}
            else:
                children = {str(k): v for k, v in node.items()}
            # scalar attributes of a mixed node are kept as evidence directly
            scalar_keys = [k for k, v in children.items() if _is_leaf_value(v)]
            branch_keys = [k for k in children if k not in scalar_keys]
            info["selection_calls"] += 1
            selected = self._select_children(name, list(children.keys()), question, ["ROOT", *path], guide)
            for k in selected:
                if k in scalar_keys:
                    evidence_paths.append(path + (k,))
            for k in reversed([k for k in selected if k in branch_keys]):
                stack.append((k, children[k], path + (k,)))
        info["early_stop"] = False
        evidence_paths = merge_paths(evidence_paths) if evidence_paths else []
        return evidence_paths, self._final_answer(question, self._format_evidence(tree, evidence_paths),
                                                  paragraphs), info

    # ---------------- Textual reasoning entry point ----------------

    def process_question(self, tree_table: Dict[str, Any], original_table: List[List], question: str,
                         whole_paragraph: Any = "") -> Tuple[Dict[str, Any], str]:
        tree = normalize_tree_none_values(tree_table)
        paragraphs = "\n".join(whole_paragraph) if isinstance(whole_paragraph, list) else (whole_paragraph or "")
        if not isinstance(tree, dict):
            tree = {"table": tree}
        strategy = self.choose_strategy(tree, question)
        if strategy == "leaf2root":
            paths, answer, info = self.leaf_to_root(tree, question, paragraphs)
        else:
            paths, answer, info = self.root_to_leaf(tree, question, paragraphs)
        result = {
            "question": question,
            "strategy": strategy,
            "relevant_paths": [list(p) for p in paths],
            "path_details": [{"path": list(p)} for p in paths[:50]],
            "nav_info": info,
        }
        return result, answer

    # ---------------- Symbolic Tree Manipulation ----------------

    def symbolic_tree_qa(self, tree_table: Dict[str, Any], original_table: List[List], question: str,
                         max_iter_num: int = 3) -> Dict[str, Any]:
        tree_view = build_skeleton(tree_table) if self.use_skeleton else tree_table
        tree_str = _truncate(json.dumps(tree_view, indent=1, ensure_ascii=False, default=str), 200000)
        base_prompt = SYMBOLIC_PROMPT.format(examples=CODE_EXAMPLES if self.use_code_examples else "",
                                             tree=tree_str, question=question)
        attempts = max_iter_num if self.self_correction else 1
        last_error, last_code = None, None
        for attempt in range(attempts):
            prompt = base_prompt if attempt == 0 else base_prompt + SYMBOLIC_RETRY_SUFFIX.format(
                code=last_code or "(none)", error=last_error)
            response = self._llm(prompt)
            match = re.search(r"<python_code>(.*?)</python_code>", response, re.DOTALL | re.IGNORECASE)
            if not match:
                match = re.search(r"```python\s*(.*?)```", response, re.DOTALL)
            if not match:
                last_error, last_code = "No code found inside <python_code> tags.", response[-2000:]
                continue
            code = "\n".join(l for l in match.group(1).strip().splitlines() if not l.strip().startswith("#"))
            if not code.strip():
                last_error, last_code = "Empty <python_code> block.", ""
                continue
            try:
                answer = self._safe_eval(code, tree_table)
                return {"answer": answer, "generated_code": code, "error": None, "attempts": attempt + 1}
            except Exception as e:
                last_error, last_code = f"{type(e).__name__}: {e}", code
        return {"answer": None, "generated_code": last_code, "error": last_error, "attempts": attempts}

    def _safe_eval(self, code: str, tree_table: Dict[str, Any]) -> Any:
        """Run generated code with restricted builtins. Safety is checked on the syntax tree, so words
        inside strings (e.g. a key "import participation rate") no longer trigger false alarms."""
        import ast
        try:
            tree = ast.parse(code)
        except SyntaxError as e:
            raise Exception(f"SyntaxError: {e}")
        banned_calls = {"eval", "exec", "open", "compile", "globals", "locals", "vars", "getattr", "setattr",
                        "delattr", "input", "__import__", "breakpoint", "help", "exit", "quit"}
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                raise Exception("Security violation: import statements are not allowed.")
            if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
                raise Exception("Security violation: access to dunder attributes is not allowed.")
            if isinstance(node, ast.Name) and (node.id.startswith("__") or node.id in banned_calls):
                raise Exception(f"Security violation: '{node.id}' is not allowed.")
        safe_builtins = {
            "sum": sum, "len": len, "int": int, "float": float, "str": str, "list": list, "dict": dict,
            "None": None, "True": True, "False": False, "range": range, "isinstance": isinstance,
            "iter": iter, "any": any, "all": all, "zip": zip, "enumerate": enumerate, "reversed": reversed,
            "type": type, "set": set, "min": min, "max": max, "round": round, "sorted": sorted, "next": next,
            "abs": abs, "tuple": tuple, "bool": bool, "map": map, "filter": filter,
            "ValueError": ValueError, "TypeError": TypeError, "KeyError": KeyError, "IndexError": IndexError,
            "ZeroDivisionError": ZeroDivisionError, "Exception": Exception, "StopIteration": StopIteration,
            "AttributeError": AttributeError,
        }
        ctx = {"__builtins__": safe_builtins, "tree_table": tree_table}
        exec(compile(tree, "<generated>", "exec"), ctx)
        if "final_answer" not in ctx:
            raise Exception("The script did not assign a value to 'final_answer'.")
        return ctx["final_answer"]
