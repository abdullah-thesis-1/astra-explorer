import { useMemo, useState } from "react";
import { DATASET_NAMES, qs, QuestionRow, Run, useApi } from "../api";
import { go } from "../router";
import { ErrorBox, Loading } from "../components/Widgets";

export default function Explorer() {
  const runs = useApi<Run[]>("/api/runs?main_only=true");
  const types = useApi<any>("/api/query-types");
  const [dataset, setDataset] = useState("hitab");
  const [run, setRun] = useState("");
  const [qtype, setQtype] = useState("");
  const [outcome, setOutcome] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);

  const dsRuns = (runs.data || []).filter((r) => r.dataset === dataset && r.method !== "direct");
  const activeRun = run || dsRuns.find((r) => r.qa_impl === "original")?.tag || dsRuns[0]?.tag || "";
  const path = activeRun ? "/api/questions?" + qs({ dataset, run: activeRun, query_type: qtype, outcome, q, page, size: 25 }) : null;
  const list = useApi<{ total: number; items: QuestionRow[] }>(path);
  const stats = useApi<any>(activeRun ? "/api/query-types?" + qs({ run: activeRun }) : null);
  const runInfo = dsRuns.find((r) => r.tag === activeRun);
  const pages = list.data ? Math.max(1, Math.ceil(list.data.total / 25)) : 1;
  const reset = (f: () => void) => { f(); setPage(1); };
  const topTypes = useMemo(() => (stats.data?.stats || []).slice(0, 10), [stats.data]);

  return (
    <div className="m-stack" style={{ display: "grid", gridTemplateColumns: "260px minmax(0,1fr)", minHeight: "calc(100vh - 56px)" }}>
      <aside style={{ borderRight: "1px solid var(--line)", padding: 18, display: "flex", flexDirection: "column", gap: 16 }}>
        <input className="input" placeholder="Search questions…" value={q} onChange={(e) => reset(() => setQ(e.target.value))} />
        <div>
          <div className="label" style={{ marginBottom: 8 }}>Dataset</div>
          {Object.entries(DATASET_NAMES).map(([k, v]) => (
            <label key={k} style={{ display: "flex", gap: 8, padding: "4px 0", cursor: "pointer" }}>
              <input type="radio" checked={dataset === k} onChange={() => reset(() => { setDataset(k); setRun(""); setQtype(""); })} /> {v}
            </label>
          ))}
        </div>
        <div>
          <div className="label" style={{ marginBottom: 8 }}>Run</div>
          <select className="input" style={{ width: "100%" }} value={activeRun} onChange={(e) => reset(() => setRun(e.target.value))}>
            {dsRuns.map((r) => <option key={r.tag} value={r.tag}>{r.label}</option>)}
          </select>
        </div>
        <div>
          <div className="label" style={{ marginBottom: 8 }}>Query type</div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            <span className={"chip click " + (qtype === "" ? "on" : "")} onClick={() => reset(() => setQtype(""))}>All</span>
            {(types.data?.types || []).map((t: any) => (
              <span key={t.type} className={"chip click " + (qtype === t.type ? "on" : "")} onClick={() => reset(() => setQtype(t.type))}>{t.type}</span>
            ))}
          </div>
        </div>
        <div>
          <div className="label" style={{ marginBottom: 8 }}>Outcome</div>
          <div className="seg" style={{ width: "100%" }}>
            {[["", "All"], ["correct", "Correct"], ["wrong", "Wrong"]].map(([v, l]) => <button key={v} style={{ flex: 1 }} className={outcome === v ? "on" : ""} onClick={() => reset(() => setOutcome(v))}>{l}</button>)}
          </div>
        </div>
      </aside>
      <main style={{ padding: "18px 24px", display: "flex", flexDirection: "column", gap: 14, minWidth: 0 }}>
        <div className="m-2 grid" style={{ gridTemplateColumns: "repeat(4, minmax(0,1fr)) minmax(0,2fr)" }}>
          <div className="card"><div className="faint" style={{ fontSize: 11 }}>Showing</div><div className="kpi">{list.data?.total?.toLocaleString() ?? "…"}</div></div>
          <div className="card"><div className="faint" style={{ fontSize: 11 }}>Run accuracy (adaptive sel.)</div><div className="kpi ok">{runInfo?.selection?.toFixed(1) ?? "–"}%</div></div>
          <div className="card"><div className="faint" style={{ fontSize: 11 }}>Modes disagree</div><div className="kpi">{runInfo?.conflicts != null && runInfo.n ? ((100 * runInfo.conflicts) / runInfo.n).toFixed(0) + "%" : "–"}</div></div>
          <div className="card"><div className="faint" style={{ fontSize: 11 }}>Selector right (when one mode is)</div><div className="kpi">{runInfo?.selector_acc?.toFixed(0) ?? "–"}%</div></div>
          <div className="card">
            <div className="faint" style={{ fontSize: 11, marginBottom: 6 }}>Accuracy by query type (top 10 by count)</div>
            <div style={{ display: "flex", alignItems: "flex-end", gap: 6, height: 52 }}>
              {topTypes.map((t: any) => (
                <div key={t.query_type} title={`${t.query_type}: ${t.acc}% (n=${t.n})`} style={{ flex: 1, height: Math.max(4, t.acc) + "%", borderRadius: 3, background: t.acc >= 80 ? "var(--teal)" : t.acc >= 60 ? "var(--blue)" : t.acc >= 40 ? "var(--amber)" : "var(--red)" }} />
              ))}
            </div>
          </div>
        </div>
        {list.error ? <ErrorBox error={list.error} /> : !list.data ? <Loading /> : (
          <div className="panel" style={{ padding: 0, overflow: "hidden" }}>
            <table className="dtable">
              <thead><tr><th style={{ width: 120 }}>ID</th><th>QUESTION</th><th style={{ width: 170 }}>QUERY TYPE</th><th style={{ width: 160 }}>GOLD</th><th style={{ width: 60 }}>TEXT</th><th style={{ width: 60 }}>CODE</th><th style={{ width: 60 }}>FINAL</th><th style={{ width: 90 }}>ROUTE</th></tr></thead>
              <tbody>
                {list.data.items.map((it) => (
                  <tr key={it.uid} className="clickable" onClick={() => go(`/ask/${it.uid}?run=${activeRun}`)}>
                    <td className="mono faint" style={{ fontSize: 12 }}>{it.uid}</td>
                    <td>{it.question}</td>
                    <td><span className="chip">{it.query_type}</span></td>
                    <td className="muted" style={{ fontSize: 12 }}>{String(it.gold).slice(0, 60)}</td>
                    <td className={it.textual_ok ? "ok" : "bad"}>{it.textual_ok ? "✓" : "✗"}</td>
                    <td className={it.symbolic_ok ? "ok" : "bad"}>{it.symbolic_ok ? "✓" : "✗"}</td>
                    <td className={it.final_ok ? "ok" : "bad"}>{it.final_ok ? "✓" : "✗"}</td>
                    <td style={{ fontSize: 12, color: "var(--blue-l)" }}>{it.strategy || "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="row" style={{ justifyContent: "space-between", padding: "10px 14px", borderTop: "1px solid var(--line)", fontSize: 12 }}>
              <span className="muted">Page {page} of {pages} · click a row to replay it</span>
              <span className="row" style={{ gap: 6 }}>
                <button className="btn small" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹ Prev</button>
                <button className="btn small" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next ›</button>
              </span>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
