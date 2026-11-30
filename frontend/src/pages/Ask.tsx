// Ask / replay page: one question, the 8 pipeline steps animated, table ↔ tree with the evidence path.
import { useEffect, useMemo, useState } from "react";
import { api, DATASET_NAMES, Detail, qs, Run, useApi } from "../api";
import { markEvidence, normNum, toTree } from "../evidence";
import { go } from "../router";
import TreeView from "../components/TreeView";
import { BarChart, ErrorBox, Loading, Stepper, TableGrid } from "../components/Widgets";

const STEP_MS = 900;

export default function Ask({ uid, run }: { uid?: string; run?: string }) {
  if (!uid) return <Picker />;
  return <Replay key={uid + (run || "")} uid={uid} run={run} />;
}

function Picker() {
  const [q, setQ] = useState("");
  const [ds, setDs] = useState("");
  const { data } = useApi<any>(q.length >= 2 ? "/api/questions?" + qs({ q, dataset: ds, size: 12 }) : null);
  const random = async () => { const r = await api<{ uid: string }>("/api/questions/random?" + qs({ dataset: ds })); go("/ask/" + r.uid); };
  return (
    <div className="page" style={{ maxWidth: 900 }}>
      <h1 style={{ fontSize: 30, marginTop: 30 }}>Pick a question to replay</h1>
      <p className="muted">Search any of the 4,582 answered questions, or jump to a random one. To ask your own question, use Ask live.</p>
      <div className="row" style={{ marginTop: 16 }}>
        <select className="input" value={ds} onChange={(e) => setDs(e.target.value)}>
          <option value="">All datasets</option>
          {Object.entries(DATASET_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <input className="input" style={{ flex: 1 }} placeholder="Search questions, e.g. touchdowns or 合同" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn primary" onClick={random}>Random question ↻</button>
      </div>
      <div style={{ marginTop: 16, display: "flex", flexDirection: "column", gap: 8 }}>
        {data?.items?.map((it: any) => (
          <a key={it.uid} href={"#/ask/" + it.uid} className="card" style={{ color: "var(--text)", display: "flex", justifyContent: "space-between", gap: 12 }}>
            <span>{it.question}</span><span className="chip">{it.query_type}</span>
          </a>
        ))}
      </div>
    </div>
  );
}

function Replay({ uid, run }: { uid: string; run?: string }) {
  const { data, error, loading } = useApi<Detail>(`/api/questions/${encodeURIComponent(uid)}?` + qs({ run }));
  const runs = useApi<Run[]>("/api/runs");
  const [step, setStep] = useState(0);
  const [view, setView] = useState<"hierarchy" | "radial" | "chart">("hierarchy");
  const [playing, setPlaying] = useState(true);

  useEffect(() => {
    if (!data || !playing) return;
    if (step >= 8) { setPlaying(false); return; }
    const t = setTimeout(() => setStep((s) => s + 1), step === 0 ? 600 : STEP_MS);
    return () => clearTimeout(t);
  }, [data, step, playing]);

  const p = data?.prediction;
  const isDirect = data?.run?.method === "direct";
  const tree = useMemo(() => (data?.tree ? toTree(data.tree.tree) : null), [data]);
  const hits = useMemo(() => (tree && p ? markEvidence(tree, p.symbolic_code, [p.final_answer, p.textual_answer, p.symbolic_answer]) : []), [tree, p]);

  if (loading || !data) return error ? <div className="page"><ErrorBox error={error} /></div> : <Loading what="Loading question" />;
  const q = data.question, info = data.tree?.info || {};
  const dsRuns = (runs.data || []).filter((r) => r.dataset === q.dataset);
  const directRun = data.all_runs.find((r) => r.method === "direct" && r.model_short === data.run?.model_short);
  const reveal = step >= 5;
  const strategy = p?.strategy || (data.run?.qa_impl === "original" ? "authors' code" : "—");
  const selDetail = !p ? "—" : p.conflict ? `chose ${p.final_mode}` : "agree → skipped";
  const steps = [
    { name: "Load dataset", detail: `${DATASET_NAMES[q.dataset] || q.dataset} · ${data.table ? data.table.n_rows + "×" + data.table.n_cols : "table"}` },
    { name: "Build tree", detail: info.mode ? `${info.mode} mode` : (data.tree ? "tree ready" : "no tree") },
    { name: "Evaluate", detail: info.coverage != null ? `${(+info.coverage).toFixed(2)} · ${(+info.structure).toFixed(2)}` : "scores n/a" },
    { name: "Route", detail: strategy },
    { name: "Textual", detail: p?.textual_answer ?? "—" },
    { name: "Symbolic", detail: p?.symbolic_answer ?? "—" },
    { name: "Selector", detail: selDetail },
    { name: "Answer", detail: `${p?.final_answer ?? "—"} ${p?.final_ok ? "✓" : "✗"}` },
  ];
  const narr = narration(step, data, hits.length, strategy);
  const chartItems = hits.filter((h) => h.value !== undefined && normNum(h.value) !== null).slice(0, 12)
    .map((h) => ({ label: h.path.slice(-3, -1).join(" › ") || h.name, value: parseFloat(normNum(h.value!)!), hit: true }));
  const replay = () => { setStep(0); setPlaying(true); };

  return (
    <div className="m-stack ask-layout" style={{ display: "grid", gridTemplateColumns: "270px minmax(0,1fr) 330px", minHeight: "calc(100vh - 56px)" }}>
      <aside style={{ borderRight: "1px solid var(--line)", padding: 16, display: "flex", flexDirection: "column", gap: 12 }}>
        <div className="label">Dataset</div>
        <div className="card">{DATASET_NAMES[q.dataset] || q.dataset}<div className="faint" style={{ fontSize: 12 }}>{q.uid}</div></div>
        <div className="label">Run</div>
        <select className="input" value={data.run?.tag || ""} onChange={(e) => go(`/ask/${uid}?run=${e.target.value}`)}>
          {dsRuns.filter((r) => r.method !== "direct").map((r) => <option key={r.tag} value={r.tag}>{r.is_main ? "⭐ " : ""}{r.label.includes(r.tag) ? r.tag : r.label}</option>)}
        </select>
        <div className="label">Table</div>
        <div className="card" style={{ fontSize: 12, color: "var(--text2)", lineHeight: 1.6 }}>
          {data.table ? <>{data.table.n_rows} rows × {data.table.n_cols} cols<br /><span className="faint">≈ {data.table.approx_tokens.toLocaleString()} tokens{data.table.truncated ? " · display trimmed" : ""}</span></> : "not available"}
        </div>
        <div className="label">Other runs on this question</div>
        <div style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12, maxHeight: 300, overflow: "auto" }}>
          {data.all_runs.map((r) => (
            <a key={r.run} href={r.method === "direct" ? undefined : `#/ask/${uid}?run=${r.run}`} style={{ display: "flex", justifyContent: "space-between", gap: 8, padding: "6px 8px", borderRadius: 8, background: r.run === data.run?.tag ? "var(--raise)" : "transparent", color: "var(--text2)" }}>
              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.run}</span>
              <span className={r.final_ok ? "ok" : "bad"}>{r.final_ok ? "✓" : "✗"}</span>
            </a>
          ))}
        </div>
        <button className="btn" style={{ marginTop: "auto" }} onClick={async () => { const r = await api<{ uid: string }>("/api/questions/random?" + qs({ dataset: q.dataset })); go("/ask/" + r.uid); }}>Random question ↻</button>
      </aside>

      <main style={{ padding: "18px 20px", display: "flex", flexDirection: "column", gap: 14, minWidth: 0 }}>
        <div className="row" style={{ alignItems: "flex-end" }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div className="faint" style={{ fontSize: 12 }}>{DATASET_NAMES[q.dataset]} · {q.uid}</div>
            <h1 style={{ fontSize: 24, lineHeight: 1.3, marginTop: 4 }}>{q.question}</h1>
            <div className="row" style={{ flexWrap: "wrap", gap: 8, marginTop: 8 }}>
              <span className="chip teal">Query type · {q.query_type}</span>
              <span className="chip">Family · {q.qt_family}</span>
              <span className="chip">Language · {q.language === "zh" ? "Chinese" : "English"}</span>
              {data.tree && <span className="chip">Tree · {data.tree.n_nodes.toLocaleString()} nodes</span>}
              <span className="chip">Gold · {q.gold}</span>
            </div>
          </div>
          <button className="btn primary" onClick={playing ? () => setPlaying(false) : replay}>{playing ? "Pause ❚❚" : step >= 8 ? "Replay ↻" : "Play ▶"}</button>
        </div>
        {isDirect ? <div className="card">This is a direct-prompting run (no tree). Pick an ASTRA run on the left.</div> : <Stepper steps={steps} current={step} />}

        <div className="m-stack split" style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) minmax(0,1.2fr)", gap: 14, flex: 1, minHeight: 440 }}>
          <section className="panel" style={{ display: "flex", flexDirection: "column", gap: 10, minWidth: 0 }}>
            <div className="row" style={{ justifyContent: "space-between", fontSize: 12 }}><span><b>Original table</b> <span className="muted">· evidence cells glow</span></span></div>
            {data.table ? <TableGrid grid={data.table.grid} hits={hits} reveal={reveal} /> : <div className="muted">Table not available.</div>}
            <div className="grid" style={{ gridTemplateColumns: "1fr 1fr", marginTop: "auto" }}>
              <Score label="Coverage" v={step >= 3 ? info.coverage : null} color="var(--teal)" />
              <Score label="Structure" v={step >= 3 ? info.structure : null} color="var(--blue)" />
            </div>
          </section>
          <section className="panel" style={{ display: "flex", flexDirection: "column", gap: 10, minWidth: 0 }}>
            <div className="row" style={{ justifyContent: "space-between", fontSize: 12 }}>
              <span><b>Tree</b> <span className="muted">· <span style={{ color: "var(--blue-l)" }}>path</span> and <span className="ok">evidence</span> ({hits.length})</span></span>
              <div className="seg">
                {(["hierarchy", "radial", "chart"] as const).map((v) => <button key={v} className={view === v ? "on" : ""} onClick={() => setView(v)}>{v[0].toUpperCase() + v.slice(1)}</button>)}
              </div>
            </div>
            {view === "chart" ? <BarChart items={reveal ? chartItems : []} />
              : tree ? <TreeView root={tree} mode={view} reveal={reveal} dim={step < 2} />
              : <div className="muted" style={{ padding: 20 }}>No tree stored for this run.</div>}
          </section>
        </div>
      </main>

      <aside style={{ borderLeft: "1px solid var(--line)", padding: 16, display: "flex", flexDirection: "column", gap: 12 }}>
        <div className="card" style={{ padding: 16 }}>
          <div className="label" style={{ color: "var(--teal-l)" }}>{narr.tag}</div>
          <h3 style={{ fontSize: 18, marginTop: 6 }}>{narr.title}</h3>
          <p style={{ margin: "6px 0 0", fontSize: 13, lineHeight: 1.6, color: "var(--text2)" }}>{narr.body}</p>
        </div>
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 13 }}>
          <Ans label={`Textual · ${strategy}`} v={step > 4 ? p?.textual_answer : null} ok={p?.textual_ok} running={step === 4} />
          <Ans label="Symbolic · python" v={step > 5 ? p?.symbolic_answer : null} ok={p?.symbolic_ok} running={step === 5} />
          <Ans label="Selector" v={step > 6 ? selDetail : null} ok={null} running={step === 6} />
          {directRun && <Ans label={`Direct prompting · ${directRun.model_short}`} v={step >= 8 ? directRun.direct_answer : null} ok={directRun.direct_ok} running={false} />}
        </div>
        <div className="card">
          <div className="label" style={{ marginBottom: 6 }}>Symbolic code</div>
          <pre className="code" style={{ opacity: step >= 5 ? 1 : 0.25, maxHeight: 220, overflow: "auto" }}>{p?.symbolic_code || "(no code stored)"}</pre>
          {p?.symbolic_error && step >= 6 && <div className="bad" style={{ fontSize: 12, marginTop: 6 }}>error: {p.symbolic_error}</div>}
        </div>
        {p?.textual_raw && step >= 5 && (
          <details className="card"><summary style={{ cursor: "pointer", fontSize: 12, color: "var(--muted)" }}>Textual model output</summary>
            <pre className="code" style={{ marginTop: 8, maxHeight: 200, overflow: "auto" }}>{p.textual_raw.slice(-1500)}</pre></details>
        )}
        <div className="card" style={{ marginTop: "auto", padding: 16, background: step >= 7 ? (p?.final_ok ? "var(--teal-bg)" : "var(--red-bg)") : "var(--card)", borderColor: step >= 7 ? (p?.final_ok ? "var(--teal)" : "var(--red)") : "var(--line2)" }}>
          <div className="label" style={{ color: "var(--teal-l)" }}>Final answer</div>
          <div style={{ fontFamily: "var(--display)", fontSize: 36, fontWeight: 600, lineHeight: 1.2, wordBreak: "break-word" }}>{step >= 7 ? p?.final_answer || "—" : "?"}</div>
          <div style={{ fontSize: 13 }} className={p?.final_ok ? "ok" : "bad"}>{step >= 7 ? (p?.final_ok ? `✓ matches gold (${q.gold})` : `✗ gold answer: ${q.gold}`) : <span className="muted">waiting for all steps</span>}</div>
        </div>
      </aside>
    </div>
  );
}

