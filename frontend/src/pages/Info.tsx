// Method, About, Journey, Team and Status pages.
import { Run, useApi } from "../api";

export function Method() {
  const stages = [
    ["01", "Read headers", "HIN finds the header cells; HID works out how they nest."],
    ["02", "Build the tree", "Adaptive mode: DSP for normal tables, SRE for merged cells, PSS (code) for huge ones."],
    ["03", "Check and refine", "Coverage ≥ 0.80 and structure ≥ 0.70, otherwise rebuild (up to 3 tries)."],
    ["04", "Reason twice", "Textual: read the tree. Symbolic: write Python over it."],
    ["05", "Select", "If the two answers differ, Qwen3-8B picks one."],
  ];
  return (
    <div className="page" style={{ display: "flex", flexDirection: "column", gap: 22 }}>
      <div><div className="label ok">How ASTRA works</div><h1 style={{ fontSize: 32, marginTop: 6 }}>From a messy table to a checked answer, in five stages</h1></div>
      <div className="row" style={{ alignItems: "stretch", flexWrap: "wrap" }}>
        {stages.map(([n, t, d], i) => (
          <div key={n} className="panel" style={{ flex: "1 1 200px", background: i === 3 ? "var(--blue-bg)" : i === 4 ? "var(--teal-bg)" : "var(--card)", borderColor: i === 3 ? "var(--blue)" : i === 4 ? "var(--teal)" : "var(--line2)" }}>
            <div className="faint" style={{ fontSize: 11 }}>{n}</div><h3 style={{ fontSize: 18, margin: "6px 0" }}>{t}</h3><div style={{ fontSize: 13, color: "var(--text2)", lineHeight: 1.6 }}>{d}</div>
          </div>
        ))}
      </div>
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(300px, 100%), 1fr))" }}>
        <section className="panel"><b>Root → leaf</b><p style={{ fontSize: 13, color: "var(--text2)", lineHeight: 1.6 }}>For lookups. Start at the root and follow the branches named in the question, guided by the 5 most similar paths.</p>
          <pre className="code card">{"ROOT\n└─ year - 2014\n   └─ buf › passing\n      └─ yds : 838"}</pre><div className="muted" style={{ fontSize: 12, marginTop: 8 }}>Best for: lookup, hierarchical lookup</div></section>
        <section className="panel"><b>Leaf → root</b><p style={{ fontSize: 13, color: "var(--text2)", lineHeight: 1.6 }}>For aggregation. Rank all leaves by similarity (top 50), keep the useful ones, then climb up to add context.</p>
          <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>{["td 5", "td 3"].map((x) => <span key={x} className="chip teal">{x}</span>)}{["yds 838", "td 11", "att 131"].map((x) => <span key={x} className="chip">{x}</span>)}</div>
          <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>Best for: sum, count, max/min, lists</div></section>
        <section className="panel"><b>Symbolic + selector</b><p style={{ fontSize: 13, color: "var(--text2)", lineHeight: 1.6 }}>The model sees the tree’s skeleton and writes code. It runs in a sandbox and retries up to 3 times on error. If the answers differ, the selector decides.</p>
          <pre className="code card">{'sum(tree[y]["team - buf"]["passing"]\n    ["passing - td"] for y in yrs)'}</pre><div className="muted" style={{ fontSize: 12, marginTop: 8 }}>Best for: arithmetic, percentages, multi-step</div></section>
      </div>
    </div>
  );
}

