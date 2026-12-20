"""
CantoWork Agent — Default Web Search Skill
Enhanced background web search using Tavily, Exa, Firecrawl, SearXNG, and DuckDuckGo.
"""

import asyncio
import os
import httpx
import importlib.util as _ilu

def BeautifulSoup(*a, **k):        # bs4 loads on first use (start-up time)
    from bs4 import BeautifulSoup as _BS
    return _BS(*a, **k)
if _ilu.find_spec("bs4") is None:
    BeautifulSoup = None  # noqa: F811

try:
    from ddgs import DDGS
except ImportError:
    try:
        from duckduckgo_search import DDGS
    except ImportError:
        DDGS = None

try:
    from tavily import TavilyClient
except ImportError:
    TavilyClient = None

# firecrawl takes ~1 s to import, so it loads the first time a page is scraped

from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger
import config

log = get_logger(__name__)

# Signals that a query genuinely deserves the paid Exa deep-research path.
# Simple lookups must NOT burn Exa credits — they stay on Tavily.
DEEP_RESEARCH_SIGNALS = (
    "research", "investigate", "investigation", "deep dive", "deep-dive",
    "analysis", "analyse", "analyze", "comparison", "compare",
    "report", "dossier", "whitepaper", "case study", "due diligence",
    "market", "competitor", "strategy", "thorough", "comprehensive",
    "state of the art", "survey", "implications", "pros and cons",
    "in depth", "in-depth", "detailed", "findings",
)