function Score({ label, v, color }: { label: string; v: any; color: string }) {
  const n = v == null ? null : +v;
  return (
    <div className="card" style={{ padding: 10 }}>
      <div className="faint" style={{ fontSize: 11 }}>{label}</div>
      <div style={{ fontFamily: "var(--display)", fontSize: 22 }}>{n == null ? "—" : n.toFixed(2)}</div>
      <div className="bar" style={{ height: 4 }}><div style={{ width: (n ?? 0) * 100 + "%", background: color, transition: "width .5s" }} /></div>
    </div>
  );
}

function Ans({ label, v, ok, running }: { label: string; v: any; ok: number | null | undefined; running: boolean }) {
  return (
    <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start" }}>
      <span className="muted">{label}</span>
      <b style={{ textAlign: "right", wordBreak: "break-word", maxWidth: 170, color: running ? "var(--blue-l)" : v == null ? "var(--faint)" : ok === 1 ? "var(--teal-l)" : ok === 0 ? "var(--red)" : "var(--text)" }}>
        {running ? "running…" : v == null ? "—" : String(v)}
      </b>
    </div>
  );
}

function narration(step: number, d: Detail, nHits: number, strategy: string) {
  const info = d.tree?.info || {}, p = d.prediction;
  const N = [
    ["STEP 1 · LOAD", "Loading the dataset", `Reading the question, its gold answer and the original table (${d.table?.n_rows ?? "?"} rows).`],
    ["STEP 2 · ADASTR", "Building the tree", `ASTRA turns the table into a tree${info.mode ? ` using ${info.mode} mode` : ""}: every cell is nested under its headers.`],
    ["STEP 3 · EVALUATE", "Checking tree quality", info.coverage != null ? `Coverage ${(+info.coverage).toFixed(2)} and structure ${(+info.structure).toFixed(2)} (thresholds 0.80 and 0.70)${info.refined ? "; the tree was refined" : ""}.` : "Quality scores were not stored for this run."],
    ["STEP 4 · ROUTE", "Choosing a strategy", strategy === "leaf2root" ? "This needs many cells, so the router picks leaf → root: collect matching leaves, then climb." : strategy === "root2leaf" ? "This is a lookup, so the router picks root → leaf: follow the branches named in the question." : "The authors' textual code reasons over the tree paths directly."],
    ["STEP 5 · TEXTUAL", "Reading the tree", `The model reads the selected paths and answers: ${p?.textual_answer ?? "—"}. ${nHits} evidence leaves are highlighted.`],
    ["STEP 6 · SYMBOLIC", "Writing code", `The model writes Python over the tree; the sandbox returns ${p?.symbolic_answer ?? "—"}${p?.symbolic_error ? " (with an error)" : ""}.`],
    ["STEP 7 · SELECTOR", "Comparing answers", p?.conflict ? `The two answers differ, so Qwen3-8B chose the ${p.final_mode} answer${p.selector_fallback ? " (fallback)" : ""}.` : "Both modes agree (or one is empty), so no selector call is needed."],
    ["STEP 8 · ANSWER", "Final answer", `${p?.final_answer ?? "—"} — ${p?.final_ok ? "matches the gold answer" : "does not match the gold answer " + d.question.gold}.`],
    ["COMPLETE", "All steps finished", "Press Replay to watch again, switch the tree view, or open another run of this question on the left."],
  ];
  const [tag, title, body] = N[Math.min(step, 8)];
  return { tag, title, body };
}
