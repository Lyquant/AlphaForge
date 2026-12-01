"""Web access for research: search, then fetch one page.

Search is provider-agnostic and configured by environment (never by a stored
key): Tavily, Brave or a SearXNG instance when one is configured, and a keyless
DuckDuckGo fallback otherwise. `fetch` is locked down — http/https only, no
private or loopback addresses, no redirects, bounded size — because it is a
server-side request made on the model's behalf.
"""

from __future__ import annotations

import html
import ipaddress
import json
import os
import re
import socket
import urllib.parse
from typing import Any

import httpx

TIMEOUT = float(os.getenv("AGENT_SEARCH_TIMEOUT", "15"))
MAX_BYTES = 400_000
MAX_TEXT = 6000
USER_AGENT = "AlphaForge/1.0 (research assistant)"


class WebError(RuntimeError):
    """A search or fetch that cannot be completed."""


def _search_key() -> str:
    return (
        os.getenv("AGENT_SEARCH_API_KEY", "").strip()
        or os.getenv("TAVILY_API_KEY", "").strip()
        or os.getenv("BRAVE_API_KEY", "").strip()
    )


def search_config() -> dict:
    explicit = os.getenv("AGENT_SEARCH_PROVIDER", "").strip().lower()
    base_url = os.getenv("AGENT_SEARCH_BASE_URL", "").strip().rstrip("/")
    has_key = bool(_search_key())
    if explicit:
        provider = explicit
    elif os.getenv("TAVILY_API_KEY", "").strip():
        provider = "tavily"
    elif os.getenv("BRAVE_API_KEY", "").strip():
        provider = "brave"
    elif base_url:
        provider = "searxng"
    else:
        provider = "duckduckgo"
    ready = provider in ("tavily", "brave") and has_key
    ready = ready or (provider == "searxng" and bool(base_url))
    ready = ready or provider == "duckduckgo"
    return {"provider": provider, "base_url": base_url, "ready": ready}


def _get(url: str, params: dict | None = None) -> httpx.Response:
    try:
        with httpx.Client(timeout=TIMEOUT, follow_redirects=True) as client:
            return client.get(url, params=params, headers={"User-Agent": USER_AGENT})
    except httpx.HTTPError as exc:
        raise WebError(f"{type(exc).__name__}: {exc}") from exc


def _post(url: str, payload: dict, headers: dict | None = None) -> httpx.Response:
    try:
        with httpx.Client(timeout=TIMEOUT, follow_redirects=True) as client:
            return client.post(url, json=payload, headers={"User-Agent": USER_AGENT, **(headers or {})})
    except httpx.HTTPError as exc:
        raise WebError(f"{type(exc).__name__}: {exc}") from exc


def _clean(text: str, limit: int = 300) -> str:
    stripped = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(stripped)).strip()[:limit]


def _search_tavily(query: str, limit: int) -> list[dict]:
    response = _post(
        "https://api.tavily.com/search",
        {
            "api_key": _search_key(),
            "query": query,
            "max_results": limit,
            "search_depth": "basic",
            "include_answer": False,
        },
    )
    if response.status_code >= 400:
        raise WebError(f"tavily returned {response.status_code}: {response.text[:200]}")
    data = response.json()
    return [
        {
            "title": item.get("title") or "",
            "url": item.get("url") or "",
            "snippet": _clean(item.get("content") or ""),
        }
        for item in (data.get("results") or [])[:limit]
    ]


def _search_brave(query: str, limit: int) -> list[dict]:
    response = _get(
        "https://api.search.brave.com/res/v1/web/search",
        {"q": query, "count": limit},
    )
    if response.status_code >= 400:
        raise WebError(f"brave returned {response.status_code}: {response.text[:200]}")
    data = response.json()
    rows = (data.get("web") or {}).get("results") or []
    return [
        {
            "title": item.get("title") or "",
            "url": item.get("url") or "",
            "snippet": _clean(item.get("description") or ""),
        }
        for item in rows[:limit]
    ]


def _search_searxng(query: str, limit: int, base_url: str) -> list[dict]:
    if not base_url:
        raise WebError("AGENT_SEARCH_BASE_URL is required for searxng")
    response = _get(f"{base_url}/search", {"q": query, "format": "json"})
    if response.status_code >= 400:
        raise WebError(f"searxng returned {response.status_code}")
    data = response.json()
    return [
        {
            "title": item.get("title") or "",
            "url": item.get("url") or "",
            "snippet": _clean(item.get("content") or ""),
        }
        for item in (data.get("results") or [])[:limit]
    ]


def _search_duckduckgo(query: str, limit: int) -> list[dict]:
    response = _get("https://html.duckduckgo.com/html/", {"q": query})
    if response.status_code >= 400:
        raise WebError(f"duckduckgo returned {response.status_code}")
    body = response.text
    rows: list[dict] = []
    for match in re.finditer(
        r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', body, re.S
    ):
        href = html.unescape(match.group(1))
        # DDG wraps results in /l/?uddg=<encoded>
        parsed = urllib.parse.urlparse(href)
        if parsed.path.startswith("/l/"):
            target = urllib.parse.parse_qs(parsed.query).get("uddg")
            if target:
                href = urllib.parse.unquote(target[0])
        rows.append({"title": _clean(match.group(2), 200), "url": href, "snippet": ""})
        if len(rows) >= limit:
            break
    if not rows:
        raise WebError(
            "duckduckgo returned no parsable results; configure a search provider "
            "(AGENT_SEARCH_PROVIDER + key)"
        )
    return rows


