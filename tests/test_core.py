from __future__ import annotations

import time

import httpx

from openevidence import Page
from openevidence._polite import USER_AGENT, PolitenessGate

ROBOTS_DENY_ALL = "User-agent: *\nDisallow: /\n"
ROBOTS_DENY_ADMIN = "User-agent: *\nDisallow: /admin/\n"


def test_page_ok_reflects_error_field():
    good = Page(url="https://a.com", markdown="# hi", status=200)
    bad = Page(url="https://a.com", error="http_404", status=404)
    assert good.ok is True
    assert bad.ok is False


def robots_client(robots_response):
    """AsyncClient whose transport serves robots_response for /robots.txt."""

    def handler(request):
        assert request.url.path == "/robots.txt"
        return robots_response

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_robots_disallow_all_blocks():
    async with robots_client(httpx.Response(200, text=ROBOTS_DENY_ALL)) as client:
        gate = PolitenessGate()
        assert await gate.allowed(client, "https://x.example/page") is False


async def test_robots_partial_disallow():
    async with robots_client(httpx.Response(200, text=ROBOTS_DENY_ADMIN)) as client:
        gate = PolitenessGate()
        assert await gate.allowed(client, "https://x.example/admin/secrets") is False
        assert await gate.allowed(client, "https://x.example/blog/post") is True


async def test_robots_missing_means_allowed():
    async with robots_client(httpx.Response(404)) as client:
        gate = PolitenessGate()
        assert await gate.allowed(client, "https://x.example/page") is True


async def test_robots_fetched_once_per_host():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, text=ROBOTS_DENY_ADMIN)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gate = PolitenessGate()
        await gate.allowed(client, "https://x.example/a")
        await gate.allowed(client, "https://x.example/b")
    assert calls == ["https://x.example/robots.txt"]


async def test_wait_enforces_per_host_delay():
    gate = PolitenessGate(delay=0.2)
    start = time.monotonic()
    await gate.wait("a.example")
    await gate.wait("a.example")
    assert time.monotonic() - start >= 0.2


async def test_wait_hosts_are_independent():
    gate = PolitenessGate(delay=5.0)
    start = time.monotonic()
    await gate.wait("a.example")
    await gate.wait("b.example")
    assert time.monotonic() - start < 1.0
