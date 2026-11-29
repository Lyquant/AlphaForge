"""One list of every model the configured providers serve.

A profile in ``agent_models`` names a provider, an endpoint and a credential
variable, but the model a user actually picks in the chat composer is a
concrete model id. This module asks every enabled profile's provider what it
serves and flattens the answers into a single list, so the composer offers
"gpt-4o (OpenAI)" and "deepseek-chat (DeepSeek)" side by side instead of a
provider picker followed by a model picker.

Discovery is cached (``discovery.cached_discover``) and run concurrently, so
opening the composer does not cost one round trip per provider. A provider
that cannot be reached still contributes the model its profile names.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from backend.agent import discovery, settings

MAX_PROVIDERS = 12


def _profile_rows() -> list[dict]:
    return settings.list_models(include_disabled=False)[:MAX_PROVIDERS]


def _models_for(row: dict) -> tuple[list[str], str]:
    provider = str(row.get("provider") or "")
    base_url = str(row.get("base_url") or "").strip()
    credential_env = str(row.get("credential_env") or "")
    discovered, error = discovery.cached_discover(
        provider,
        base_url or settings.base_url_for(provider),
        credential_env,
        discovery.CATALOG_TIMEOUT,
    )
    names: list[str] = []
    for entry in discovered:
        name = str(entry.get("id") or "").strip()
        if name and name not in names:
            names.append(name)
    own = str(row.get("model") or "").strip()
    if own and own not in names:
        names.insert(0, own)
    return names, error


def display_model(provider: str, model: str) -> str:
    """The model id without a redundant provider prefix.

    Local gateways such as OpenCode Go serve ids like
    ``opencode-go/deepseek-v4.1-flash``; the composer already groups entries
    by provider, so the closed picker shows only ``deepseek-v4.1-flash``.
    Vendor prefixes that are part of the model id (``anthropic/claude-...``)
    are kept.
    """
    name = str(model or "").strip()
    prefix = f"{str(provider or '').strip()}/"
    if prefix != "/" and name.lower().startswith(prefix.lower()):
        return name[len(prefix):]
    return name


def _entry(row: dict, model: str) -> dict:
    provider = str(row.get("provider") or "")
    model_key = str(row.get("model_key") or "")
    window = int(row.get("context_window") or 0) or settings.infer_context_window(model)
    price_in = float(row.get("price_in") or 0)
    price_out = float(row.get("price_out") or 0)
    if not price_in and not price_out:
        price_in, price_out = settings.infer_price(model)
    return {
        "value": f"{model_key}::{model}",
        "model_key": model_key,
        "model": model,
        "label": model,
        "short_label": display_model(provider, model),
        "provider": provider,
        "provider_label": str(
            settings.PROVIDER_CATALOG.get(provider, {}).get("label") or provider
        ),
        "profile_label": str(row.get("label") or model_key),
        "context_window": window,
        "price_in": price_in,
        "price_out": price_out,
        "configured": bool(row.get("configured")),
    }


def catalog() -> dict:
    """Every model of every enabled profile, grouped by provider."""
    rows = _profile_rows()
    if not rows:
        return {"models": [], "providers": [], "errors": []}
    with ThreadPoolExecutor(max_workers=min(4, len(rows))) as pool:
        results = list(pool.map(_models_for, rows))

    entries: list[dict] = []
    groups: list[dict] = []
    errors: list[dict] = []
    for row, (names, error) in zip(rows, results, strict=False):
        provider = str(row.get("provider") or "")
        group = next((item for item in groups if item["provider"] == provider), None)
        if group is None:
            group = {
                "provider": provider,
                "label": str(
                    settings.PROVIDER_CATALOG.get(provider, {}).get("label") or provider
                ),
                "models": [],
            }
            groups.append(group)
        for name in names:
            entry = _entry(row, name)
            entries.append(entry)
            group["models"].append(entry)
        if error:
            errors.append(
                {
                    "provider": provider,
                    "provider_label": group["label"],
                    "error": error,
                }
            )
    return {"models": entries, "providers": groups, "errors": errors}


def resolve_selection(model_key: str, model: str) -> str:
    """The model a turn may run, or "" when it does not belong to the profile.

    A model id is only rejected when the provider answered with its list and
    the id is not on it. When the provider could not be reached the selection
    passes through — the request is already scoped to this project's own
    endpoint and key, and the provider gives the clearer error.
    """
    name = str(model or "").strip()
    if not name:
        return ""
    rows = settings.list_models(include_disabled=False)
    row = next((item for item in rows if str(item.get("model_key") or "") == model_key), None)
    if row is None:
        return ""
    own = str(row.get("model") or "").strip()
    if name == own:
        return name
    provider = str(row.get("provider") or "")
    discovered, error = discovery.cached_discover(
        provider,
        str(row.get("base_url") or "").strip() or settings.base_url_for(provider),
        str(row.get("credential_env") or ""),
        discovery.CATALOG_TIMEOUT,
    )
    if error or not discovered:
        return name
    ids = {str(item.get("id") or "") for item in discovered}
    return name if name in ids else ""


__all__ = ["catalog", "resolve_selection"]
