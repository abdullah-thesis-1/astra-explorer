// Turns an ASTRA tree (nested JSON) into display nodes and works out which nodes to highlight.
// The stored runs don't keep the exact evidence paths, so we reconstruct them from what was saved:
//  - string literals in the generated Python code (keys like "year - 2014", "passing - td")
//  - numbers in the final / textual answer, matched against leaf values.

export type TNode = {
  id: string; name: string; value?: string; depth: number; path: string[];
  children?: TNode[]; hidden?: number; hit?: "path" | "leaf"; leaves?: number;
};

const MAX_CHILDREN = 24;
const DEFAULT_DEPTH = 3;

export function normNum(s: string): string | null {
  const m = String(s).replace(/[,，\s]/g, "").replace(/%$/, "").match(/^-?\d+(\.\d+)?$/);
  if (!m) return null;
  const v = parseFloat(m[0]);
  return Number.isFinite(v) ? String(+v.toFixed(6)) : null;
}

export function extractNumbers(text: string | null | undefined): Set<string> {
  const out = new Set<string>();
  if (!text) return out;
  for (const m of String(text).matchAll(/-?\d[\d,]*(\.\d+)?/g)) {
    const n = normNum(m[0]);
    if (n !== null) out.add(n);
  }
  return out;
}

export function extractKeys(code: string | null | undefined): Set<string> {
  const out = new Set<string>();
  if (!code) return out;
  for (const m of code.matchAll(/["']([^"'\n]{1,120})["']/g)) out.add(m[1].trim().toLowerCase());
  return out;
}

let counter = 0;
function build(obj: any, name: string, depth: number, path: string[]): TNode {
  const id = `n${counter++}`;
  if (obj === null || typeof obj !== "object") {
    return { id, name, value: obj === null ? "" : String(obj), depth, path };
  }
  const entries: [string, any][] = Array.isArray(obj) ? obj.map((v, i) => [String(i), v]) : Object.entries(obj);
  const children = entries.map(([k, v]) => build(v, k, depth + 1, [...path, k]));
  const leaves = children.reduce((s, c) => s + (c.children ? c.leaves || 0 : 1), 0);
  return { id, name, depth, path, children, leaves };
}

export function toTree(tree: any): TNode {
  counter = 0;
  return build(tree, "ROOT", 0, []);
}

/** Marks evidence leaves and their ancestors. Returns the list of evidence leaves. */
export function markEvidence(root: TNode, code: string | null, answers: (string | null | undefined)[]): TNode[] {
  const keys = extractKeys(code);
  const nums = new Set<string>();
  answers.forEach((a) => extractNumbers(a).forEach((n) => nums.add(n)));
  // collect candidates with a score = how many names on the path (incl. the leaf) the code mentions
  const cands: { n: TNode; anc: TNode[]; score: number; byValue: boolean }[] = [];
  const walk = (n: TNode, ancestors: TNode[], keyHits: number) => {
    const kh = keyHits + (keys.has(n.name.toLowerCase().trim()) ? 1 : 0);
    if (!n.children) {
      const vnum = n.value !== undefined ? normNum(n.value) : null;
      const valueHit = (vnum !== null && nums.has(vnum)) ||
        (n.value !== undefined && answers.some((a) => a && String(a).trim() !== "" && String(a).trim() === n.value!.trim()));
      if ((valueHit && (kh > 0 || keys.size === 0)) || kh >= 2) cands.push({ n, anc: ancestors, score: kh, byValue: valueHit });
      return;
    }
    n.children.forEach((c) => walk(c, [...ancestors, n], kh));
  };
  walk(root, [], 0);
  const best = Math.max(0, ...cands.filter((c) => !c.byValue).map((c) => c.score));
  const keep = cands.filter((c) => c.byValue || c.score === best).sort((a, b) => b.score - a.score).slice(0, 40);
  const hits: TNode[] = [];
  keep.forEach(({ n, anc }) => { n.hit = "leaf"; hits.push(n); anc.forEach((a) => { if (!a.hit) a.hit = "path"; }); });
  return hits;
}

