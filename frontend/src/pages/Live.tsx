// Live mode: upload a table (or pick one from the datasets), ask a new question, watch ASTRA stream each step.
import { useEffect, useMemo, useRef, useState } from "react";
import { DATASET_NAMES, qs, useApi } from "../api";
import { focusPaths, markEvidence, normNum, toTree } from "../evidence";
import TreeView from "../components/TreeView";
import { BarChart, Stepper, TableGrid } from "../components/Widgets";

type Status = { available: boolean; reason?: string; model?: string; used_today: number; limit: number; spent_today_usd: number; budget_usd: number; busy: boolean };
type StepData = Record<number, any>;

const NAMES = ["Load table", "Build tree", "Evaluate", "Route", "Textual", "Symbolic", "Selector", "Answer"];

export default function Live() {
  const status = useApi<Status>("/api/live/status");
  const [source, setSource] = useState<"upload" | "dataset">("upload");
  const [upload, setUpload] = useState<any>(null);
  const [upErr, setUpErr] = useState("");
  const [pick, setPick] = useState<any>(null);
  const [search, setSearch] = useState("");
  const [question, setQuestion] = useState("");
  const [alsoDirect, setAlsoDirect] = useState(true);
  const [reuseTree, setReuseTree] = useState(true);
  const [qtype, setQtype] = useState<string>("");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [steps, setSteps] = useState<StepData>({});
  const [current, setCurrent] = useState(-1);
  const [done, setDone] = useState<any>(null);
  const [view, setView] = useState<"hierarchy" | "radial" | "chart">("hierarchy");
  const abortRef = useRef<AbortController | null>(null);

  const results = useApi<any>(source === "dataset" && search.length >= 2 ? "/api/questions?" + qs({ q: search, size: 8 }) : null);
  const pickDetail = useApi<any>(pick ? `/api/questions/${encodeURIComponent(pick.uid)}` : null);

  useEffect(() => { // live query-type label while typing
    if (question.trim().length < 6) { setQtype(""); return; }
    const t = setTimeout(() => fetch("/api/classify?" + qs({ q: question })).then((r) => r.json()).then((d) => setQtype(d.type)).catch(() => {}), 350);
    return () => clearTimeout(t);
  }, [question]);

  const onFile = (f: File | undefined) => {
    if (!f) return;
    setUpErr(""); setUpload(null);
    const reader = new FileReader();
    reader.onload = async () => {
      const b64 = String(reader.result).split(",")[1] || "";
      const r = await fetch("/api/live/upload", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: f.name, content_b64: b64 }) });
      const d = await r.json();
      if (!r.ok) setUpErr(d.detail || "upload failed"); else setUpload(d);
    };
    reader.readAsDataURL(f);
  };

  const run = async () => {
    setError(""); setSteps({}); setCurrent(0); setDone(null); setRunning(true);
    const body = { question, upload_id: source === "upload" ? upload?.upload_id : undefined, uid: source === "dataset" ? pick?.uid : undefined, reuse_tree: reuseTree, also_direct: alsoDirect };
    const ctrl = new AbortController(); abortRef.current = ctrl;
    try {
      const r = await fetch("/api/live/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: ctrl.signal });
      if (!r.ok || !r.body) { const d = await r.json().catch(() => ({})); throw new Error(d.detail || r.statusText); }
      const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { value, done: end } = await reader.read();
        if (end) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
          const line = chunk.split("\n").find((l) => l.startsWith("data: "));
          if (!line) continue;
          const ev = JSON.parse(line.slice(6));
          if (ev.type === "step") {
            setSteps((s) => ({ ...s, [ev.step]: { ...(s[ev.step] || {}), ...ev } }));
            setCurrent(ev.status === "done" ? ev.step + 1 : ev.step);
          } else if (ev.type === "done") { setDone(ev); setCurrent(8); }
          else if (ev.type === "error") setError(ev.message);
        }
      }
    } catch (e: any) { if (e.name !== "AbortError") setError(String(e.message || e)); }
    finally { setRunning(false); status && fetch("/api/live/status"); }
  };

  const grid: string[][] | null = steps[0]?.grid || (source === "upload" ? upload?.preview : pickDetail.data?.table?.grid) || null;
  // rebuild the tree each time evidence changes, because marking mutates the nodes
  const [tree, hits] = useMemo(() => {
    if (!steps[1]?.tree) return [null, []] as [any, any[]];
    const t = toTree(steps[1].tree);
    const byPath = steps[4]?.paths ? focusPaths(t, steps[4].paths, [done?.answer, steps[6]?.final_mode ? steps[7]?.answer : null, steps[5]?.answer, steps[4]?.answer]) : [];
    if (byPath.length) return [t, byPath]; // real navigation paths win
    const t2 = toTree(steps[1].tree);
    const byCode = steps[5]?.code ? markEvidence(t2, steps[5].code, [steps[5]?.answer, steps[4]?.answer]) : [];
    return [t2, byCode];
  }, [steps[1]?.tree, steps[4]?.paths, steps[5]?.code, done?.answer]);
  const reveal = current >= 5;
  const s = status.data;
  const ready = question.trim().length > 3 && (source === "upload" ? !!upload : !!pick) && s?.available && !running;
  const stepDefs = NAMES.map((n, i) => ({ name: n, detail: detail(i, steps[i]) }));
  const chartItems = hits.filter((h) => h.value !== undefined && normNum(h.value) !== null).slice(0, 12)
    .map((h) => ({ label: h.path.slice(-2, -1).join("") || h.name, value: parseFloat(normNum(h.value!)!), hit: true }));

  return (
    <div className="page" style={{ display: "flex", flexDirection: "column", gap: 14, maxWidth: 1700 }}>
      <div className="row" style={{ flexWrap: "wrap" }}>
        <h1 style={{ fontSize: 26, marginRight: "auto" }}>Ask a new question <span className="chip teal" style={{ verticalAlign: "middle", fontSize: 12 }}>LIVE</span></h1>
        {s && <span className={"chip " + (s.available ? "teal" : "red")}>{s.available ? `● ${s.model}` : "● live mode unavailable"}</span>}
        {s && <span className="chip">Today {s.used_today} / {s.limit} questions · ${s.spent_today_usd.toFixed(3)} of ${s.budget_usd.toFixed(2)}</span>}
      </div>
      {s && !s.available && <div className="error">Live mode is off: {s.reason}. Replay mode still works. Check that ASTRA-repro\.env has your API key.</div>}

      <div className="m-stack split" style={{ display: "grid", gridTemplateColumns: "minmax(0,1.2fr) minmax(0,1fr)", gap: 14 }}>
        <section className="panel" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div className="seg" style={{ alignSelf: "flex-start" }}>
            <button className={source === "upload" ? "on" : ""} onClick={() => setSource("upload")}>Upload my table</button>
            <button className={source === "dataset" ? "on" : ""} onClick={() => setSource("dataset")}>Use a dataset table</button>
          </div>
          {source === "upload" ? (
            <label style={{ border: "2px dashed var(--line2)", borderRadius: 14, padding: 18, display: "flex", alignItems: "center", gap: 14, cursor: "pointer" }}
              onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); onFile(e.dataTransfer.files[0]); }}>
              <span style={{ width: 48, height: 48, borderRadius: 12, background: "var(--teal-bg)", color: "var(--teal-l)", display: "flex", alignItems: "center", justifyContent: "center", fontSize: 22 }} aria-hidden="true">⇪</span>
              <span style={{ flex: 1 }}><b>{upload ? upload.name : "Drop an Excel or CSV file, or click to choose"}</b><br />
                <span className="muted" style={{ fontSize: 12 }}>{upload ? `${upload.n_rows} rows × ${upload.n_cols} columns · ${upload.header_rows} header row(s) · ≈ ${upload.approx_tokens.toLocaleString()} tokens` : ".xlsx · .csv · .tsv · up to 5 MB · multi-level and merged headers welcome"}</span></span>
              <input type="file" accept=".xlsx,.xlsm,.csv,.tsv" style={{ display: "none" }} onChange={(e) => onFile(e.target.files?.[0])} />
            </label>
          ) : (
            <div>
              <input className="input" style={{ width: "100%" }} placeholder="Find a question to borrow its table, e.g. touchdowns" value={search} onChange={(e) => setSearch(e.target.value)} />
              <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 8, maxHeight: 180, overflow: "auto" }}>
                {results.data?.items?.map((it: any) => (
                  <div key={it.uid} className="card" onClick={() => { setPick(it); setQuestion(it.question); }} style={{ cursor: "pointer", fontSize: 13, borderColor: pick?.uid === it.uid ? "var(--teal)" : "var(--line)" }}>
                    <span className="faint">{DATASET_NAMES[it.dataset]} · </span>{it.question}
                  </div>
                ))}
              </div>
              {pick && <label style={{ display: "flex", gap: 8, fontSize: 13, marginTop: 8 }}><input type="checkbox" checked={reuseTree} onChange={(e) => setReuseTree(e.target.checked)} /> Reuse the tree built in the experiments (faster, cheaper)</label>}
            </div>
          )}
          {upErr && <div className="error">{upErr}</div>}
          <label className="label" htmlFor="q">Your question</label>
          <div className="row">
            <input id="q" className="input" style={{ flex: 1, borderColor: "var(--teal)" }} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Which region had the largest revenue growth from Q1 to Q2?" />
            {running ? <button className="btn" onClick={() => abortRef.current?.abort()}>Stop</button>
              : <button className="btn primary" disabled={!ready} onClick={run} style={{ opacity: ready ? 1 : 0.5 }}>Run ASTRA ▶</button>}
          </div>
          <div className="row" style={{ flexWrap: "wrap", gap: 8, fontSize: 12 }}>
            {qtype && <span className="chip teal">Detected type · {qtype}</span>}
            <label style={{ display: "flex", gap: 6 }}><input type="checkbox" checked={alsoDirect} onChange={(e) => setAlsoDirect(e.target.checked)} /> also run direct prompting to compare</label>
            <span className="faint">≈ $0.01–0.03 per question</span>
          </div>
          {error && <div className="error">{error}</div>}
        </section>
        <section className="panel" style={{ display: "flex", flexDirection: "column", gap: 10, minHeight: 220 }}>
          <b style={{ fontSize: 13 }}>Table <span className="muted">· evidence cells glow</span></b>
          {grid ? <TableGrid grid={grid} hits={hits} reveal={reveal} maxRows={25} /> : <div className="muted">Upload a file or pick a dataset table to see it here.</div>}
        </section>
      </div>

      {current >= 0 && (
        <>
          <Stepper steps={stepDefs} current={current} />
          <div className="m-stack split" style={{ display: "grid", gridTemplateColumns: "minmax(0,1.5fr) minmax(0,1fr)", gap: 14, minHeight: 460 }}>
            <section className="panel" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div className="row" style={{ justifyContent: "space-between", fontSize: 12 }}>
                <span><b>Tree</b> <span className="muted">· {steps[1]?.mode ? `${steps[1].mode} mode` : "building…"}{steps[1]?.reused ? " (reused)" : ""} · evidence {hits.length}</span></span>
                <div className="seg">{(["hierarchy", "radial", "chart"] as const).map((v) => <button key={v} className={view === v ? "on" : ""} onClick={() => setView(v)}>{v[0].toUpperCase() + v.slice(1)}</button>)}</div>
              </div>
              {view === "chart" ? <BarChart items={reveal ? chartItems : []} />
                : tree ? <TreeView root={tree} mode={view} reveal={reveal} /> : <div className="muted" style={{ padding: 20 }}>{running ? "Building the tree with the LLM… (can take 10–60 s)" : "No tree."}</div>}
            </section>
            <aside style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 13 }}>
                <Row label={`Textual · ${steps[3]?.strategy || "…"}`} v={steps[4]?.answer} running={current === 4} />
                <Row label="Symbolic · python" v={steps[5]?.answer} running={current === 5} />
                <Row label="Selector" v={steps[6] ? (steps[6].conflict ? `chose ${steps[6].final_mode}` : "agree → skipped") : undefined} running={current === 6} />
                {alsoDirect && <Row label="Direct prompting" v={steps[7]?.direct} running={current === 7} />}
              </div>
              <div className="card"><div className="label" style={{ marginBottom: 6 }}>Symbolic code</div>
                <pre className="code" style={{ maxHeight: 200, overflow: "auto" }}>{steps[5]?.code || (current >= 5 ? "…" : "waiting")}</pre>
                {steps[5]?.error && <div className="bad" style={{ fontSize: 12 }}>error: {String(steps[5].error).slice(0, 200)}</div>}</div>
              <div className="card" style={{ padding: 16, background: done ? "var(--teal-bg)" : "var(--card)", borderColor: done ? "var(--teal)" : "var(--line2)" }}>
                <div className="label ok">Final answer</div>
                <div style={{ fontFamily: "var(--display)", fontSize: 34, fontWeight: 600, wordBreak: "break-word" }}>{done ? String(done.answer ?? "—") : running ? "…" : "?"}</div>
                {done && <div className="muted" style={{ fontSize: 12 }}>{done.final_mode} answer · {done.seconds}s · ${Number(done.cost_usd).toFixed(4)} · {done.model}</div>}
              </div>
            </aside>
          </div>
        </>
      )}
    </div>
  );
}

function Row({ label, v, running }: { label: string; v: any; running: boolean }) {
  return (
    <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start" }}>
      <span className="muted">{label}</span>
      <b style={{ textAlign: "right", maxWidth: 200, wordBreak: "break-word", color: running ? "var(--blue-l)" : v == null ? "var(--faint)" : "var(--text)" }}>{running ? "running…" : v == null ? "—" : String(v)}</b>
    </div>
  );
}

function detail(i: number, d: any): string {
  if (!d || d.status !== "done") return "";
  switch (i) {
    case 0: return `${d.n_rows}×${d.n_cols}`;
    case 1: return `${d.mode || "tree"}${d.reused ? " (reused)" : ""}`;
    case 2: return d.coverage != null ? `${(+d.coverage).toFixed(2)} · ${(+d.structure).toFixed(2)}` : "n/a";
    case 3: return d.strategy;
    case 4: return String(d.answer ?? "—");
    case 5: return String(d.answer ?? "—");
    case 6: return d.conflict ? `chose ${d.final_mode}` : "agree";
    case 7: return String(d.answer ?? "—");
    default: return "";
  }
}