export function About() {
  return (
    <div className="m-stack page" style={{ display: "grid", gridTemplateColumns: "minmax(0,1.5fr) minmax(0,1fr)", gap: 28, maxWidth: 1300 }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <div className="label ok">MS thesis · 2026</div>
        <h1 style={{ fontSize: 32, lineHeight: 1.2 }}>Reproducing ASTRA: adaptive tree reasoning for complex table question answering</h1>
        <div className="muted">Abdullah Shaikh · Supervisor: Dr. Muhammad Rafi · Co-supervisor: Mr. Saif ur Rehman · Department of AI &amp; DS, FAST NUCES Karachi</div>
        <p style={{ fontSize: 15, lineHeight: 1.75, color: "#c9d0dc", margin: 0 }}>
          This thesis reproduces ASTRA, a method that converts complex tables into trees and answers questions with both textual and symbolic reasoning. Using the paper’s own model, two of three benchmarks reproduce within three points, while HiTab remains twelve points short. Paired statistical tests show that ASTRA’s advantage over a well-prompted direct baseline is much smaller than reported, and two new benchmarks show where the approach does not generalise.
        </p>
        <div className="grid" style={{ gridTemplateColumns: "1fr 1fr" }}>
          {[["Reproduction", "Full pipeline on 3 paper datasets with DeepSeek-V3 and GPT-5 as judge."], ["Bug fixes", "A released-code bug (PSS never ran) and two textual-reasoning bugs."],
            ["Critical evaluation", "Bootstrap CIs, paired tests, judge agreement, ablations, size analysis."], ["Extension", "RealHiTBench and multi-table MMQA, plus this interactive explorer."]].map(([t, d]) => (
            <div key={t} className="card" style={{ fontSize: 13, lineHeight: 1.6 }}><b className="ok">{t}</b><br />{d}</div>
          ))}
        </div>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <section className="panel"><b>Links</b>
          <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 12, fontSize: 13 }}>
            <a className="card" href="https://github.com/zjukg/ASTRA" target="_blank" rel="noreferrer">Original ASTRA code (zjukg/ASTRA) ↗</a>
            <a className="card" href="#/results">Results of this reproduction</a>
            <a className="card" href="#/team">The team</a>
          </div></section>
        <section className="panel"><b>Datasets used</b><div className="muted" style={{ fontSize: 13, lineHeight: 1.8, marginTop: 8 }}>HiTab · AIT-QA · SSTQA (paper) · RealHiTBench · MMQA (extension)</div></section>
      </div>
    </div>
  );
}

const TEAM = [
  { photo: "/team/abdullah-shaikh.jpg", role: "Researcher · Author", name: "Abdullah Shaikh", title: "MS Computer Science scholar · Roll no. 25K-7826 · FAST NUCES Karachi",
    bio: "Reproduced ASTRA end to end: re-implemented missing parts, found and fixed bugs, ran the paper model and two new benchmarks, and built this explorer.",
    tags: ["Natural language processing", "Table QA", "LLM evaluation"], links: [] as [string, string][], accent: true },
  { photo: "/team/muhammad-rafi.jpg", role: "Supervisor", name: "Dr. Muhammad Rafi", title: "Professor & Head, Department of AI & DS · FAST NUCES Karachi",
    bio: "Member, IEEE. PhD in Computer Science (2017), with over ten years of software development and industry consulting. He has judged IEEEXtreme and reviews for international journals.",
    tags: ["Machine learning", "Information retrieval", "Text/data mining", "NLP"], links: [["University profile", "https://khi.nu.edu.pk/personnel/dr-muhammad-rafi-phd/"]] as [string, string][] },
  { photo: "/team/saif-ur-rehman.jpg", role: "Co-supervisor", name: "Mr. Saif ur Rehman", title: "Lecturer, Department of AI & DS · FAST NUCES Karachi",
    bio: "Lecturer in the Department of Artificial Intelligence and Data Science at FAST NUCES Karachi.",
    tags: ["Artificial intelligence", "Data science"], links: [["University profile", "https://khi.nu.edu.pk/personnel/mr-saif-ur-rehman/"]] as [string, string][] },
];

