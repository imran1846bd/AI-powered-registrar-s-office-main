"""Knowledge layer tool: policy search."""

from typing import Any

from registrar_agent.tools.base import ToolEnv, tool


@tool("search_policies", "Search academic policies, the catalog, calendar, forms, and FAQs. "
      "Returns the best-matching sections with citations, or nothing if no good match.",
      args={"query": "The policy question in plain words"})
def search_policies(env: ToolEnv, query: str, limit: int = 3) -> list[dict[str, Any]]:
    return [
        {
            "citation": hit.chunk.citation,
            "source": hit.chunk.source,
            "url": hit.chunk.url,
            "effective": hit.chunk.effective,
            "text": hit.chunk.text,
            "score": hit.score,
            "retrieval": hit.method,
        }
        for hit in env.knowledge.search(query, limit=limit)
    ]