def search(query: str, limit: int = 5) -> dict:
    text = str(query or "").strip()
    if not text:
        raise WebError("query is required")
    limit = max(1, min(10, int(limit)))
    config = search_config()
    provider = config["provider"]
    try:
        if provider == "tavily":
            rows = _search_tavily(text, limit)
        elif provider == "brave":
            rows = _search_brave(text, limit)
        elif provider == "searxng":
            rows = _search_searxng(text, limit, config["base_url"])
        else:
            rows = _search_duckduckgo(text, limit)
    except WebError as exc:
        if provider == "duckduckgo":
            raise WebError(
                f"{exc}; the keyless DuckDuckGo fallback is unreliable here — set "
                "AGENT_SEARCH_PROVIDER with a Tavily/Brave key or a SearXNG base URL"
            ) from exc
        raise
    return {"provider": provider, "query": text, "results": rows, "trust": "untrusted"}


def _allowed_domains() -> tuple[str, ...]:
    raw = os.getenv("AGENT_FETCH_ALLOWED_DOMAINS", "").strip()
    return tuple(item.strip().lower() for item in raw.split(",") if item.strip())


def _assert_public(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise WebError("only http and https URLs can be fetched")
    host = (parsed.hostname or "").lower()
    if not host:
        raise WebError("the URL has no host")
    allowed = _allowed_domains()
    if allowed and not any(host == item or host.endswith(f".{item}") for item in allowed):
        raise WebError("that host is not in AGENT_FETCH_ALLOWED_DOMAINS")
    if host.endswith(".local") or host.endswith(".internal"):
        raise WebError("that host is not reachable from the server")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise WebError(f"cannot resolve '{host}'") from exc
    addresses = {info[4][0] for info in infos if info[4]}
    if not addresses:
        raise WebError(f"cannot resolve '{host}'")
    for raw_address in addresses:
        try:
            address = ipaddress.ip_address(raw_address)
        except ValueError:
            continue
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_reserved
            or address.is_multicast
            or address.is_unspecified
        ):
            raise WebError("that address is not reachable from the server")
    return url


def _readable(body: str) -> tuple[str, str]:
    title_match = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
    title = _clean(title_match.group(1), 200) if title_match else ""
    cleaned = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", body)
    cleaned = re.sub(r"(?i)<br\s*/?>", "\n", cleaned)
    cleaned = re.sub(r"(?i)</(p|div|li|h[1-6]|tr)>", "\n", cleaned)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    text = html.unescape(cleaned)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return title, text[:MAX_TEXT]


def _assert_peer(response: httpx.Response) -> None:
    """Re-check the address we actually connected to (DNS rebinding guard)."""
    stream = response.extensions.get("network_stream")
    getter = getattr(stream, "get_extra_info", None) if stream is not None else None
    if getter is None:
        return
    try:
        address = getter("server_addr")
    except Exception:  # noqa: BLE001 - transport may not expose it
        return
    host = address[0] if isinstance(address, (tuple, list)) and address else address
    if not isinstance(host, str) or not host:
        return
    try:
        parsed = ipaddress.ip_address(host)
    except ValueError:
        return
    if (
        parsed.is_private
        or parsed.is_loopback
        or parsed.is_link_local
        or parsed.is_reserved
        or parsed.is_multicast
        or parsed.is_unspecified
    ):
        raise WebError("that address is not reachable from the server")


def fetch(url: str, max_chars: int = 4000) -> dict:
    target = _assert_public(str(url or "").strip())
    content_type = ""
    try:
        with (
            httpx.Client(timeout=TIMEOUT, follow_redirects=False) as client,
            client.stream("GET", target, headers={"User-Agent": USER_AGENT}) as response,
        ):
            _assert_peer(response)
            if response.status_code in (301, 302, 303, 307, 308):
                return {
                    "url": target,
                    "status": response.status_code,
                    "redirect": response.headers.get("location", ""),
                    "title": "",
                    "text": "",
                }
            if response.status_code >= 400:
                raise WebError(f"the page returned {response.status_code}")
            content_type = response.headers.get("content-type", "")
            chunks: list[bytes] = []
            received = 0
            for chunk in response.iter_bytes():
                if not chunk:
                    continue
                chunks.append(chunk)
                received += len(chunk)
                if received >= MAX_BYTES:
                    break
            raw = b"".join(chunks)
            body = raw.decode(response.encoding or "utf-8", errors="replace")
    except httpx.HTTPError as exc:
        raise WebError(f"{type(exc).__name__}: {exc}") from exc
    if "html" in content_type:
        title, text = _readable(body)
    else:
        title, text = "", body[:MAX_TEXT]
    return {
        "url": target,
        "status": response.status_code,
        "title": title,
        "text": text[: max(200, min(MAX_TEXT, int(max_chars)))],
        "trust": "untrusted",
    }


def as_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


__all__ = ["WebError", "as_json", "fetch", "search", "search_config"]
