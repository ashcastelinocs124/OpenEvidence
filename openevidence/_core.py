from __future__ import annotations

from dataclasses import dataclass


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
