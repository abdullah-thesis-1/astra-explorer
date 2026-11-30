// Zoomable tree with highlighted evidence path. Two layouts: hierarchy (left→right) and radial.
import * as d3 from "d3";
import { useEffect, useMemo, useRef, useState } from "react";
import { leafLabel, prune, TNode } from "../evidence";

type Props = { root: TNode; mode: "hierarchy" | "radial"; reveal: boolean; dim?: boolean };

export default function TreeView({ root, mode, reveal, dim }: Props) {
  const svgRef = useRef<SVGSVGElement>(null);
  const gRef = useRef<SVGGElement>(null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [tip, setTip] = useState<{ x: number; y: number; n: TNode } | null>(null);
  const zoomRef = useRef<d3.ZoomBehavior<SVGSVGElement, unknown>>();

  const shown = useMemo(() => prune(root, expanded), [root, expanded]);

  const layout = useMemo(() => {
    const h = d3.hierarchy<TNode>(shown, (d) => d.children);
    if (mode === "hierarchy") {
      d3.tree<TNode>().nodeSize([30, 175])(h);
      return { nodes: h.descendants(), links: h.links(), radial: false };
    }
    const count = h.leaves().length;
    const radius = Math.max(160, Math.min(900, count * 9));
    d3.tree<TNode>().size([2 * Math.PI, radius]).separation((a, b) => (a.parent === b.parent ? 1 : 2) / a.depth)(h);
    return { nodes: h.descendants(), links: h.links(), radial: true };
  }, [shown, mode]);

  const pos = (d: d3.HierarchyNode<TNode>) => {
    const p = d as d3.HierarchyPointNode<TNode>;
    if (!layout.radial) return [p.y, p.x];
    const a = p.x - Math.PI / 2;
    return [p.y * Math.cos(a), p.y * Math.sin(a)];
  };

  // zoom + fit
  useEffect(() => {
    const svg = d3.select(svgRef.current!);
    const g = d3.select(gRef.current!);
    const zoom = d3.zoom<SVGSVGElement, unknown>().scaleExtent([0.1, 3]).on("zoom", (e) => g.attr("transform", e.transform));
    zoomRef.current = zoom;
    svg.call(zoom as any).on("dblclick.zoom", null);
    fit();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layout]);

  function fit() {
    const svg = svgRef.current, g = gRef.current;
    if (!svg || !g || !zoomRef.current) return;
    const box = g.getBBox();
    const w = svg.clientWidth || 600, h = svg.clientHeight || 400;
    if (!box.width || !box.height) return;
    const k = Math.max(0.55, Math.min(1.2, 0.92 * Math.min(w / box.width, h / box.height)));
    const t = d3.zoomIdentity.translate(w / 2 - k * (box.x + box.width / 2), h / 2 - k * (box.y + box.height / 2)).scale(k);
    d3.select(svg).transition().duration(400).call(zoomRef.current.transform as any, t);
  }

  const toggle = (n: TNode) => {
    if (!n.children && !n.hidden) return;
    setExpanded((s) => { const c = new Set(s); c.has(n.id) ? c.delete(n.id) : c.add(n.id); return c; });
  };

  const color = (n: TNode) => {
    if (reveal && n.hit === "leaf") return { fill: "#0b3b36", stroke: "#14b8a6", text: "#99f6e4" };
    if (reveal && n.hit === "path") return { fill: "#10284a", stroke: "#3b9bff", text: "#cfe6ff" };
    if (n.depth === 0) return { fill: "#162033", stroke: "#3b4a66", text: "#e6eaf2" };
    return { fill: "#111827", stroke: "#243049", text: n.value !== undefined ? "#8a94a8" : "#b6bfd0" };
  };

  return (
    <div className="tree-wrap" style={{ opacity: dim ? 0.15 : 1, transition: "opacity .4s" }}>
      <svg ref={svgRef} role="img" aria-label="Tree of the table with the reasoning path highlighted">
        <g ref={gRef}>
          {layout.links.map((l, i) => {
            const [x1, y1] = pos(l.source), [x2, y2] = pos(l.target);
            const on = reveal && l.target.data.hit;
            const mx = (x1 + x2) / 2;
            const d = layout.radial ? `M${x1},${y1}L${x2},${y2}` : `M${x1},${y1}C${mx},${y1} ${mx},${y2} ${x2},${y2}`;
            return <path key={i} d={d} fill="none" stroke={on ? (l.target.data.hit === "leaf" ? "#14b8a6" : "#3b9bff") : "#243049"}
              strokeWidth={on ? 2.6 : 1.2} style={{ transition: "stroke .4s" }} />;
          })}
          {layout.nodes.map((d) => {
            const n = d.data, [x, y] = pos(d), c = color(n);
            const label = leafLabel(n) + (n.hidden ? `  (+${n.hidden})` : "");
            const w = Math.min(170, Math.max(44, label.length * 6.4 + 16));
            return (
              <g key={n.id} transform={`translate(${x},${y})`} style={{ cursor: n.children || n.hidden ? "pointer" : "default" }}
                onClick={() => toggle(n)}
                onMouseEnter={(e) => setTip({ x: e.nativeEvent.offsetX, y: e.nativeEvent.offsetY, n })}
                onMouseLeave={() => setTip(null)}>
                {layout.radial ? (
                  <>
                    <circle r={n.hit && reveal ? 7 : 5} fill={c.fill} stroke={c.stroke} strokeWidth={1.5} />
                    {(n.hit && reveal) || d.depth <= 1 ? <text x={9} y={4} fontSize={11} fill={c.text}>{label}</text> : null}
                  </>
                ) : (
                  <>
                    <rect x={-w / 2} y={-11} width={w} height={22} rx={7} fill={c.fill} stroke={c.stroke} style={{ transition: "all .4s" }} />
                    <text textAnchor="middle" y={4} fontSize={11} fill={c.text}>{label}</text>
                  </>
                )}
              </g>
            );
          })}
        </g>
      </svg>
      <div className="tree-tools">
        <button className="btn small" onClick={fit}>Fit</button>
        <button className="btn small" onClick={() => setExpanded(new Set())}>Collapse</button>
      </div>
      {tip && (
        <div className="tooltip" style={{ left: Math.min(tip.x + 12, 9999), top: tip.y + 12 }}>
          <div className="mono" style={{ fontSize: 11, color: "var(--muted)" }}>{["ROOT", ...tip.n.path].join(" › ")}</div>
          {tip.n.value !== undefined && <div style={{ marginTop: 4 }}>value: <b>{tip.n.value}</b></div>}
          {tip.n.children && <div style={{ marginTop: 4 }}>{tip.n.children.length} children · {tip.n.leaves} leaves</div>}
          {tip.n.hidden ? <div className="ok" style={{ marginTop: 4 }}>click to expand {tip.n.hidden} hidden</div> : null}
        </div>
      )}
    </div>
  );
}
