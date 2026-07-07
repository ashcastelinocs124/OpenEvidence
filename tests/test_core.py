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


from openevidence._core import _scrape_one

# Long enough that trafilatura's minimum-content heuristics keep it.
ARTICLE_HTML = """<html><head><title>Why Rate Limits Matter</title></head>
<body>
<nav><a href="/">Home</a> <a href="/about">About</a> <a href="/subscribe">Subscribe</a></nav>
<article>
<h1>Why Rate Limits Matter</h1>
<p>Every scraper eventually meets a server that fights back. The polite ones
rarely do, because they follow two simple rules that keep server operators
happy and keep the scraper itself off every blocklist on the internet.</p>
<p>First, identify yourself with a real user agent string so an operator can
see who you are and contact you. Second, never hammer a single host with many
parallel requests; space them out and the server will barely notice you.</p>
<p>These two habits cost almost nothing to implement and they are the entire
difference between a tool that keeps working for years and a tool that gets
banned in its first week of use.</p>
</article>
<footer>© 2026 Example Blog · Privacy · Terms</footer>
</body></html>"""

EMPTY_SHELL_HTML = "<html><head><title>App</title></head><body><div id=\"root\"></div></body></html>"


def article_site_client(handler):
    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )


def serve(request, page_response):
    """Route /robots.txt to 404 (allow-all); anything else gets page_response."""
    if request.url.path == "/robots.txt":
        return httpx.Response(404)
    return page_response


async def test_scrape_one_happy_path():
    def handler(request):
        return serve(request, httpx.Response(200, text=ARTICLE_HTML))

    async with article_site_client(handler) as client:
        page = await _scrape_one(client, PolitenessGate(delay=0), "https://blog.example/post")
    assert page.ok
    assert page.status == 200
    assert page.title == "Why Rate Limits Matter"
    assert "rate limits" in page.markdown.lower() or "scraper" in page.markdown.lower()
    assert "Privacy" not in page.markdown  # footer boilerplate stripped


async def test_scrape_one_http_error():
    def handler(request):
        return serve(request, httpx.Response(404, text="nope"))

    async with article_site_client(handler) as client:
        page = await _scrape_one(client, PolitenessGate(delay=0), "https://blog.example/gone")
    assert page.error == "http_404"
    assert page.status == 404


async def test_scrape_one_timeout():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        raise httpx.ReadTimeout("simulated", request=request)

    async with article_site_client(handler) as client:
        page = await _scrape_one(client, PolitenessGate(delay=0), "https://slow.example/x")
    assert page.error == "timeout"


async def test_scrape_one_network_error():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        raise httpx.ConnectError("refused", request=request)

    async with article_site_client(handler) as client:
        page = await _scrape_one(client, PolitenessGate(delay=0), "https://down.example/x")
    assert page.error == "network_error"


async def test_scrape_one_extraction_failed():
    def handler(request):
        return serve(request, httpx.Response(200, text=EMPTY_SHELL_HTML))

    async with article_site_client(handler) as client:
        page = await _scrape_one(client, PolitenessGate(delay=0), "https://spa.example/app")
    assert page.error == "extraction_failed"
    assert page.status == 200


async def test_scrape_one_robots_disallowed_never_fetches_page():
    requested = []

    def handler(request):
        requested.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS_DENY_ALL)
        return httpx.Response(200, text=ARTICLE_HTML)

    async with article_site_client(handler) as client:
        page = await _scrape_one(client, PolitenessGate(delay=0), "https://blocked.example/post")
    assert page.error == "robots_disallowed"
    assert requested == ["/robots.txt"]


from openevidence import scrape, scrape_many


def mixed_site_handler(request):
    if request.url.path == "/robots.txt":
        return httpx.Response(404)
    if request.url.host == "good.example":
        return httpx.Response(200, text=ARTICLE_HTML)
    return httpx.Response(500, text="boom")


async def test_scrape_many_isolates_errors_and_keeps_order():
    urls = ["https://bad.example/x", "https://good.example/post"]
    pages = await scrape_many(urls, delay=0,
                              transport=httpx.MockTransport(mixed_site_handler))
    assert [p.url for p in pages] == urls
    assert pages[0].error == "http_500"
    assert pages[1].ok
    assert pages[1].title == "Why Rate Limits Matter"


async def test_scrape_many_empty_list():
    assert await scrape_many([], transport=httpx.MockTransport(mixed_site_handler)) == []


def test_scrape_sync_wrapper():
    # plain def: scrape() calls asyncio.run, which can't nest in an async test
    page = scrape("https://good.example/post", delay=0,
                  transport=httpx.MockTransport(mixed_site_handler))
    assert page.ok
    assert page.title == "Why Rate Limits Matter"
