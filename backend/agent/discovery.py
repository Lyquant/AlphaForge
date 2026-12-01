"""Ask a provider which models it serves, so the UI can offer a list.

One request per provider protocol: OpenAI-compatible endpoints expose
`GET {base}/models`, Anthropic exposes `GET /v1/models`. The key comes from the
environment variable the profile names — it is never sent to the browser.
"""

from __future__ import annotations

import os
import time

import httpx

from backend.agent import settings

TIMEOUT = float(os.getenv("AGENT_MODELS_TIMEOUT", "20"))
# The composer shows every model a provider serves, so the list is fetched
# once and kept for a while: a provider round trip on every render would
# make the chat panel slow to open. A silent local gateway must not hold the
# panel for the full interactive timeout, so the catalog uses a shorter one.
CATALOG_TIMEOUT = float(os.getenv("AGENT_MODELS_CATALOG_TIMEOUT", "6"))
CACHE_TTL = float(os.getenv("AGENT_MODELS_CACHE_SECONDS", "900"))
ERROR_TTL = float(os.getenv("AGENT_MODELS_ERROR_CACHE_SECONDS", "120"))

_CACHE: dict[str, tuple[float, list[dict], str]] = {}


class DiscoverError(RuntimeError):
    pass


def models_url(provider: str, base_url: str) -> str:
    base = (base_url or settings.DEFAULT_BASE_URLS.get(provider, "")).rstrip("/")
    if not base:
        raise DiscoverError("a base URL is required for this provider")
    protocol = settings.protocol_of(provider)
    if protocol == "anthropic":
        return f"{base}/models" if base.endswith("/v1") else f"{base}/v1/models"
    return f"{base}/models"


def _headers(provider: str, api_key: str) -> dict:
    headers = {"Content-Type": "application/json"}
    if settings.protocol_of(provider) == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
        if api_key:
            headers["x-api-key"] = api_key
    elif api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _parse(data: object) -> list[dict]:
    rows: list[dict] = []
    if isinstance(data, dict):
        candidates = data.get("data") or data.get("models") or []
    elif isinstance(data, list):
        candidates = data
    else:
        candidates = []
    for item in candidates:
        if isinstance(item, str):
            rows.append({"id": item, "label": item})
        elif isinstance(item, dict):
            identifier = item.get("id") or item.get("name") or item.get("model")
            if not identifier:
                continue
            rows.append(
                {
                    "id": str(identifier),
                    "label": str(item.get("display_name") or item.get("name") or identifier),
                }
            )
    rows.sort(key=lambda row: row["id"])
    return rows


def discover(
    provider: str,
    base_url: str = "",
    credential_env: str = "",
    timeout: float | None = None,
) -> dict:
    provider = str(provider or "").strip().lower()
    if provider not in settings.PROVIDER_CATALOG:
        raise DiscoverError(f"unknown provider '{provider}'")
    try:
        base = settings.validate_base_url(
            provider, base_url or settings.base_url_for(provider)
        )
    except ValueError as exc:
        raise DiscoverError(str(exc)) from exc
    url = models_url(provider, base)
    explicit_env = str(credential_env or "").strip()
    env_name = explicit_env or settings.DEFAULT_CREDENTIAL_ENV.get(provider, "")
    api_key = (
        settings.api_key_for(env_name, provider, allow_fallback=not explicit_env)
        if env_name
        else ""
    )
    if not api_key and not explicit_env:
        api_key = os.getenv("AGENT_LLM_API_KEY", "").strip()
    if not api_key and settings.requires_key(provider):
        raise DiscoverError(
            f"{provider} needs a key: set {env_name or 'AGENT_LLM_API_KEY'} in the environment"
        )
    try:
        with httpx.Client(timeout=timeout or TIMEOUT, follow_redirects=False) as client:
            response = client.get(url, headers=_headers(provider, api_key))
    except httpx.HTTPError as exc:
        raise DiscoverError(f"{type(exc).__name__}: {exc}") from exc
    if response.status_code in (401, 403):
        raise DiscoverError(
            f"{provider} rejected the key in {env_name or 'AGENT_LLM_API_KEY'} "
            f"(HTTP {response.status_code})"
        )
    if response.status_code >= 400:
        raise DiscoverError(f"{provider} returned {response.status_code}: {response.text[:200]}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise DiscoverError("the provider returned a non-JSON body") from exc
    rows = _parse(payload)
    return {
        "provider": provider,
        "url": url,
        "models": rows,
        "count": len(rows),
        "has_key": bool(api_key),
    }


def cached_discover(
    provider: str, base_url: str = "", credential_env: str = "", timeout: float | None = None
) -> tuple[list[dict], str]:
    """Discover with a cache, so a list of providers is not refetched on render.

    Returns ``(models, error)``; a failed provider yields an empty list and
    the message, which the caller shows next to that provider.
    """
    key = "|".join([str(provider or ""), str(base_url or ""), str(credential_env or "")])
    now = time.monotonic()
    hit = _CACHE.get(key)
    if hit:
        stamp, models, error = hit
        ttl = ERROR_TTL if error else CACHE_TTL
        if now - stamp < ttl:
            return models, error
    try:
        result = discover(provider, base_url, credential_env, timeout)
        models = result["models"]
        error = ""
    except DiscoverError as exc:
        models = []
        error = str(exc)
    _CACHE[key] = (now, models, error)
    return models, error


__all__ = ["DiscoverError", "cached_discover", "discover", "models_url"]
