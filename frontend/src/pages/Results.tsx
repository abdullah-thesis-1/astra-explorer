import { useState } from "react";
import { DATASET_NAMES, PAPER, Run, useApi } from "../api";
import { ErrorBox, Loading, Pct } from "../components/Widgets";

const ORDER = ["aitqa", "sstqa", "hitab", "realhitbench", "mmqa"];

export default function Results() {
  const { data, error } = useApi<Run[]>("/api/runs");
  const [model, setModel] = useState<"V3" | "V4.1">("V3");
  if (error) return <div className="page"><ErrorBox error={error} /></div>;
  if (!data) return <Loading />;
  const main = data.filter((r) => r.is_main);
  const pick = (ds: string, m: string, method: string, impl?: string) =>
    main.find((r) => r.dataset === ds && r.model_short === m && r.method === method && (!impl || r.qa_impl === impl));
  const datasets = ORDER.filter((d) => main.some((r) => r.dataset === d && r.model_short === model));

  return (
    <div className="page" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-end" }}>
        <div>
          <div className="muted" style={{ fontSize: 12 }}>Accuracy % · GPT-5 judge · differences vs the paper in colour (teal = within 3 points)</div>
          <h1 style={{ fontSize: 28, marginTop: 4 }}>Reproduction vs the paper</h1>
        </div>
        <div className="seg">{(["V3", "V4.1"] as const).map((m) => <button key={m} className={model === m ? "on" : ""} onClick={() => setModel(m)}>{m === "V3" ? "DeepSeek-V3 (paper model)" : "DeepSeek V4.1"}</button>)}</div>
      </div>

      <div className="m-stack split" style={{ display: "grid", gridTemplateColumns: "minmax(0,1.2fr) minmax(0,1fr)", gap: 16 }}>
        <section className="panel">
          <b>Adaptive selection accuracy</b>
          <div className="muted" style={{ fontSize: 12, margin: "4px 0 14px" }}>
            <span style={{ color: "var(--teal)" }}>■</span> {model === "V3" ? "authors' code" : "our code"} · <span style={{ color: "var(--blue)" }}>■</span> {model === "V3" ? "our code" : "direct prompting"} · <span style={{ color: "#3b4560" }}>■</span> paper
          </div>
          <div style={{ display: "flex", alignItems: "flex-end", gap: 28, height: 300, borderBottom: "1px solid var(--line2)", padding: "0 10px" }}>
            {datasets.map((ds) => {
              const a = model === "V3" ? pick(ds, "V3", "astra", "original") : pick(ds, "V4.1", "astra");
              const b = model === "V3" ? pick(ds, "V3", "astra", "astra") : pick(ds, "V4.1", "direct");
              const vals = [a?.selection, model === "V3" ? b?.selection : b?.direct, PAPER[ds]?.[2]];
              const colors = ["var(--teal)", "var(--blue)", "#3b4560"];
              return (
                <div key={ds} style={{ flex: 1, display: "flex", gap: 5, alignItems: "flex-end", justifyContent: "center", height: "100%" }}>
                  {vals.map((v, i) => v == null ? null : (
                    <div key={i} title={`${v}`} style={{ width: 34, height: `${(v / 100) * 270}px`, background: colors[i], borderRadius: "6px 6px 0 0", position: "relative" }}>
                      <span style={{ position: "absolute", top: -18, left: -6, right: -6, textAlign: "center", fontSize: 11, color: i === 2 ? "var(--muted)" : "var(--text)" }}>{v.toFixed(1)}</span>
                    </div>
                  ))}
                </div>
              );
            })}
          </div>
          <div style={{ display: "flex", gap: 28, padding: "8px 10px 0" }}>
            {datasets.map((ds) => <span key={ds} style={{ flex: 1, textAlign: "center", fontSize: 13 }}>{DATASET_NAMES[ds]}</span>)}
          </div>
        </section>

        <section className="panel">
          <b>ASTRA minus direct prompting (same model)</b>
          <div className="muted" style={{ fontSize: 12, margin: "4px 0 14px" }}>Positive = ASTRA better. Paper (V3): AIT-QA +13.1, SSTQA +18.7, HiTab +8.1.</div>
          {datasets.map((ds) => {
            const a = model === "V3" ? pick(ds, "V3", "astra", "original") : pick(ds, "V4.1", "astra");
            const d = pick(ds, model, "direct");
            if (!a?.selection || d?.direct == null) return null;
            const diff = a.selection - d.direct;
            const w = Math.min(48, Math.abs(diff) * 1.6);
            return (
              <div key={ds} style={{ display: "grid", gridTemplateColumns: "110px minmax(0,1fr) 70px", gap: 10, alignItems: "center", marginBottom: 12, fontSize: 13 }}>
                <span>{DATASET_NAMES[ds]}</span>
                <div className="bar" style={{ height: 14 }}>
                  <div style={{ position: "absolute", left: "50%", top: 0, bottom: 0, width: 1, background: "#3b4560" }} />
                  <div style={{ position: "absolute", height: 14, width: w + "%", left: diff >= 0 ? "50%" : `${50 - w}%`, background: diff >= 0 ? "var(--teal)" : "var(--red)", borderRadius: 6 }} />
                </div>
                <b className={diff >= 0 ? "ok" : "bad"}>{diff > 0 ? "+" : ""}{diff.toFixed(1)}</b>
              </div>
            );
          })}
        </section>
      </div>

      <section className="panel" style={{ padding: 0, overflow: "auto" }}>
        <table className="dtable">
          <thead><tr><th>DATASET</th><th>RUN</th><th>N</th><th>TEXTUAL</th><th>SYMBOLIC</th><th>ADAPTIVE SEL.</th><th>ORACLE</th><th>DIRECT</th><th>SELECTOR ACC.</th><th>COVERAGE / STRUCTURE</th></tr></thead>
          <tbody>
            {datasets.flatMap((ds) => {
              const rows = main.filter((r) => r.dataset === ds && r.model_short === model);
              const paper = model === "V3" ? PAPER[ds] : undefined;
              return [
                ...rows.map((r) => (
                  <tr key={r.tag}>
                    <td>{DATASET_NAMES[ds]}</td><td className="muted">{r.label}</td><td>{r.n}</td>
                    <td><Pct v={r.textual} paper={paper?.[0]} /></td><td><Pct v={r.symbolic} paper={paper?.[1]} /></td>
                    <td><b><Pct v={r.selection} paper={paper?.[2]} /></b></td><td><Pct v={r.oracle} paper={paper?.[3]} /></td>
                    <td><Pct v={r.direct} paper={r.method === "direct" ? paper?.[4] : undefined} /></td>
                    <td>{r.selector_acc != null ? r.selector_acc.toFixed(1) : "–"}</td>
                    <td className="muted">{r.coverage_avg != null ? `${r.coverage_avg.toFixed(3)} / ${r.structure_avg?.toFixed(3)}` : "–"}</td>
                  </tr>
                )),
                paper ? (
                  <tr key={ds + "-paper"} style={{ color: "var(--faint)" }}>
                    <td></td><td>paper</td><td></td><td>{paper[0]}</td><td>{paper[1]}</td><td>{paper[2]}</td><td>{paper[3]}</td><td>{paper[4]}</td><td>~70.6</td><td></td>
                  </tr>
                ) : null,
              ];
            })}
          </tbody>
        </table>
      </section>
    </div>
  );
}
