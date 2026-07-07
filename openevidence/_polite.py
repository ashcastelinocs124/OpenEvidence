from __future__ import annotations

import asyncio
import time
import urllib.robotparser
from urllib.parse import urlsplit

import httpx

USER_AGENT = "openevidence/0.1 (+https://github.com/openevidence)"


class PolitenessGate:
    """robots.txt respect + per-host rate limiting, shared across one batch."""

    def __init__(self, delay: float = 1.0, user_agent: str = USER_AGENT):
        self.delay = delay
        self.user_agent = user_agent
        # host -> parser, or None meaning "no usable robots.txt, allow all"
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._next_ok: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def allowed(self, client: httpx.AsyncClient, url: str) -> bool:
        parts = urlsplit(url)
        host = parts.netloc
        if host not in self._robots:
            # ponytail: concurrent first hits to one host may fetch robots.txt
            # twice; harmless and idempotent, so no lock here.
            robots_url = f"{parts.scheme}://{host}/robots.txt"
            try:
                resp = await client.get(robots_url)
            except httpx.HTTPError:
                resp = None
            if resp is not None and resp.status_code == 200:
                parser = urllib.robotparser.RobotFileParser()
                parser.parse(resp.text.splitlines())
                self._robots[host] = parser
            else:
                self._robots[host] = None  # unreadable/missing -> allow
        parser = self._robots[host]
        return parser is None or parser.can_fetch(self.user_agent, url)

    async def wait(self, host: str) -> None:
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            pause = self._next_ok.get(host, 0.0) - time.monotonic()
            if pause > 0:
                await asyncio.sleep(pause)
            self._next_ok[host] = time.monotonic() + self.delay
