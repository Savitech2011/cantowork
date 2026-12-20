"""Discover sources: Fast Research (a quick list of good web sources) and
Deep Research (several searches, pages read, a cited report written and
added as a source along with the pages).

Results are kept on the notebook (`nb["research"]`) so the panel survives
a reload; the student ticks what to import.
"""

from __future__ import annotations

import asyncio
import os
import re
from urllib.parse import urlparse

from core.notebook import llm
from core.notebook.store import _id, _now, notebooks
from utils.logger import get_logger

log = get_logger("notebook")


async def web_search(query: str, n: int = 8) -> list[dict]:
    """[{title, url, snippet, domain}] from Tavily → SearXNG → DuckDuckGo."""
    from skills import default_web_search as W
    import config
    import httpx
    out = []
    if getattr(config, "TAVILY_API_KEY", "") and W.TavilyClient:
        try:
            r = await asyncio.to_thread(W.TavilyClient(api_key=config.TAVILY_API_KEY).search, query=query,
                                        max_results=n, search_depth="basic")
            out = [{"title": x.get("title"), "url": x.get("url"), "snippet": x.get("content", "")} for x in r.get("results", [])]
        except Exception as e:
            log.info("[NOTEBOOK] Tavily search failed: %s", e)
    searx = os.environ.get("SEARXNG_URL", "").strip() or getattr(config, "SEARXNG_URL", "")
    if not out and searx:
        try:
            async with httpx.AsyncClient(timeout=12) as c:
                r = await c.get(searx, params={"q": query, "format": "json"})
                out = [{"title": x.get("title"), "url": x.get("url"), "snippet": x.get("content", "")}
                       for x in r.json().get("results", [])[:n]]
        except Exception as e:
            log.info("[NOTEBOOK] SearXNG failed: %s", e)
    if not out and W.DDGS is not None:
        def ddg():
            with W.DDGS() as d:
                try:
                    return list(d.text(query, max_results=n))
                except TypeError:
                    return list(d.text(keywords=query, max_results=n))
        try:
            rows = await asyncio.to_thread(ddg)
            out = [{"title": x.get("title"), "url": x.get("href") or x.get("link"), "snippet": x.get("body", "")} for x in rows]
        except Exception as e:
            log.info("[NOTEBOOK] DuckDuckGo failed: %s", e)
    seen, clean = set(), []
    for x in out:
        u = (x.get("url") or "").strip()
        if not u.startswith("http") or u in seen:
            continue
        seen.add(u)
        clean.append({"title": (x.get("title") or u)[:200], "url": u, "snippet": re.sub(r"\s+", " ", x.get("snippet") or "")[:400],
                      "domain": urlparse(u).netloc.replace("www.", "")})
    return clean


def start(nid: str, query: str, mode: str = "fast") -> dict:
    nb = notebooks.get(nid)
    query = query.strip()
    if len(query) < 2:
        raise ValueError("Type what you want to find sources about.")
    old = notebooks.tasks.get(f"{nid}:research")
    if old:
        old.cancel()
    r = {"id": _id("r"), "query": query, "mode": "deep" if mode == "deep" else "fast", "status": "running",
         "label": "Searching the web", "results": [], "report": "", "started": _now()}
    nb["research"] = r
    notebooks.save(nb)
    notebooks.emit({"type": "research", "nb": nid, "research": r})
    notebooks.run(nb, "research", _run(nb, r))
    return r


def _push(nb, r, **kw):
    r.update(kw)
    notebooks.emit({"type": "research", "nb": nb["id"], "research": r})