export function Team() {
  return (
    <div className="page" style={{ display: "flex", flexDirection: "column", gap: 22, maxWidth: 1400 }}>
      <div style={{ textAlign: "center" }}>
        <div className="label ok">The team</div>
        <h1 style={{ fontSize: 36, margin: "8px 0 6px" }}>The people behind this thesis</h1>
        <div className="muted">FAST NUCES Karachi · Department of Artificial Intelligence &amp; Data Science · MS Computer Science, 2026</div>
      </div>
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(300px, 100%), 1fr))", gap: 20 }}>
        {TEAM.map((m) => (
          <article key={m.name} className="panel" style={{ padding: 24, display: "flex", flexDirection: "column", alignItems: "center", gap: 12, textAlign: "center", borderColor: m.accent ? "var(--teal)" : "var(--line)" }}>
            <img src={m.photo} alt={m.name} width={150} height={150} style={{ borderRadius: "50%", objectFit: "cover", border: `3px solid ${m.accent ? "var(--teal)" : "var(--blue)"}` }} />
            <span className={"chip " + (m.accent ? "teal" : "blue")}>{m.role}</span>
            <h2 style={{ fontSize: 24 }}>{m.name}</h2>
            <div className="muted" style={{ fontSize: 13 }}>{m.title}</div>
            <p style={{ margin: 0, fontSize: 13, lineHeight: 1.7, color: "var(--text2)" }}>{m.bio}</p>
            <div className="row" style={{ flexWrap: "wrap", justifyContent: "center", gap: 6 }}>{m.tags.map((t) => <span key={t} className="chip" style={{ fontSize: 11 }}>{t}</span>)}</div>
            <div className="row" style={{ marginTop: "auto", gap: 8 }}>{m.links.map(([l, u]) => <a key={u} className="btn small" style={{ display: "inline-flex", alignItems: "center" }} href={u} target="_blank" rel="noreferrer">{l} ↗</a>)}</div>
          </article>
        ))}
      </div>
      <div className="card" style={{ fontSize: 13, color: "var(--text2)" }}><b style={{ color: "var(--text)" }}>Acknowledgements · </b>The ASTRA authors (Guo et al.) for releasing their code, and the creators of HiTab, AIT-QA, SSTQA, RealHiTBench and MMQA.</div>
    </div>
  );
}

