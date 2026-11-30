import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import { useRoute } from "./router";
import Ask from "./pages/Ask";
import Explorer from "./pages/Explorer";
import Results from "./pages/Results";
import Live from "./pages/Live";
import { Datasets, Home, QueryTypes, Soon } from "./pages/Simple";
import { Analysis, Compare, Errors } from "./pages/Analysis";
import { About, Journey, Method, Status, Team } from "./pages/Info";

const NAV: [string, string][] = [
  ["/", "Home"], ["/live", "Ask live"], ["/ask", "Replay"], ["/explorer", "Explorer"], ["/query-types", "Query types"], ["/results", "Results"],
  ["/analysis", "Analysis"], ["/compare", "Compare"], ["/errors", "Errors"], ["/method", "Method"], ["/datasets", "Datasets"],
  ["/journey", "Journey"], ["/about", "About"], ["/team", "Team"],
];

function App() {
  const route = useRoute();
  const [menu, setMenu] = useState(false); // mobile menu
  useEffect(() => { setMenu(false); window.scrollTo(0, 0); }, [route]);
  const top = "/" + (route.parts[0] || "");
  let page;
  switch (top) {
    case "/": page = <Home />; break;
    case "/ask": page = <Ask uid={route.parts[1]} run={route.query.get("run") || undefined} />; break;
    case "/live": page = <Live />; break;
    case "/explorer": page = <Explorer />; break;
    case "/results": page = <Results />; break;
    case "/datasets": page = <Datasets />; break;
    case "/query-types": page = <QueryTypes />; break;
    case "/analysis": page = <Analysis />; break;
    case "/compare": page = <Compare />; break;
    case "/errors": page = <Errors />; break;
    case "/method": page = <Method />; break;
    case "/about": page = <About />; break;
    case "/team": page = <Team />; break;
    case "/journey": page = <Journey />; break;
    case "/status": page = <Status />; break;
    default: page = <Soon title={NAV.find(([p]) => p === top)?.[1] || "Not found"} />;
  }
  return (
    <>
      <header className="topbar">
        <a className="brand" href="#/"><span className="logo">A</span>ASTRA Explorer</a>
        <button className="menu-btn" aria-label="Menu" aria-expanded={menu} onClick={() => setMenu(!menu)}>{menu ? "✕" : "☰"}</button>
        <nav className={"nav" + (menu ? " open" : "")}>
          {NAV.map(([p, l]) => <a key={p} href={"#" + p} className={top === p ? "on" : ""}>{l}</a>)}
        </nav>
      </header>
      {page}
      <footer className="row" style={{ justifyContent: "space-between", padding: "16px 24px", borderTop: "1px solid var(--line)", marginTop: 30, fontSize: 12, color: "var(--faint)", flexWrap: "wrap" }}>
        <span>Abdullah Shaikh · MS thesis, FAST NUCES Karachi · built on the open-source ASTRA code</span>
        <span><a href="#/status">System status</a> · <a href="#/team">Team</a> · <a href="https://github.com/zjukg/ASTRA" target="_blank" rel="noreferrer">ASTRA code</a></span>
      </footer>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
