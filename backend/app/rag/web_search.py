"""Lightweight, privacy-respecting opt-in web search for syllabus-gap fallback.

Uses DuckDuckGo's HTML endpoint (no API key required). Fails softly returning []
when offline, rate-limited, or blocked so local-first chat never crashes.
"""
from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlparse

import httpx

logger = logging.getLogger(__name__)


@dataclass
class WebSearchResult:
    title: str
    url: str
    snippet: str


def _clean_html(raw: str) -> str:
    without_tags = re.sub(r"<[^>]+>", " ", raw or "")
    return " ".join(html.unescape(without_tags).split())


def _extract_ddg_url(href: str) -> str:
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        qs = parse_qs(parsed.query)
        uddg = qs.get("uddg")
        if uddg:
            return unquote(uddg[0])
    return href


async def search_web_ddg(
    query: str,
    *,
    limit: int = 4,
    timeout_seconds: int = 10,
) -> list[WebSearchResult]:
    q = (query or "").strip()
    if not q:
        return []
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
        )
    }
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=True) as client:
            resp = await client.post(
                "https://html.duckduckgo.com/html/",
                data={"q": q},
                headers=headers,
            )
            if resp.status_code >= 400:
                logger.debug("DuckDuckGo HTML search returned HTTP %d", resp.status_code)
                return []
            body = resp.text
    except Exception as exc:
        logger.debug("Web search unavailable/offline: %s", exc)
        return []

    links = re.findall(
        r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>',
        body,
    )
    snippets = re.findall(
        r'<a[^>]*class="result__snippet"[^>]*>([\s\S]*?)</a>|<div[^>]*class="result__snippet"[^>]*>([\s\S]*?)</div>',
        body,
    )
    results: list[WebSearchResult] = []
    for idx, (raw_href, raw_title) in enumerate(links):
        url = _extract_ddg_url(html.unescape(raw_href))
        title = _clean_html(raw_title)
        snip = ""
        if idx < len(snippets):
            snip = _clean_html(snippets[idx][0] or snippets[idx][1])
        if not url.startswith(("http://", "https://")) or not title:
            continue
        results.append(WebSearchResult(title=title[:180], url=url, snippet=snip[:360]))
        if len(results) >= limit:
            break
    return results