async def _run(nb: dict, r: dict):
    try:
        if r["mode"] == "fast":
            q2 = await _queries(r["query"], 2)
            batches = await asyncio.gather(*(web_search(q, 6) for q in q2))
            results = _merge(batches)[:10]
            if not results:
                raise RuntimeError("The web search didn't return anything. Try other words.")
            results = await _rank(r["query"], results)
            _push(nb, r, status="done", label="", results=results[:8])
        else:
            _push(nb, r, label="Planning the research")
            qs = await _queries(r["query"], 5)
            _push(nb, r, label=f"Searching {len(qs)} angles")
            batches = await asyncio.gather(*(web_search(q, 6) for q in qs))
            results = _merge(batches)[:16]
            if not results:
                raise RuntimeError("The web search didn't return anything. Try other words.")
            from core.notebook import sources as S
            _push(nb, r, label=f"Reading {min(len(results), 10)} pages", results=results)
            sem = asyncio.Semaphore(5)

            async def read(x):
                async with sem:
                    try:
                        d = await asyncio.wait_for(S.read_url(x["url"]), timeout=35)
                        x["text"] = S.clean_text(d["text"])[:9000]
                    except Exception:
                        x["text"] = ""
            await asyncio.gather(*(read(x) for x in results[:10]))
            read_ok = [x for x in results if x.get("text")]
            if not read_ok:
                raise RuntimeError("None of the pages could be read.")
            _push(nb, r, label="Writing the research report")
            ctx = "\n\n".join(f"[{k}] {x['title']} ({x['url']})\n{x['text'][:6000]}" for k, x in enumerate(read_ok, 1))
            report = await llm.complete([{"role": "user", "content": (
                f"Write a well-structured research report in Markdown answering: \"{r['query']}\".\n"
                "Use ONLY the numbered web sources below; cite them inline like [2]. Start with a one-paragraph "
                "overview, then sections with ## headings, key findings, disagreements/uncertainties, and a short "
                "'Further questions' list. End with a '## Sources' list mapping numbers to titles and URLs.\n\n" + ctx)}],
                max_tokens=5000, temperature=0.35, timeout=300)
            for x in results:
                x.pop("text", None)
            ranked = await _rank(r["query"], results)
            _push(nb, r, status="done", label="", results=ranked[:12], report=report)
    except asyncio.CancelledError:
        _push(nb, r, status="cancelled", label="")
    except Exception as e:
        _push(nb, r, status="error", label="", error=str(e)[:300])
    notebooks.save(nb)


def _merge(batches: list[list[dict]]) -> list[dict]:
    seen, out = set(), []
    for k in range(max((len(b) for b in batches), default=0)):        # interleave so every angle shows up
        for b in batches:
            if k < len(b) and b[k]["url"] not in seen:
                seen.add(b[k]["url"])
                out.append(b[k])
    return out


async def _queries(topic: str, n: int) -> list[str]:
    try:
        data = await llm.complete_json(
            f"Write {n} diverse web search queries to find the best study/research sources about: \"{topic}\". "
            f"Mix overview, authoritative (edu/gov/papers), and explainer angles. Return JSON: {{\"queries\": [..]}}",
            max_tokens=500, temperature=0.5,
            check=lambda d: "" if isinstance(d, dict) and d.get("queries") else "missing queries")
        qs = [str(q) for q in data["queries"] if str(q).strip()][:n]
        return ([topic] + [q for q in qs if q.lower() != topic.lower()])[:n]
    except Exception:
        return [topic, f"{topic} explained", f"{topic} overview pdf"][:n]


async def _rank(topic: str, results: list[dict]) -> list[dict]:
    """A one-line 'why this source' and a relevance order."""
    try:
        listing = "\n".join(f"{k}. {x['title']} — {x['domain']} — {x['snippet'][:200]}" for k, x in enumerate(results))
        data = await llm.complete_json(
            f"Topic: \"{topic}\". Rank these web results for a student researching it (best first, drop spam/irrelevant). "
            "For each kept result give a short reason (max 14 words) why it's useful.\n"
            f"{listing}\n\nReturn JSON: {{\"ranked\": [{{\"i\": <number>, \"why\": \"...\"}}]}}",
            max_tokens=1200, temperature=0.2,
            check=lambda d: "" if isinstance(d, dict) and isinstance(d.get("ranked"), list) else "missing ranked")
        out = []
        for row in data["ranked"]:
            try:
                x = results[int(row["i"])]
            except Exception:
                continue
            if x not in out:
                x["why"] = str(row.get("why") or "")[:140]
                out.append(x)
        return out or results
    except Exception:
        return results


def import_results(nid: str, urls: list[str], include_report: bool = True) -> list[dict]:
    nb = notebooks.get(nid)
    r = nb.get("research") or {}
    added = []
    if include_report and r.get("report"):
        # its [2, 3] web markers would clash with the chat's own citation numbers
        report = re.sub(r"\[(\d+(?:\s*[,–-]\s*\d+)*)\]", r"(web sources \1)", r["report"])
        added.append(notebooks.add_text(nid, report, title=f"Research report: {r['query']}"[:120], kind="report",
                                        origin="Deep Research"))
    for u in urls[:20]:
        try:
            added.append(notebooks.add_url(nid, u))
        except ValueError as e:
            if not added:
                raise
            log.info("[NOTEBOOK] import stopped: %s", e)
            break
    nb["research"] = None
    notebooks.save(nb)
    notebooks.emit({"type": "research", "nb": nid, "research": None})
    return added


def dismiss(nid: str):
    nb = notebooks.get(nid)
    t = notebooks.tasks.get(f"{nid}:research")
    if t:
        t.cancel()
    nb["research"] = None
    notebooks.save(nb)