export function Journey() {
  const steps: [string, string, string, string][] = [
    ["ok", "Setup and missing parts", "week 1", "Environment, 5 datasets, runner, judge and selector scripts added to the released code."],
    ["warn", "Bug in the released code", "", "Literal braces in the PSS prompt crashed every call, so the code-based tree mode could never run. Fixed."],
    ["ok", "Full runs with DeepSeek V4.1", "", "All 5 datasets, two runs each to measure run-to-run variation (about ±1 point)."],
    ["ok", "Paper’s judge: GPT-5", "", "Re-judged everything with GPT-5; agreement with the DeepSeek judge 90–100%."],
    ["ok", "Paper’s model: DeepSeek-V3", "Nov 24–25", "Re-ran the three paper datasets with our code and with the authors’ own QA code."],
    ["warn", "Two textual-reasoning bugs found", "Nov 24", "Router misread “Strategy: B”; early stopping after every row. SSTQA textual 45.3 → 61.9."],
    ["ok", "Statistics, ablations, size analysis", "Nov 25–26", "Bootstrap CIs, paired tests vs direct prompting, 8 ablations, Figure 7."],
    ["now", "Explorer app and thesis writing", "in progress", "This website, slides and the thesis chapters."],
  ];
  return (
    <div className="m-stack page" style={{ display: "grid", gridTemplateColumns: "minmax(0,1.6fr) minmax(0,1fr)", gap: 28, maxWidth: 1400 }}>
      <div>
        <div className="label ok">Reproduction journey</div>
        <h1 style={{ fontSize: 28, margin: "6px 0 18px" }}>From released code to verified findings</h1>
        <div style={{ position: "relative", paddingLeft: 34, display: "flex", flexDirection: "column", gap: 16 }}>
          <div style={{ position: "absolute", left: 11, top: 6, bottom: 6, width: 2, background: "var(--line)" }} />
          {steps.map(([k, t, when, d]) => (
            <div key={t} style={{ position: "relative" }}>
              <span style={{ position: "absolute", left: -32, top: 2, width: 20, height: 20, borderRadius: "50%", fontSize: 11, display: "flex", alignItems: "center", justifyContent: "center",
                background: k === "ok" ? "var(--teal)" : k === "warn" ? "var(--amber)" : "var(--blue-bg)", border: k === "now" ? "2px solid var(--blue)" : 0, color: "#04201d" }}>{k === "ok" ? "✓" : k === "warn" ? "!" : ""}</span>
              <b>{t}</b> {when && <span className="muted" style={{ fontSize: 12 }}>· {when}</span>}
              <div style={{ fontSize: 13, color: "var(--text2)", marginTop: 2 }}>{d}</div>
            </div>
          ))}
        </div>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <section className="panel"><b>Final verdict</b>
          {[["AIT-QA", "reproduced (−1.5)", true], ["SSTQA", "reproduced (−2.8)", true], ["HiTab", "not reproduced (−11.9)", false]].map(([d, v, ok]) => (
            <div key={d as string} className="row" style={{ justifyContent: "space-between", marginTop: 10, padding: "10px 12px", borderRadius: 10, background: ok ? "var(--teal-bg)" : "var(--red-bg)" }}><span>{d}</span><b className={ok ? "ok" : "bad"}>{v}</b></div>
          ))}</section>
        <section className="panel"><b>Lessons learned</b>
          <ul style={{ margin: "10px 0 0", paddingLeft: 18, fontSize: 13, lineHeight: 1.75, color: "var(--text2)" }}>
            <li>Small parsing details change results by 15+ points.</li>
            <li>Released code can differ from the code behind the paper.</li>
            <li>A well-formatted direct prompt is a much stronger baseline than reported.</li>
            <li>Hosted open models get retired (Qwen3-8B left OpenRouter in Nov 2026).</li>
            <li>Save every run: resumable runs saved days of work and money.</li>
          </ul></section>
      </div>
    </div>
  );
}

export function Status() {
  const h = useApi<any>("/api/health");
  const runs = useApi<Run[]>("/api/runs");
  return (
    <div className="page" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="row"><h1 style={{ fontSize: 26, marginRight: "auto" }}>System status</h1>
        <span className={"chip " + (h.data ? "teal" : "red")}>{h.data ? "● All systems operational" : h.error ? "● API unreachable" : "checking…"}</span></div>
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(200px, 100%), 1fr))" }}>
        <div className="card"><div className="faint" style={{ fontSize: 11 }}>Questions in database</div><div className="kpi">{h.data?.questions?.toLocaleString() ?? "…"}</div></div>
        <div className="card"><div className="faint" style={{ fontSize: 11 }}>Experiment runs</div><div className="kpi">{h.data?.runs ?? "…"}</div></div>
        <div className="card"><div className="faint" style={{ fontSize: 11 }}>Stored trees</div><div className="kpi">{h.data?.trees?.toLocaleString() ?? "…"}</div></div>
        <div className="card"><div className="faint" style={{ fontSize: 11 }}>Data exported</div><div className="kpi" style={{ fontSize: 18 }}>{h.data?.exported_at ?? "…"}</div></div>
      </div>
      <section className="panel" style={{ padding: 0, overflow: "auto" }}>
        <table className="dtable"><thead><tr><th>RUN</th><th>DATASET</th><th>METHOD</th><th>MODEL</th><th>N</th><th>JUDGE</th><th>MAIN</th></tr></thead>
          <tbody>{(runs.data || []).map((r) => <tr key={r.tag}><td className="mono" style={{ fontSize: 12 }}>{r.tag}</td><td>{r.dataset}</td><td>{r.method}</td><td>{r.model_short}</td><td>{r.n}</td><td>{r.judge}</td><td>{r.is_main ? "⭐" : ""}</td></tr>)}</tbody></table>
      </section>
    </div>
  );
}