/** Copy of the tree reduced for drawing: expands highlighted paths, limits depth and children. */
export function prune(n: TNode, expanded: Set<string>, depthLimit = DEFAULT_DEPTH): TNode {
  if (!n.children) return n;
  const open = n.depth < depthLimit || n.hit || expanded.has(n.id);
  if (!open) return { ...n, children: undefined, hidden: n.children.length };
  let kids = n.children;
  const important = kids.filter((c) => c.hit);
  let hidden = 0;
  if (kids.length > MAX_CHILDREN) {
    const rest = kids.filter((c) => !c.hit).slice(0, Math.max(0, MAX_CHILDREN - important.length));
    hidden = kids.length - important.length - rest.length;
    kids = [...important, ...rest];
  }
  return { ...n, children: kids.map((c) => prune(c, expanded, depthLimit)), hidden };
}

export function leafLabel(n: TNode): string {
  const name = n.name.length > 28 ? n.name.slice(0, 27) + "…" : n.name;
  if (n.value === undefined) return name;
  const v = n.value.length > 18 ? n.value.slice(0, 17) + "…" : n.value;
  return `${name}: ${v}`;
}

/** Live runs record the real evidence paths: mark exactly those (names from the root down). */
export function markPaths(root: TNode, paths: string[][]): TNode[] {
  const hits: TNode[] = [];
  for (const p of paths || []) {
    let node: TNode | undefined = root;
    const chain: TNode[] = [];
    for (const name of p) {
      node = node?.children?.find((c) => c.name === String(name));
      if (!node) break;
      chain.push(node);
    }
    if (!node || !chain.length) continue;
    const last = chain[chain.length - 1];
    chain.slice(0, -1).forEach((a) => { if (!a.hit) a.hit = "path"; });
    root.hit = root.hit || "path";
    const leaves: TNode[] = [];
    const collect = (n: TNode) => { if (!n.children) leaves.push(n); else n.children.forEach(collect); };
    if (last.children && last.children.length <= 12) { last.hit = last.hit || "path"; collect(last); } else leaves.push(last);
    leaves.forEach((l) => { if (l.hit !== "leaf") { l.hit = "leaf"; hits.push(l); } });
  }
  return hits.slice(0, 60);
}

/** Live mode: the textual step returns every path it explored. Keep only the paths that lead to a leaf
 *  holding the answer, and light only those leaves. Falls back to all paths (e.g. totals or averages,
 *  where no single cell equals the answer). */
export function focusPaths(root: TNode, paths: string[][], answers: (string | null | undefined)[]): TNode[] {
  const nums = new Set<string>();
  answers.forEach((a) => extractNumbers(a).forEach((n) => nums.add(n)));
  const texts = answers.filter((a) => a && String(a).trim()).map((a) => String(a).trim().toLowerCase());
  const matches = (l: TNode) => {
    if (l.value === undefined) return texts.includes(l.name.trim().toLowerCase());
    const v = normNum(l.value);
    return (v !== null && nums.has(v)) || texts.includes(l.value.trim().toLowerCase());
  };
  const leavesUnder = (p: string[]): TNode[] => {
    let node: TNode | undefined = root;
    for (const name of p) { node = node?.children?.find((c) => c.name === String(name)); if (!node) return []; }
    const out: TNode[] = [];
    const walk = (n: TNode) => { if (!n.children) out.push(n); else n.children.forEach(walk); };
    walk(node!);
    return out;
  };
  const good = (paths || []).filter((p) => leavesUnder(p).some(matches));
  if (!good.length) return markPaths(root, paths);
  const hits = markPaths(root, good);
  const keep = hits.filter(matches);
  hits.filter((h) => !matches(h)).forEach((h) => { h.hit = undefined; });
  return keep.length ? keep : hits;
}
