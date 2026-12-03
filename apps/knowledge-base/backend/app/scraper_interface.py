"""Pluggable scraping-agent interface.

The KB system does not know how to scrape anything — it only knows when it
needs to (a KB miss or a stale entry). Each knowledge category registers a
ScraperAgent that does the actual work (calling a Claude agent, hitting an
external API, running a headless browser, whatever fits that category).

Wire a real agent by registering it at import time, e.g. in main.py:

    from .scraper_interface import register_scraper, ScrapedResult

    class StockPriceScraper:
        def scrape(self, query_text, source_url, category_slug):
            result = call_my_claude_agent(query_text, source_url)
            return ScrapedResult(
                title=result.title, content=result.text,
                source_url=result.url, metadata={"provider": "my-agent"},
            )

    register_scraper("stock-prices", StockPriceScraper())
"""
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ScrapedResult:
    content: str
    title: str | None = None
    source_url: str | None = None
    metadata: dict = field(default_factory=dict)


class ScraperAgent(Protocol):
    def scrape(self, query_text: str, source_url: str | None, category_slug: str) -> ScrapedResult: ...


class ScraperNotRegisteredError(RuntimeError):
    pass


_REGISTRY: dict[str, ScraperAgent] = {}


def register_scraper(category_slug: str, agent: ScraperAgent) -> None:
    _REGISTRY[category_slug] = agent


def is_registered(category_slug: str) -> bool:
    return category_slug in _REGISTRY


def get_scraper(category_slug: str) -> ScraperAgent:
    agent = _REGISTRY.get(category_slug)
    if agent is None:
        raise ScraperNotRegisteredError(
            f"No scraper agent registered for category {category_slug!r}. "
            "Call register_scraper() at startup — see module docstring."
        )
    return agent
