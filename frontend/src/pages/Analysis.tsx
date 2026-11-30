import { useState } from "react";
import { DATASET_NAMES, qs, Run, useApi } from "../api";
import { go } from "../router";
import { ErrorBox, Loading } from "../components/Widgets";

/** Parse the markdown tables of one "## n. Title" section of stats_report.md. */
function mdSection(md: string | null, startsWith: string): string[][] {
  if (!md) return [];
  const lines = md.split("\n");
  const i = lines.findIndex((l) => l.startsWith("## ") && l.slice(3).startsWith(startsWith));
  if (i < 0) return [];
  const out: string[][] = [];
  for (const l of lines.slice(i + 1)) {
    if (l.startsWith("## ")) break;
    if (l.startsWith("|") && !/^\|[-\s|]+\|$/.test(l)) out.push(l.split("|").slice(1, -1).map((c) => c.trim()));
  }
  return out;
}

const MAIN_PAIRS = [
  ["aitqa_astra_dsv3_origqa", "aitqa_direct_dsv3"], ["sstqa_astra_dsv3_origqa", "sstqa_direct_dsv3"], ["hitab_astra_dsv3_origqa", "hitab_direct_dsv3"],
  ["aitqa_astra", "aitqa_direct"], ["sstqa_astra", "sstqa_direct"], ["hitab_astra", "hitab_direct"],
  ["realhitbench_astra_fix", "realhitbench_direct_s1000"], ["mmqa_astra_fix", "mmqa_direct_s1000"],
];

