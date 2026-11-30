// Home, Datasets, Query types, and placeholder pages (filled in the next stages).
import { DATASET_NAMES, Run, useApi } from "../api";
import { ErrorBox, Loading } from "../components/Widgets";

export function Home() {
  const h = useApi<any>("/api/health");
  return (
    <div className="page" style={{ maxWidth: 1300, display: "flex", flexDirection: "column", gap: 28, paddingTop: 40 }}>
      <div>
        <span className="chip teal">Thesis project · reproduction of ASTRA (ACL 2026)</span>
        <h1 style={{ fontSize: 54, lineHeight: 1.05, margin: "18px 0 14px" }}>Ask any complex table.<br /><span className="ok">Watch the reasoning.</span></h1>
        <p style={{ fontSize: 17, lineHeight: 1.7, color: "var(--text2)", maxWidth: 640, margin: 0 }}>
          ASTRA turns messy, multi-level tables into trees, then answers with two kinds of reasoning: reading the tree and writing code. See every step, every path and every number.
        </p>
        <div className="row" style={{ marginTop: 24 }}>
          <a className="btn primary" style={{ display: "inline-flex", alignItems: "center" }} href="#/ask/hitab-4f50e22b30314815e02e78ac103d8424">Replay a question ▶</a>
          <a className="btn" style={{ display: "inline-flex", alignItems: "center" }} href="#/explorer">Explore {h.data?.questions?.toLocaleString() ?? "4,582"} results</a>
          <a className="btn" style={{ display: "inline-flex", alignItems: "center" }} href="#/results">See the findings</a>
        </div>
      </div>
      <div className="m-2 grid" style={{ gridTemplateColumns: "repeat(5, minmax(0,1fr))" }}>
        <Kpi v="5" l="datasets · 3 from the paper, 2 new" />
        <Kpi v={h.data?.questions?.toLocaleString() ?? "…"} l="questions answered and judged" />
        <Kpi v={h.data?.trees?.toLocaleString() ?? "…"} l="trees built by ASTRA" />
        <Kpi v="2 of 3" l="paper datasets within 3 points" teal />
        <Kpi v="20" l="query types recognised" />
      </div>
      {h.error && <ErrorBox error={h.error} />}
    </div>
  );
}

function Kpi({ v, l, teal }: { v: string; l: string; teal?: boolean }) {
  return <div className="card" style={{ padding: 16 }}><div className={"kpi " + (teal ? "ok" : "")} style={{ fontSize: 30 }}>{v}</div><div className="muted" style={{ fontSize: 12 }}>{l}</div></div>;
}

export function Datasets() {
  const ds = useApi<any[]>("/api/datasets");
  const runs = useApi<Run[]>("/api/runs?main_only=true");
  if (ds.error) return <div className="page"><ErrorBox error={ds.error} /></div>;
  if (!ds.data || !runs.data) return <Loading />;
  const best = (d: string, method: string) => {
    const rs = runs.data!.filter((r) => r.dataset === d && r.method === method);
    const r = rs.find((x) => x.model_short === "V3" && (method === "direct" || x.qa_impl === "original")) || rs[0];
    return r ? { v: method === "direct" ? r.direct : r.selection, m: r.model_short } : null;
  };
  return (
    <div className="page">
      <div className="muted" style={{ fontSize: 12 }}>5 BENCHMARKS</div>
      <h1 style={{ fontSize: 30, margin: "6px 0 18px" }}>Three from the paper, two to test generalisation</h1>
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(230px, 100%), 1fr))" }}>
        {ds.data.map((d) => {
          const a = best(d.dataset, "astra"), dr = best(d.dataset, "direct");
          return (
            <a key={d.dataset} href={"#/explorer"} className="panel" style={{ color: "var(--text)", display: "flex", flexDirection: "column", gap: 10 }}>
              <span className={"chip " + (["aitqa", "sstqa", "hitab"].includes(d.dataset) ? "blue" : "teal")} style={{ alignSelf: "flex-start" }}>{["aitqa", "sstqa", "hitab"].includes(d.dataset) ? "Paper" : "New in thesis"}</span>
              <h2 style={{ fontSize: 22 }}>{DATASET_NAMES[d.dataset] || d.dataset}</h2>
              <div className="muted" style={{ fontSize: 13, lineHeight: 1.9 }}>Questions <b style={{ float: "right", color: "var(--text)" }}>{d.questions.toLocaleString()}</b><br />Tables <b style={{ float: "right", color: "var(--text)" }}>{d.tables.toLocaleString()}</b><br />Language <b style={{ float: "right", color: "var(--text)" }}>{d.zh > 0 ? "Chinese" : "English"}</b></div>
              <div className="card" style={{ fontSize: 13, marginTop: "auto" }}>
                <div className="row" style={{ justifyContent: "space-between" }}><span>ASTRA ({a?.m})</span><b className={a && dr && a.v! > dr.v! ? "ok" : ""}>{a?.v?.toFixed(1) ?? "–"}</b></div>
                <div className="row" style={{ justifyContent: "space-between", marginTop: 6 }}><span>Direct ({dr?.m})</span><b className={a && dr && dr.v! > a.v! ? "ok" : ""}>{dr?.v?.toFixed(1) ?? "–"}</b></div>
              </div>
            </a>
          );
        })}
      </div>
    </div>
  );
}

export function QueryTypes() {
  const t = useApi<any>("/api/query-types?run=hitab_astra_dsv3_origqa");
  const all = useApi<any>("/api/query-types");
  if (all.error) return <div className="page"><ErrorBox error={all.error} /></div>;
  if (!all.data) return <Loading />;
  const counts: Record<string, number> = {};
  all.data.stats.forEach((s: any) => { counts[s.query_type] = s.n; });
  const acc: Record<string, number> = {};
  (t.data?.stats || []).forEach((s: any) => { acc[s.query_type] = s.acc; });
  return (
    <div className="page">
      <div className="muted" style={{ fontSize: 12 }}>20 QUERY TYPES · labelled automatically for all questions</div>
      <h1 style={{ fontSize: 28, margin: "6px 0 18px" }}>What kinds of questions can you ask a table?</h1>
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(220px, 100%), 1fr))" }}>
        {all.data.types.map((ty: any) => (
          <a key={ty.type} href="#/explorer" className="panel" style={{ color: "var(--text)", padding: 14, display: "flex", flexDirection: "column", gap: 6 }}>
            <b>{ty.type}</b>
            <span className="muted" style={{ fontSize: 12 }}>{ty.family}</span>
            <span style={{ marginTop: "auto", fontSize: 12 }}>{(counts[ty.type] || 0).toLocaleString()} questions{acc[ty.type] != null ? <> · HiTab acc. <b className="ok">{acc[ty.type]}%</b></> : null}</span>
          </a>
        ))}
      </div>
    </div>
  );
}

export function Soon({ title }: { title: string }) {
  return (
    <div className="page" style={{ maxWidth: 800, paddingTop: 60 }}>
      <h1 style={{ fontSize: 30 }}>{title}</h1>
      <p className="muted">This page is designed (see the design canvas) and will be built in the next stage.</p>
    </div>
  );
}
