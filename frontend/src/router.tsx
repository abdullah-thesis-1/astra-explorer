// Tiny hash router (#/ask/hitab-412?run=...) so links can be shared and the site works on any static host.
import { useEffect, useState } from "react";

export type Route = { path: string; parts: string[]; query: URLSearchParams };

function parse(): Route {
  const h = window.location.hash.replace(/^#/, "") || "/";
  const [p, q = ""] = h.split("?");
  const parts = p.split("/").filter(Boolean).map(decodeURIComponent);
  return { path: "/" + parts.join("/"), parts, query: new URLSearchParams(q) };
}

export function useRoute(): Route {
  const [r, setR] = useState<Route>(parse());
  useEffect(() => {
    const on = () => { setR(parse()); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return r;
}

export const go = (to: string) => { window.location.hash = to; };
