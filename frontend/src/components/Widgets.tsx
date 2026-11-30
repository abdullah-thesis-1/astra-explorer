import { normNum, TNode } from "../evidence";

export type StepDef = { name: string; detail: string };

export function Stepper({ steps, current }: { steps: StepDef[]; current: number }) {
  const pct = Math.round((Math.min(current, steps.length - 1) / (steps.length - 1)) * 92);
  return (
    <div className="stepper" style={{ gridTemplateColumns: `repeat(${steps.length}, minmax(0,1fr))` }}>
      <div className="track" />
      <div className="fill" style={{ width: pct + "%" }} />
      {steps.map((s, i) => {
        const cls = i < current ? "done" : i === current ? "active" : "";
        return (
          <div key={i} className={"step " + cls}>
            <div className="dot">{i < current ? "✓" : i + 1}</div>
            <div className="name">{s.name}</div>
            <div className="detail" title={s.detail}>{i < current ? s.detail : i === current ? "running…" : "waiting"}</div>
          </div>
        );
      })}
    </div>
  );
}

/** Original table grid; cells whose value matches an evidence leaf are highlighted. */
export function TableGrid({ grid, hits, reveal, maxRows = 40 }: { grid: string[][]; hits: TNode[]; reveal: boolean; maxRows?: number }) {
  // a cell glows when its value matches an evidence leaf AND its row contains a label from that leaf's path
  // (e.g. "Karachi" from "City - Karachi"), so equal numbers elsewhere in the table don't light up
  const norm = (v: string) => { const n = normNum(v); return n ?? String(v).trim().toLowerCase(); };
  const ev = hits.filter((h) => h.value !== undefined).map((h) => ({
    v: norm(h.value!),
    labels: new Set((h.path || []).flatMap((seg) => String(seg).split(" - ")).map((x) => x.trim().toLowerCase()).filter(Boolean)),
  }));
  const rowMatches = (r: string[], e: { labels: Set<string> }) => r.some((c) => c && e.labels.has(String(c).trim().toLowerCase()));
  const anyRowLabel = ev.some((e) => grid.some((r) => rowMatches(r, e)));
  const cellHit = (r: string[], v: string) => {
    if (!reveal || !v) return false;
    const nv = norm(v);
    return ev.some((e) => e.v === nv && (!anyRowLabel || rowMatches(r, e)));
  };
  const isHitRow = (r: string[]) => r.some((c) => cellHit(r, c));
  // show rows with hits first if the table is long
  let rows = grid.map((r, i) => ({ r, i }));
  if (grid.length > maxRows) {
    const header = rows.slice(0, 3);
    const hitRows = rows.slice(3).filter(({ r }) => isHitRow(r));
    const rest = rows.slice(3).filter(({ r }) => !isHitRow(r)).slice(0, Math.max(0, maxRows - 3 - hitRows.length));
    rows = [...header, ...hitRows, ...rest].sort((a, b) => a.i - b.i);
  }
  return (
    <div style={{ overflow: "auto", maxHeight: 420, border: "1px solid var(--line)", borderRadius: 10 }}>
      <table className="grid-table">
        <tbody>
          {rows.map(({ r, i }) => {
            const rowHit = isHitRow(r);
            return (
              <tr key={i} className={rowHit ? "hitrow" : ""}>
                {r.map((c, j) => <td key={j} className={cellHit(r, c) ? "hit" : ""} title={c}>{c}</td>)}
              </tr>
            );
          })}
        </tbody>
      </table>
      {grid.length > maxRows && <div className="faint" style={{ padding: 8, fontSize: 12 }}>Showing {rows.length} of {grid.length} rows (rows with evidence first).</div>}
    </div>
  );
}

/** Simple vertical bar chart of evidence values. */
export function BarChart({ items }: { items: { label: string; value: number; hit?: boolean }[] }) {
  if (!items.length) return <div className="muted" style={{ padding: 20 }}>No numeric evidence to chart for this question.</div>;
  const max = Math.max(...items.map((i) => Math.abs(i.value)), 1);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8, height: "100%", minHeight: 300 }}>
      <div style={{ flex: 1, display: "flex", alignItems: "flex-end", gap: 12, borderBottom: "1px solid var(--line2)", padding: "0 8px", minHeight: 240 }}>
        {items.map((it, i) => (
          <div key={i} style={{ flex: 1, display: "flex", flexDirection: "column", alignItems: "center", gap: 6, minWidth: 0 }}>
            <span className="mono" style={{ fontSize: 12, color: it.hit ? "var(--teal-l)" : "var(--faint)" }}>{fmt(it.value)}</span>
            <div style={{ width: "100%", maxWidth: 70, height: Math.max(4, (Math.abs(it.value) / max) * 220), background: it.hit ? "var(--teal)" : "var(--line2)", borderRadius: "6px 6px 0 0", transition: "height .5s" }} />
          </div>
        ))}
      </div>
      <div style={{ display: "flex", gap: 12, padding: "0 8px" }}>
        {items.map((it, i) => <span key={i} title={it.label} style={{ flex: 1, minWidth: 0, textAlign: "center", fontSize: 11, color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{it.label}</span>)}
      </div>
    </div>
  );
}

export const fmt = (v: number) => (Math.abs(v) >= 1000 ? v.toLocaleString("en-US", { maximumFractionDigits: 2 }) : String(+v.toFixed(4)));

export function Pct({ v, paper }: { v: number | null | undefined; paper?: number }) {
  if (v === null || v === undefined) return <span className="faint">–</span>;
  const d = paper !== undefined ? v - paper : null;
  return (
    <span>
      {v.toFixed(1)}
      {d !== null && <span style={{ fontSize: 11, marginLeft: 6, color: Math.abs(d) <= 3 ? "var(--teal-l)" : "var(--red)" }}>{d > 0 ? "+" : ""}{d.toFixed(1)}</span>}
    </span>
  );
}

export function Loading({ what = "Loading" }: { what?: string }) {
  return <div className="muted" style={{ padding: 30 }}>{what}…</div>;
}

export function ErrorBox({ error }: { error: string }) {
  return <div className="error">Couldn't load data: {error}. Is the API server running (scripts\2_start_backend.bat)?</div>;
}
