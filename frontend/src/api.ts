// Small typed client for the FastAPI backend (/api/*).
import { useEffect, useState } from "react";

export type Run = {
  tag: string; dataset: string; method: string; model: string; model_short: string; qa_impl: string;
  label: string; is_main: number; judge: string; n: number;
  textual: number | null; symbolic: number | null; selection: number | null; oracle: number | null; direct: number | null;
  conflicts: number | null; selector_acc: number | null; tree_modes: Record<string, number>;
  coverage_avg: number | null; structure_avg: number | null;
};

export type QuestionRow = {
  uid: string; dataset: string; question: string; gold: string; query_type: string; qt_family: string; language: string;
  textual_ok?: number; symbolic_ok?: number; final_ok?: number; final_answer?: string; strategy?: string; conflict?: number; qa_s?: number;
};

export type Prediction = {
  run: string; uid: string; textual_answer: string | null; symbolic_answer: string | null; final_answer: string | null;
  final_mode: string; conflict: number; selector_choice: string | null; selector_fallback: number;
  textual_ok: number | null; symbolic_ok: number | null; final_ok: number | null; oracle_ok: number | null;
  strategy: string | null; nav: any; tree_key: string | null; symbolic_code: string | null; symbolic_error: string | null;
  textual_raw: string | null; direct_answer: string | null; direct_raw: string | null; direct_ok: number | null;
  fatal_error: string | null; textual_s: number | null; symbolic_s: number | null; qa_s: number | null;
};

export type Detail = {
  question: QuestionRow & { table_key: string };
  run: Run | null;
  prediction: Prediction | null;
  table: { table_key: string; n_rows: number; n_cols: number; approx_tokens: number; truncated: number; grid: string[][] } | null;
  tree: { info: any; tree: any; n_nodes: number } | null;
  all_runs: Array<{ run: string; label: string; method: string; model_short: string; qa_impl: string; final_answer: string | null;
    final_ok: number | null; textual_answer: string | null; symbolic_answer: string | null; textual_ok: number | null;
    symbolic_ok: number | null; direct_answer: string | null; direct_ok: number | null }>;
};

export async function api<T>(path: string): Promise<T> {
  const r = await fetch(path);
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { msg = (await r.json()).detail || msg; } catch { /* not json */ }
    throw new Error(msg);
  }
  return r.json();
}

export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!path) return;
    let alive = true;
    setLoading(true); setError(null);
    api<T>(path).then((d) => alive && setData(d)).catch((e) => alive && setError(String(e.message || e)))
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [path]);
  return { data, error, loading };
}

export const qs = (o: Record<string, any>) =>
  Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== "" && v !== false)
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`).join("&");

export const DATASET_NAMES: Record<string, string> = {
  aitqa: "AIT-QA", hitab: "HiTab", sstqa: "SSTQA", realhitbench: "RealHiTBench", mmqa: "MMQA",
};
export const PAPER: Record<string, [number, number, number, number, number]> = {
  // textual, symbolic, selection, oracle, direct (paper, DeepSeek-V3)
  aitqa: [86.1, 87.3, 91.6, 93.5, 78.5],
  sstqa: [79.8, 75.3, 81.9, 86.1, 63.2],
  hitab: [82.2, 89.3, 90.1, 94.1, 82.0],
};
