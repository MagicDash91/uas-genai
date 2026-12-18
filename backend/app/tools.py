"""External search tools for the RAG path. The ToolSelection node lets the LLM choose among them;
the knowledge base (hybrid BM25 + Qdrant over the PDF/PPTX documents) is always searched.

Tools are kept in a dict keyed by name, so the LLM's choices are looked up reliably
(the original notebook kept them in a list and indexed by name, so external retrieval never ran).
"""
from functools import lru_cache

from langsmith import traceable

from . import config

KB_TOOL = "KnowledgeBase"

TOOL_DESCRIPTIONS = {
    KB_TOOL: "Internal knowledge base (always searched): the company's KPI handbook, retention playbook R1-R7, "
             "data dictionary, Q3 churn review deck, plus PhD/MSc theses on churn prediction, BEREC switching "
             "reports and arXiv churn papers.",
    "TavilySearch": "Live web search: recent news, industry churn benchmarks, operator announcements, current "
                    "regulations or anything newer than the documents.",
    "Wikipedia": "Encyclopedic background: general definitions and concepts (e.g. churn rate, customer lifetime "
                 "value, logistic regression, SMOTE, number portability) and organisations (BEREC, ITU).",
    "arXiv": "Academic research papers: state-of-the-art churn prediction methods, model comparisons and new "
             "techniques beyond the theses in the knowledge base.",
}


def _tavily():
    if not config.TAVILY_API_KEY:
        return None
    from tavily import TavilyClient

    client = TavilyClient(api_key=config.TAVILY_API_KEY)

    def search(query: str) -> str:
        res = client.search(query=query, max_results=3)
        return "\n\n".join(f"[{r.get('title', '')}]({r.get('url', '')})\n{r.get('content', '')}"
                           for r in res.get("results", []))

    return search


def _wikipedia():
    """Wikipedia search + intro extracts via the MediaWiki API. Called directly (not via the `wikipedia`
    package) because Wikipedia rejects requests without a descriptive User-Agent, which caused
    intermittent JSONDecodeErrors."""
    import requests

    api = "https://en.wikipedia.org/w/api.php"
    headers = {"User-Agent": "ChurnCopilot/1.0 (university course project; python-requests)"}

    def search(query: str) -> str:
        hits = requests.get(api, params={"action": "query", "list": "search", "srsearch": query, "srlimit": 2,
                                         "format": "json"}, headers=headers, timeout=15).json()["query"]["search"]
        if not hits:
            return "No Wikipedia article found."
        pages = requests.get(api, params={"action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1,
                                          "titles": "|".join(h["title"] for h in hits), "format": "json"},
                             headers=headers, timeout=15).json()["query"]["pages"].values()
        return "\n\n".join(f"Page: {pg['title']} (https://en.wikipedia.org/wiki/{pg['title'].replace(' ', '_')})\n"
                           f"{pg.get('extract', '')[:1200]}" for pg in pages)

    return search


def _arxiv():
    from langchain_community.tools.arxiv.tool import ArxivQueryRun
    from langchain_community.utilities import ArxivAPIWrapper

    tool = ArxivQueryRun(api_wrapper=ArxivAPIWrapper(top_k_results=3, doc_content_chars_max=2500))
    return lambda q: tool.invoke(q)


@lru_cache(maxsize=1)
def external_tools() -> dict:
    """name -> callable(query) -> str. Tavily is only offered when TAVILY_API_KEY is set."""
    tools = {}
    tavily = _tavily()
    if tavily:
        tools["TavilySearch"] = tavily
    tools["Wikipedia"] = _wikipedia()
    tools["arXiv"] = _arxiv()
    return tools


def available_tools() -> list[str]:
    return [KB_TOOL, *external_tools()]


@traceable(run_type="tool", name="ExternalTool")
def run_tool(name: str, query: str, limit: int = 3000) -> dict:
    """Run one external tool; failures are returned as data so one bad tool never breaks the answer."""
    err = None
    for attempt in range(2):  # one retry: Wikipedia/arXiv occasionally return a truncated response
        try:
            text = str(external_tools()[name](query) or "").strip()
            return {"tool": name, "query": query, "content": text[:limit] or "(no results)", "error": None}
        except Exception as e:
            err = f"{type(e).__name__}: {str(e)[:200]}"
    return {"tool": name, "query": query, "content": "", "error": err}
