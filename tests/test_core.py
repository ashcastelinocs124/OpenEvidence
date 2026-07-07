from __future__ import annotations

from openevidence import Page


def test_page_ok_reflects_error_field():
    good = Page(url="https://a.com", markdown="# hi", status=200)
    bad = Page(url="https://a.com", error="http_404", status=404)
    assert good.ok is True
    assert bad.ok is False