class DefaultWebSearchSkill(BaseSkill):
    """
    Fast, background "Super Search" skill.
    Uses a tiered approach: Tavily -> SearXNG -> DuckDuckGo.
    Uses Firecrawl for high-quality page scraping.
    """

    def __init__(self):
        self.tavily = TavilyClient(api_key=config.TAVILY_API_KEY) if config.TAVILY_API_KEY else None
        self._firecrawl = False             # not made yet; see the `firecrawl` property

    @property
    def firecrawl(self):
        """The Firecrawl client, made the first time a page is scraped."""
        if self._firecrawl is False:
            self._firecrawl = None
            if config.FIRECRAWL_API_KEY:
                try:
                    from firecrawl import FirecrawlApp
                    self._firecrawl = FirecrawlApp(api_key=config.FIRECRAWL_API_KEY)
                except Exception as e:
                    log.warning(f"Firecrawl unavailable: {e}")
        return self._firecrawl

    @property
    def name(self) -> str:
        return "default_web_search"

    @property
    def description(self) -> str:
        return ("Highly efficient background web search, deep research and content extraction. "
                "This is your PRIMARY tool for all information gathering, live scores, real-time "
                "news, fact-checking and deep investigations. It is extremely fast and reliable.")

    def get_tool_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": "Background 'Super Search' (no browser window): retrieves high-quality facts, live scores, current events, deep-scraped content and full deep-research dossiers. Use this for ALL research and page reading: 'search' to find pages, then 'visit' with a URL to read that page in full (use it instead of opening a browser to read an article), 'research' for deep multi-source reports. Use it first for any question. (Finding potential clients/leads for the user's business is the prospector tool's job; import any leads you find here into prospector.)",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["search", "visit", "research"],
                            "description": "'search' for curated snippets/links (fast), 'visit' for deep markdown extraction of one page, 'research' ONLY for important, polished deliverables that truly need thorough multi-source deep research (reports, market/competitor analysis, technical deep-dives) — never for simple lookups.",
                        },
                        "query": {
                            "type": "string",
                            "description": "The search query or URL to visit.",
                        },
                        "num_results": {
                            "type": "integer",
                            "description": "Number of results (default 5).",
                            "default": 5
                        },
                        "search_depth": {
                            "type": "string",
                            "enum": ["basic", "advanced"],
                            "description": "Tavily search depth (basic is faster, advanced is more thorough).",
                            "default": "basic"
                        }
                    },
                    "required": ["action", "query"],
                },
            },
        }

    async def execute(self, progress_callback=None, **kwargs) -> SkillResult:
        action_raw = kwargs.get("action")
        action = (action_raw if action_raw is not None else "search").lower()
        query = kwargs.get("query") or kwargs.get("url") or kwargs.get("q") or ""
        num_results = kwargs.get("num_results") or 5
        search_depth = kwargs.get("search_depth") or "basic"

        if not query:
            return SkillResult(success=False, data="", error="Query or URL is required for web search.")

        try:
            if action in ("search", "find", "query"):
                return await self._search(query, int(num_results), search_depth, progress_callback)
            elif action in ("visit", "scrape", "open"):
                return await self._visit(query, progress_callback)
            elif action in ("research", "deep", "deep_research"):
                return await self._deep_research(query, int(num_results), progress_callback)
            else:
                # Default to search if action unrecognized
                return await self._search(query, int(num_results), search_depth, progress_callback)
        except Exception as e:
            log.error(f"Super Search error: {e}")
            return SkillResult(success=False, data="", error=str(e))

    def _live_tavily(self):
        """A key added or removed in Settings → Set up counts at once, no restart."""
        key = os.environ.get("TAVILY_API_KEY", "").strip()
        if key != getattr(self, "_tavily_key", config.TAVILY_API_KEY or ""):
            self._tavily_key = key
            try:
                self.tavily = TavilyClient(api_key=key) if key and TavilyClient else None
            except Exception:
                self.tavily = None
        return self.tavily

    async def _search(self, query: str, num_results: int, search_depth: str, progress_callback=None) -> SkillResult:
        self._live_tavily()
        # 1. Try Tavily (Primary)
        if self.tavily:
            if progress_callback: await progress_callback(f"Performing AI-optimized search via Tavily: {query}")
            try:
                # Tavily search is synchronous in the SDK, so we run in thread
                response = await asyncio.to_thread(
                    self.tavily.search, 
                    query=query, 
                    search_depth=search_depth, 
                    max_results=num_results
                )
                
                if response and response.get('results'):
                    formatted = []
                    for i, r in enumerate(response['results']):
                        formatted.append(f"{i+1}. {r.get('title')}\nLink: {r.get('url')}\nContent: {r.get('content')}\n")
                    return SkillResult(success=True, data="### Tavily Search Results\n\n" + "\n".join(formatted))
            except Exception as e:
                log.warning(f"Tavily search failed, falling back: {e}")

        # 2. Try SearXNG (Secondary)
        searx = os.environ.get("SEARXNG_URL", "").strip() or config.SEARXNG_URL
        if searx:
            if progress_callback: await progress_callback(f"Falling back to SearXNG: {query}")
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    params = {"q": query, "format": "json", "number_of_results": num_results}
                    resp = await client.get(searx, params=params)
                    resp.raise_for_status()
                    data = resp.json()
                    results = data.get('results', [])
                    if results:
                        formatted = []
                        for i, r in enumerate(results[:num_results]):
                            formatted.append(f"{i+1}. {r.get('title')}\nLink: {r.get('url')}\nSnippet: {r.get('content')}\n")
                        return SkillResult(success=True, data="### SearXNG Search Results\n\n" + "\n".join(formatted))
            except Exception as e:
                log.warning(f"SearXNG failed, falling back: {e}")

        # 3. Final Fallback: DuckDuckGo
        if progress_callback: await progress_callback(f"Final fallback to DuckDuckGo: {query}")
        if DDGS is None:
            return SkillResult(success=False, data="", error="No search libraries (Tavily, SearXNG, DuckDuckGo) are available in the environment.")
        try:
            results = []
            try:
                with DDGS() as ddgs:
                    results = list(ddgs.text(query, max_results=num_results))
            except TypeError:
                # only the old duckduckgo_search API wants `keywords=`; other errors must surface as themselves
                with DDGS() as ddgs:
                    results = list(ddgs.text(keywords=query, max_results=num_results))

            if results:
                formatted = [f"{i+1}. {r.get('title')}\nLink: {r.get('href') or r.get('link')}\nSnippet: {r.get('body') or r.get('snippet')}\n" for i, r in enumerate(results)]
                return SkillResult(success=True, data="### DuckDuckGo Search Results\n\n" + "\n".join(formatted))
            return SkillResult(success=False, data="", error="DuckDuckGo returned no results.")
        except Exception as e:
            return SkillResult(success=False, data="", error=f"All search providers failed. Last error: {str(e)}")

    async def _visit(self, url: str, progress_callback=None) -> SkillResult:
        if not url.startswith("http"): url = "https://" + url

        # 1. Try Firecrawl (Deep Scrape)
        if self.firecrawl:
            if progress_callback: await progress_callback(f"Deep scraping via Firecrawl: {url}")
            try:
                # Firecrawl SDK is synchronous, run in thread
                scrape_result = await asyncio.to_thread(self.firecrawl.scrape, url)
                markdown_content = getattr(scrape_result, 'markdown', None)
                if scrape_result and markdown_content:
                    return SkillResult(success=True, data=f"### Firecrawl Markdown Content ({url})\n\n{markdown_content[:8000]}")
            except Exception as e:
                log.warning(f"Firecrawl scrape failed, falling back: {e}")

        # 2. Fallback to BeautifulSoup or basic regex text extraction
        if progress_callback: await progress_callback(f"Falling back to basic scrape: {url}")
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
                response = await client.get(url, headers=headers)
                response.raise_for_status()
            
            if BeautifulSoup:
                soup = BeautifulSoup(response.text, "html.parser")
                for tag in soup(["script", "style", "nav", "footer", "header"]): tag.decompose()
                text = "\n".join([l.strip() for l in soup.get_text(separator="\n").splitlines() if l.strip()])
            else:
                import re
                text = re.sub(r'<[^>]+>', ' ', response.text)
                text = "\n".join([l.strip() for l in text.splitlines() if l.strip()])

            return SkillResult(success=True, data=f"### Basic Scrape Content ({url})\n\n{text[:8000]}")
        except Exception as e:
            return SkillResult(success=False, data="", error=f"Scrape failed: {str(e)}")

    async def _deep_research(self, query: str, num_results: int, progress_callback=None) -> SkillResult:
        """Thorough research with full page content.
        Exa credits are spent ONLY when the query passes the importance gate;
        everything else uses Tavily advanced. Final fallback: plain advanced search."""
        num_results = max(3, min(int(num_results or 6), 10))

        # 1. Exa (preferred) — but only for queries that truly warrant deep research
        if config.EXA_API_KEY and self._needs_deep_research(query):
            if progress_callback: await progress_callback(f"Deep research via Exa: {query}")
            try:
                async with httpx.AsyncClient(timeout=45.0) as client:
                    resp = await client.post(
                        "https://api.exa.ai/search",
                        headers={"x-api-key": config.EXA_API_KEY,
                                 "Content-Type": "application/json"},
                        json={
                            "query": query,
                            "numResults": num_results,
                            "type": "auto",
                            "contents": {"text": {"maxCharacters": 3000}},
                        })
                    resp.raise_for_status()
                    results = resp.json().get("results", [])
                    if results:
                        formatted = []
                        for i, r in enumerate(results):
                            text = (r.get("text") or "").strip()[:3000]
                            formatted.append(
                                f"{i+1}. {r.get('title')}\nLink: {r.get('url')}\n"
                                f"Published: {r.get('publishedDate') or ''}\nContent: {text}\n")
                        return SkillResult(
                            success=True,
                            data="### Exa Deep Research Results\n\n" + "\n".join(formatted),
                            metadata={"provider": "exa"})
            except Exception as e:
                log.warning(f"Exa deep research failed, falling back: {e}")
        elif config.EXA_API_KEY:
            log.info(f"Exa skipped — query below deep-research importance threshold: {query}")

        # 2. Fallback: Tavily advanced with raw page content
        if self.tavily:
            if progress_callback: await progress_callback(f"Deep research fallback via Tavily: {query}")
            try:
                response = await asyncio.to_thread(
                    self.tavily.search,
                    query=query,
                    search_depth="advanced",
                    max_results=num_results,
                    include_raw_content=True)
                if response and response.get('results'):
                    formatted = []
                    for i, r in enumerate(response['results']):
                        raw = (r.get('raw_content') or "")[:2500]
                        entry = f"{i+1}. {r.get('title')}\nLink: {r.get('url')}\nSummary: {r.get('content')}\n"
                        if raw:
                            entry += f"Full content excerpt: {raw}\n"
                        formatted.append(entry)
                    return SkillResult(
                        success=True,
                        data="### Deep Research Results (Tavily advanced)\n\n" + "\n".join(formatted),
                        metadata={"provider": "tavily"})
            except Exception as e:
                log.warning(f"Tavily deep research failed: {e}")

        # 3. Last resort: plain advanced search chain
        return await self._search(query, num_results, "advanced", progress_callback)

    @staticmethod
    def _needs_deep_research(query: str) -> bool:
        """Importance gate: decides whether the query deserves Exa deep research.
        Scores length, explicit research vocabulary and multi-question structure."""
        q = (query or "").lower()
        if not q.strip():
            return False
        score = 0
        if len(q.split()) >= 12:
            score += 1          # long, specific brief
        if any(s in q for s in DEEP_RESEARCH_SIGNALS):
            score += 2          # explicit research intent
        if q.count("?") > 1:
            score += 1          # multi-part investigation
        return score >= 2
