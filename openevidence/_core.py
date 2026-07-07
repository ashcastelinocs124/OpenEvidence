from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
import trafilatura

from ._polite import PolitenessGate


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
