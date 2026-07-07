# openevidence

Polite web scraping for agents: URL in, clean LLM-ready markdown out.

```python
from openevidence import scrape, scrape_many

page = scrape("https://example.com/article")
print(page.title, page.markdown)

# async batch — concurrent across domains, rate-limited per domain
pages = await scrape_many(["https://a.com/x", "https://b.com/y"])
for p in pages:
    print(p.url, p.ok, p.error)
```

- Plain HTTP + [trafilatura](https://trafilatura.readthedocs.io/) content
  extraction (no JS rendering).
- Polite by default: respects robots.txt, identifies itself with a real
  User-Agent, waits 1s between hits to the same host.
- Per-URL failures come back as `Page(error=...)` — a batch never raises.
