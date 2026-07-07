from __future__ import annotations

import asyncio
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
import trafilatura

from ._polite import USER_AGENT, PolitenessGate


@dataclass
class Page:
    """Result of scraping one URL. error is None on success."""

    url: str
    final_url: str | None = None
    title: str | None = None
    markdown: str | None = None
    status: int | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


async def _scrape_one(client: httpx.AsyncClient, gate: PolitenessGate, url: str) -> Page:
    """Fetch and extract one URL. Failures come back as Page(error=...)."""
    if not await gate.allowed(client, url):
        return Page(url=url, error="robots_disallowed")
    await gate.wait(urlsplit(url).netloc)

    try:
        resp = await client.get(url)
    except httpx.TimeoutException:  # subclass of HTTPError — catch first
        return Page(url=url, error="timeout")
    except httpx.HTTPError:
        return Page(url=url, error="network_error")

    final_url = str(resp.url)
    if not (200 <= resp.status_code < 300):
        return Page(url=url, final_url=final_url, status=resp.status_code,
                    error=f"http_{resp.status_code}")

    meta = trafilatura.extract_metadata(resp.text)
    title = meta.title if meta else None
    markdown = trafilatura.extract(resp.text, output_format="markdown", url=final_url)
    if not markdown:
        return Page(url=url, final_url=final_url, status=resp.status_code,
                    title=title, error="extraction_failed")
    return Page(url=url, final_url=final_url, status=resp.status_code,
                title=title, markdown=markdown)


async def scrape_many(
    urls: list[str],
    *,
    concurrency: int = 5,
    delay: float = 1.0,
    timeout: float = 15.0,
    user_agent: str = USER_AGENT,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[Page]:
    """Scrape URLs concurrently (capped) with per-host politeness.

    Always returns len(urls) Pages in input order; per-URL failures are
    Pages with .error set, never exceptions.
    """
    gate = PolitenessGate(delay=delay, user_agent=user_agent)
    sem = asyncio.Semaphore(concurrency)

    async with httpx.AsyncClient(
        headers={"User-Agent": user_agent},
        follow_redirects=True,
        timeout=timeout,
        transport=transport,
    ) as client:

        async def one(url: str) -> Page:
            async with sem:
                return await _scrape_one(client, gate, url)

        return list(await asyncio.gather(*(one(u) for u in urls)))


def scrape(url: str, **kwargs) -> Page:
    """Sync convenience wrapper for one URL. In async code use scrape_many."""
    return asyncio.run(scrape_many([url], **kwargs))[0]
