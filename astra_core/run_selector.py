"""
Final Answer Selection (ASTRA Section 3.4 / Appendix A.2): when the textual and symbolic answers differ,
a lightweight LLM (paper: Qwen3-8B, greedy, reasoning mode off) chooses the answer consistent with the table.

Step 1 (this PC):      python run_selector.py --tag hitab_astra --prepare
        -> results/hitab_astra/selector_input.jsonl   (only the conflicting questions, table included)
Step 2 (any machine):  run the selector on that file
        a) LM Studio on this PC (OpenAI-compatible server):
           python run_selector.py --input results/hitab_astra/selector_input.jsonl --backend openai \
                  --base-url http://localhost:1234/v1 --model qwen3-8b
        b) Hugging Face transformers (Kaggle / a 24GB+ GPU), full precision:
           python run_selector.py --input selector_input.jsonl --backend hf --model Qwen/Qwen3-8B
        -> selector_output.jsonl next to the input file (copy it back into results/<tag>/)
Shortcut doing both steps with LM Studio:  python run_selector.py --tag hitab_astra
"""

import argparse
import json
import os
import re
import sys
import time

SELECTOR_PROMPT = """You are a rigorous data verification assistant specializing in complex JSON tree-structured table data.
Your task is to determine which candidate answer is correct based on the provided table facts.

## Table:
{table}
## Question:
{question}
## Candidate Answers:
Answer A: {answerA}
Answer B: {answerB}

Analysis Steps:
1. Locate relevant data within the table.
2. Compare the consistency of both answers against the table data.

Output Requirements:
Do not output any explanations, punctuation, or analysis processes.
Strictly output ONLY a single character: "A" or "B".
The Correct Answer:"""


def normalize(ans) -> str:
    s = str(ans or "").strip().lower()
    s = re.sub(r"[\s,]+", " ", s)
    s = re.sub(r"[^\w\s.\-%]", "", s)
    return s.strip()


def to_float(s):
    t = str(s).strip().replace(",", "").replace("$", "").replace("%", "")
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    try:
        v = float(t)
        return -v if neg else v
    except ValueError:
        return None


def same_answer(a, b) -> bool:
    if normalize(a) == normalize(b):
        return True
    fa, fb = to_float(a), to_float(b)
    return fa is not None and fb is not None and abs(fa - fb) <= 1e-6 * max(1.0, abs(fa), abs(fb))


_CJK = re.compile(r"[\u3000-\u9fff\uac00-\ud7af\uff00-\uffef]")


def approx_tokens(text: str) -> int:
    """~1 token per CJK character, ~4 characters per token otherwise."""
    cjk = len(_CJK.findall(text))
    return cjk + (len(text) - cjk) // 4


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    if approx_tokens(text) <= max_tokens:
        return text
    lo, hi = 0, len(text)
    while lo < hi:  # longest prefix within the budget
        mid = (lo + hi + 1) // 2
        if approx_tokens(text[:mid]) <= max_tokens:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + " ...[table truncated]"


def is_empty(ans) -> bool:
    return normalize(ans) in ("", "none", "null", "nan")


# ----------------------------------------------------------------------------- step 1: prepare

def prepare(tag: str, max_table_tokens: int) -> str:
    from astra_config import get_project_root
    from datasets_astra import load_dataset
    d = os.path.join(str(get_project_root()), "results", tag)
    pred_path = os.path.join(d, "predictions.jsonl")
    if not os.path.exists(pred_path):
        sys.exit(f"❌ {pred_path} not found. Run run_astra.py first.")
    preds = [json.loads(l) for l in open(pred_path, encoding="utf-8") if l.strip()]
    preds = {p["uid"]: p for p in preds if "fatal_error" not in p}  # last record per uid wins
    datasets = {p["dataset"] for p in preds.values()}
    tables = {}
    for ds in datasets:
        for s in load_dataset(ds):
            tables[s["uid"]] = s["table"]
    out_path = os.path.join(d, "selector_input.jsonl")
    n_conf = n_auto = 0
    with open(out_path, "w", encoding="utf-8") as f:
        for uid, p in preds.items():
            a, b = p.get("symbolic_answer", ""), p.get("textual_answer", "")
            if same_answer(a, b) or is_empty(a) or is_empty(b):
                n_auto += 1
                continue
            table_txt = truncate_to_tokens(json.dumps(tables.get(uid, []), ensure_ascii=False, default=str),
                                           max_table_tokens)
            f.write(json.dumps({"uid": uid, "question": p["question"], "answerA": a, "answerB": b,
                                "table": table_txt}, ensure_ascii=False) + "\n")
            n_conf += 1
    print(f"✅ {n_conf} conflicting questions need the selector; {n_auto} are decided automatically "
          f"(answers agree or one side is empty) -> {out_path}")
    return out_path


# ----------------------------------------------------------------------------- step 2: run