export function Analysis() {
  const { data, error } = useApi<any>("/api/analysis");
  const [metric, setMetric] = useState<"coverage" | "structure">("coverage");
  if (error) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <Loading />;
  const base = data.ablations.find((a: any) => a.tag === "sstqa_astra_v2");
  const paired = mdSection(data.stats_report, "2.").filter((r) => MAIN_PAIRS.some(([a, d]) => r[0] === a && r[1] === d));
  const judge = mdSection(data.stats_report, "3.").slice(1);
  const size = (data.size_analysis || "").split("\n").filter((l: string) => l.startsWith("| ") && !l.startsWith("| ASTRA run"))
    .map((l: string) => l.split("|").slice(1, -1).map((c) => c.trim())).filter((r: string[]) => !r[0].includes("_v2"));
  const sizeCols = ["small (<1k tok)", "medium (1k-4k)", "large (4k-16k)", "very large (16k-1M)", "huge (>1M, exceeds LLM context)"];
  const sizeData: Record<string, Record<string, string>> = {};
  size.forEach((r: string[]) => { (sizeData[r[1]] ||= {})[r[2]] = r[10]; });
  const colors = ["#14b8a6", "#3b9bff", "#f59e0b", "#a78bfa", "#f87171"];

  return (
    <div className="m-stack page" style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0,1fr))", gap: 16 }}>
      <section className="panel">
        <b>Ablations · what each part adds</b>
        <div className="muted" style={{ fontSize: 12, margin: "4px 0 12px" }}>SSTQA · DeepSeek V4.1 · change in adaptive selection vs the full system ({base?.selection}%). 95% CI ≈ ±3 points.</div>
        {data.ablations.filter((a: any) => a.tag !== "sstqa_astra_v2").map((a: any) => {
          const d = +(a.selection - base.selection).toFixed(1), w = Math.min(48, Math.abs(d) * 12);
          return (
            <div key={a.tag} style={{ display: "grid", gridTemplateColumns: "190px minmax(0,1fr) 54px", gap: 10, alignItems: "center", marginBottom: 9, fontSize: 13 }}>
              <span>{a.label}</span>
              <div className="bar" style={{ height: 12 }}>
                <div style={{ position: "absolute", left: "50%", top: 0, bottom: 0, width: 1, background: "#3b4560" }} />
                <div style={{ position: "absolute", height: 12, borderRadius: 6, width: Math.max(1, w) + "%", left: d >= 0 ? "50%" : `${50 - w}%`, background: Math.abs(d) < 1 ? "#6b7590" : d < 0 ? "var(--red)" : "var(--teal)" }} />
              </div>
              <b className={d < -1 ? "bad" : d > 1 ? "ok" : "muted"}>{d > 0 ? "+" : ""}{d}</b>
            </div>
          );
        })}
        <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>Textual accuracy alone: root → leaf only drops to {data.ablations.find((a: any) => a.tag === "sstqa_astra_root2leaf")?.textual}% (full: {base?.textual}%).</div>
      </section>

      <section className="panel">
        <b>Where does ASTRA help? By table size</b>
        <div className="muted" style={{ fontSize: 12, margin: "4px 0 12px" }}>DeepSeek V4.1 · best ASTRA mode minus direct prompting. Teal = ASTRA better.</div>
        <table className="dtable" style={{ fontSize: 12 }}>
          <thead><tr><th>Dataset</th>{sizeCols.map((c) => <th key={c}>{c.split(" (")[0]}</th>)}</tr></thead>
          <tbody>
            {Object.entries(sizeData).map(([ds, cells]) => (
              <tr key={ds}><td>{DATASET_NAMES[ds] || ds}</td>
                {sizeCols.map((c) => {
                  const v = cells[c]; const n = v ? parseFloat(v) : NaN;
                  return <td key={c} style={{ textAlign: "center", background: isNaN(n) ? "transparent" : n > 0 ? "var(--teal-bg)" : n < -10 ? "#5a2229" : n < 0 ? "#3a1f24" : "var(--raise)" }}>{v ?? "–"}</td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <div className="row" style={{ justifyContent: "space-between" }}><b>Tree quality vs accuracy (paper Figure 7)</b>
          <div className="seg">{(["coverage", "structure"] as const).map((m) => <button key={m} className={metric === m ? "on" : ""} onClick={() => setMetric(m)}>{m}</button>)}</div></div>
        <svg viewBox="0 0 600 240" width="100%" role="img" aria-label="Accuracy by tree quality bin" style={{ marginTop: 10 }}>
          {[0, 25, 50, 75, 100].map((v) => <g key={v}><line x1={50} x2={580} y1={200 - v * 1.8} y2={200 - v * 1.8} stroke="#1c2433" /><text x={42} y={204 - v * 1.8} fontSize={11} fill="#6b7590" textAnchor="end">{v}</text></g>)}
          {["<0.6", "0.6–0.8", "0.8–0.9", "≥0.9"].map((b, i) => <text key={b} x={110 + i * 140} y={224} fontSize={11} fill="#6b7590" textAnchor="middle">{b}</text>)}
          {data.fig7.map((s: any, k: number) => {
            const pts = s[metric].map((p: any, i: number) => p.acc != null && p.n >= 10 ? [110 + i * 140, 200 - p.acc * 1.8] : null).filter(Boolean);
            return <g key={s.tag}>
              <polyline points={pts.map((p: number[]) => p.join(",")).join(" ")} fill="none" stroke={colors[k]} strokeWidth={3} />
              {pts.map((p: number[], i: number) => <circle key={i} cx={p[0]} cy={p[1]} r={4} fill={colors[k]} />)}
            </g>;
          })}
        </svg>
        <div className="row" style={{ flexWrap: "wrap", gap: 12, fontSize: 12 }}>
          {data.fig7.map((s: any, k: number) => <span key={s.tag}><span style={{ color: colors[k] }}>━</span> {DATASET_NAMES[s.dataset]}</span>)}
          <span className="faint">bins with ≥10 questions</span>
        </div>
      </section>

      <section className="panel">
        <b>Is the difference real? Paired bootstrap, ASTRA vs direct</b>
        <div className="muted" style={{ fontSize: 12, margin: "4px 0 12px" }}>Same questions, same model. Significant when the 95% CI excludes 0.</div>
        <table className="dtable" style={{ fontSize: 12 }}>
          <thead><tr><th>ASTRA run</th><th>ASTRA</th><th>Direct</th><th>Diff [95% CI]</th><th>p</th></tr></thead>
          <tbody>{paired.map((r) => <tr key={r[0]}><td className="mono" style={{ fontSize: 11 }}>{r[0]}</td><td>{r[3]}</td><td>{r[4]}</td>
            <td className={r[5].startsWith("-") ? "bad" : "ok"}>{r[5]}</td><td>{r[6]}</td></tr>)}</tbody>
        </table>
        <b style={{ display: "block", marginTop: 16 }}>Judge agreement (DeepSeek vs GPT-5)</b>
        <table className="dtable" style={{ fontSize: 12 }}>
          <thead><tr><th>Run</th><th>Answers</th><th>Agreement %</th><th>Cohen’s κ</th></tr></thead>
          <tbody>{judge.map((r) => <tr key={r[0]}>{r.map((c, i) => <td key={i} className={i === 0 ? "mono" : ""} style={i === 0 ? { fontSize: 11 } : {}}>{c}</td>)}</tr>)}</tbody>
        </table>
      </section>
    </div>
  );
}

export function Errors() {
  const runs = useApi<Run[]>("/api/runs?main_only=true");
  const [run, setRun] = useState("sstqa_astra_dsv3_origqa");
  const [cat, setCat] = useState("");
  const [page, setPage] = useState(1);
  const { data, error } = useApi<any>("/api/errors?" + qs({ run, category: cat, page }));
  const astraRuns = (runs.data || []).filter((r) => r.method === "astra");
  return (
    <div className="m-stack" style={{ display: "grid", gridTemplateColumns: "330px minmax(0,1fr)", minHeight: "calc(100vh - 56px)" }}>
      <aside style={{ borderRight: "1px solid var(--line)", padding: 18, display: "flex", flexDirection: "column", gap: 10 }}>
        <h2 style={{ fontSize: 22 }}>Why answers go wrong</h2>
        <div className="muted" style={{ fontSize: 12 }}>Every wrong final answer, grouped by an automatic, rule-based cause.</div>
        <select className="input" value={run} onChange={(e) => { setRun(e.target.value); setCat(""); setPage(1); }}>
          {astraRuns.map((r) => <option key={r.tag} value={r.tag}>{DATASET_NAMES[r.dataset]} · {r.label}</option>)}
        </select>
        {data && <div className="muted" style={{ fontSize: 12 }}>{data.total_wrong} wrong of {data.total} ({((100 * data.total_wrong) / data.total).toFixed(1)}%)</div>}
        <div onClick={() => { setCat(""); setPage(1); }} className="card" style={{ cursor: "pointer", borderColor: cat === "" ? "var(--teal)" : "var(--line)" }}>All categories</div>
        {data?.counts.map(([c, n]: [string, number]) => (
          <div key={c} onClick={() => { setCat(c); setPage(1); }} className="card" style={{ cursor: "pointer", display: "flex", justifyContent: "space-between", borderColor: cat === c ? "var(--teal)" : "var(--line)", background: cat === c ? "var(--teal-bg)" : "var(--card)" }}>
            <span>{c}</span><b className={cat === c ? "ok" : "muted"}>{n}</b>
          </div>
        ))}
      </aside>
      <main className="page" style={{ width: "100%", margin: 0, maxWidth: "none" }}>
        {error ? <ErrorBox error={error} /> : !data ? <Loading /> : (
          <>
            <h2 style={{ fontSize: 22, marginBottom: 14 }}>{cat || "All wrong answers"} <span className="muted" style={{ fontSize: 14 }}>· {data.matching}</span></h2>
            <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(380px, 100%), 1fr))" }}>
              {data.items.map((it: any) => (
                <article key={it.uid} className="panel" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                  <div className="row" style={{ justifyContent: "space-between", fontSize: 12 }}><span className="faint">{it.uid} · {it.query_type}</span><a href={`#/ask/${it.uid}?run=${run}`}>Replay ↗</a></div>
                  <div style={{ fontSize: 15 }}>{it.question}</div>
                  <div className="grid" style={{ gridTemplateColumns: "repeat(3, minmax(0,1fr))", gap: 8, fontSize: 12 }}>
                    <div className="card"><div className="muted">Gold</div><b style={{ wordBreak: "break-word" }}>{it.gold}</b></div>
                    <div className="card" style={{ background: it.textual_ok ? "var(--teal-bg)" : "var(--red-bg)" }}><div className="muted">Textual</div><b style={{ wordBreak: "break-word" }}>{it.textual_answer || "—"}</b></div>
                    <div className="card" style={{ background: it.symbolic_ok ? "var(--teal-bg)" : "var(--red-bg)" }}><div className="muted">Symbolic</div><b style={{ wordBreak: "break-word" }}>{it.symbolic_answer || "—"}</b></div>
                  </div>
                  <div className="row" style={{ gap: 8, fontSize: 12 }}><span className="chip red">{it.category}</span>{it.conflict ? <span className="chip">modes disagreed · chose {it.final_mode}</span> : null}</div>
                </article>
              ))}
            </div>
            <div className="row" style={{ marginTop: 14, gap: 8 }}>
              <button className="btn small" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹ Prev</button>
              <span className="muted" style={{ fontSize: 12 }}>Page {page} of {Math.max(1, Math.ceil(data.matching / 12))}</span>
              <button className="btn small" disabled={page * 12 >= data.matching} onClick={() => setPage(page + 1)}>Next ›</button>
            </div>
          </>
        )}
      </main>
    </div>
  );
}

export function Compare() {
  const [ds, setDs] = useState("hitab");
  const [uid, setUid] = useState<string | null>(null);
  const pick = useApi<{ uid: string }>(uid ? null : "/api/compare/pick?" + qs({ dataset: ds }));
  const id = uid || pick.data?.uid || null;
  const d = useApi<any>(id ? `/api/questions/${encodeURIComponent(id)}` : null);
  const next = async () => { const r = await fetch("/api/compare/pick?" + qs({ dataset: ds })); if (r.ok) setUid((await r.json()).uid); };
  const runs = (d.data?.all_runs || []).filter((r: any) => /dsv3_origqa|dsv3$|dsv3_fix|direct_dsv3|^(aitqa|sstqa|hitab)_(astra|direct)$|_fix$|direct_s1000/.test(r.run));
  return (
    <div className="page" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="row" style={{ flexWrap: "wrap" }}>
        <h1 style={{ fontSize: 26, marginRight: "auto" }}>Compare methods on one question</h1>
        <select className="input" value={ds} onChange={(e) => { setDs(e.target.value); setUid(null); }}>
          {Object.entries(DATASET_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <button className="btn primary" onClick={next}>Another disagreement ↻</button>
      </div>
      <div className="muted" style={{ fontSize: 13 }}>Questions picked here are ones where ASTRA and direct prompting disagree on correctness.</div>
      {d.error ? <ErrorBox error={d.error} /> : !d.data ? <Loading /> : (
        <>
          <div className="panel"><div className="faint" style={{ fontSize: 12 }}>{d.data.question.uid} · {d.data.question.query_type}</div>
            <h2 style={{ fontSize: 20, marginTop: 4 }}>{d.data.question.question}</h2>
            <div style={{ marginTop: 8 }}><span className="chip">Gold · {d.data.question.gold}</span></div></div>
          <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(260px, 100%), 1fr))" }}>
            {runs.map((r: any) => {
              const ans = r.method === "direct" ? r.direct_answer : r.final_answer, ok = r.method === "direct" ? r.direct_ok : r.final_ok;
              return (
                <div key={r.run} className="panel" style={{ borderColor: ok ? "var(--teal)" : "var(--red)", display: "flex", flexDirection: "column", gap: 8 }}>
                  <div className="label" style={{ color: r.method === "direct" ? "var(--blue-l)" : "var(--teal-l)" }}>{r.method === "direct" ? "Direct prompting" : "ASTRA"} · {r.model_short}{r.qa_impl === "original" ? " · authors’ code" : ""}</div>
                  <div style={{ fontFamily: "var(--display)", fontSize: 22, wordBreak: "break-word" }}>{ans || "—"}</div>
                  <span className={"chip " + (ok ? "teal" : "red")} style={{ alignSelf: "flex-start" }}>{ok ? "✓ correct" : "✗ wrong"}</span>
                  {r.method !== "direct" && <div className="muted" style={{ fontSize: 12 }}>textual {r.textual_answer ?? "—"} · symbolic {r.symbolic_answer ?? "—"}</div>}
                  {r.method !== "direct" && <a href={`#/ask/${d.data.question.uid}?run=${r.run}`} style={{ fontSize: 12 }} onClick={(e) => { e.preventDefault(); go(`/ask/${d.data.question.uid}?run=${r.run}`); }}>Replay this run ↗</a>}
                </div>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