class OpenAIBackend:
    def __init__(self, base_url, model, api_key):
        from openai import OpenAI
        self.client = OpenAI(base_url=base_url, api_key=api_key or "lm-studio")
        self.model = model

    def choose(self, prompt: str) -> str:
        r = self.client.chat.completions.create(
            model=self.model, temperature=0, max_tokens=64,
            messages=[{"role": "user", "content": prompt + " /no_think"}])  # Qwen3: disable reasoning mode
        return r.choices[0].message.content or ""


class HFBackend:
    def __init__(self, model, dtype):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.torch = torch
        self.tok = AutoTokenizer.from_pretrained(model)
        torch_dtype = {"bf16": torch.bfloat16, "fp16": torch.float16, "auto": "auto"}[dtype]
        self.model = AutoModelForCausalLM.from_pretrained(model, torch_dtype=torch_dtype, device_map="auto")
        self.model.eval()

    def choose(self, prompt: str) -> str:
        msgs = [{"role": "user", "content": prompt}]
        try:
            text = self.tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True,
                                                enable_thinking=False)
        except TypeError:
            text = self.tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
        ids = self.tok(text, return_tensors="pt").to(self.model.device)
        with self.torch.no_grad():
            out = self.model.generate(**ids, max_new_tokens=8, do_sample=False)
        return self.tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True)


def parse_choice(text: str) -> str:
    if "</think>" in text:
        text = text.split("</think>", 1)[1]
    m = re.search(r"\b([AB])\b", text.strip().upper()) or re.search(r"[AB]", text.strip().upper())
    return m.group(1) if m else "A"


def run(input_path: str, backend) -> str:
    out_path = os.path.join(os.path.dirname(os.path.abspath(input_path)), "selector_output.jsonl")
    done = set()
    if os.path.exists(out_path):
        done = {json.loads(l)["uid"] for l in open(out_path, encoding="utf-8") if l.strip()}
    items = [json.loads(l) for l in open(input_path, encoding="utf-8") if l.strip()]
    todo = [x for x in items if x["uid"] not in done]
    print(f"🔎 selector: {len(items)} conflicting questions, {len(todo)} to run -> {out_path}")
    t0 = time.time()
    with open(out_path, "a", encoding="utf-8") as f:
        for i, x in enumerate(todo, 1):
            table, raw, choice, fallback = x["table"], "", None, False
            for _ in range(3):  # context too long -> retry with half the table
                prompt = SELECTOR_PROMPT.format(table=table, question=x["question"],
                                                answerA=x["answerA"], answerB=x["answerB"])
                try:
                    raw = backend.choose(prompt)
                    choice = parse_choice(raw)
                    break
                except Exception as e:  # e.g. HTTP 400 context length exceeded
                    raw = f"error: {str(e)[:150]}"
                    table = table[: len(table) // 2] + " ...[table truncated]"
            if choice is None:
                choice, fallback = "B", True  # keep the textual answer, like the no-selector default
            f.write(json.dumps({"uid": x["uid"], "choice": choice, "fallback": fallback,
                                "selected_answer": x["answerA"] if choice == "A" else x["answerB"],
                                "raw": raw[-200:]}, ensure_ascii=False) + "\n")
            f.flush()
            el = time.time() - t0
            print(f"  [{i}/{len(todo)}] {x['uid']} -> {choice}   ({el / i:.1f}s each, "
                  f"~{el / i * (len(todo) - i) / 60:.0f} min left)")
    print("✅ selector done")
    return out_path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tag", help="results/<tag> folder produced by run_astra.py")
    ap.add_argument("--prepare", action="store_true", help="only write selector_input.jsonl")
    ap.add_argument("--input", help="selector_input.jsonl to run on (for running on another machine)")
    ap.add_argument("--backend", default="openai", choices=["openai", "hf"])
    ap.add_argument("--base-url", default=os.environ.get("SELECTOR_BASE_URL", "http://localhost:1234/v1"))
    ap.add_argument("--model", default=os.environ.get("SELECTOR_MODEL", "qwen3-8b"),
                    help="LM Studio model id, or HF id such as Qwen/Qwen3-8B for --backend hf")
    ap.add_argument("--api-key", default="")
    ap.add_argument("--dtype", default="bf16", choices=["bf16", "fp16", "auto"],
                    help="hf backend; use fp16 on T4 GPUs (Kaggle/Colab)")
    ap.add_argument("--max-table-tokens", type=int, default=12000,
                    help="table budget in the selector prompt (keep below the LM Studio context length)")
    args = ap.parse_args()

    if args.input:
        input_path = args.input
    elif args.tag:
        input_path = prepare(args.tag, args.max_table_tokens)
        if args.prepare:
            return
    else:
        sys.exit("give --tag or --input")
    backend = HFBackend(args.model, args.dtype) if args.backend == "hf" else \
        OpenAIBackend(args.base_url, args.model, args.api_key)
    run(input_path, backend)


if __name__ == "__main__":
    main()
