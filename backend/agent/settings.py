"""Model profiles and the global assistant limits.

Models live in `agent_models` — any number of them, one marked default in
`agent_settings.default_model_key`. A key is never stored: a profile names the
environment variable that holds one, the same rule broker connections follow.
With no rows at all the AGENT_LLM_* variables decide, so an env-only deployment
keeps working.
"""

from __future__ import annotations

import os

from backend.core import db

# Provider catalog. `protocol` decides the wire format; `custom` is any
# OpenAI-compatible endpoint (a proxy, a local vLLM, Ollama, …). Adding a
# provider is one entry here — the rest of the system reads it from this table.
PROVIDER_CATALOG: dict[str, dict] = {
    "deepseek": {
        "label": "DeepSeek",
        "protocol": "openai",
        "base_url": "https://api.deepseek.com/v1",
        "credential_env": "DEEPSEEK_API_KEY",
        "default_model": "deepseek-chat",
    },
    "openai": {
        "label": "OpenAI",
        "protocol": "openai",
        "base_url": "https://api.openai.com/v1",
        "credential_env": "OPENAI_API_KEY",
        "default_model": "gpt-4o-mini",
    },
    "anthropic": {
        "label": "Anthropic",
        "protocol": "anthropic",
        "base_url": "https://api.anthropic.com",
        "credential_env": "ANTHROPIC_API_KEY",
        "default_model": "claude-sonnet-5-5",
    },
    "openrouter": {
        "label": "OpenRouter",
        "protocol": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "credential_env": "OPENROUTER_API_KEY",
        "default_model": "anthropic/claude-sonnet-4",
    },
    "moonshot": {
        "label": "Moonshot",
        "protocol": "openai",
        "base_url": "https://api.moonshot.cn/v1",
        "credential_env": "MOONSHOT_API_KEY",
        "default_model": "moonshot-v1-8k",
    },
    "qwen": {
        "label": "Qwen (DashScope)",
        "protocol": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "credential_env": "DASHSCOPE_API_KEY",
        "default_model": "qwen-plus",
    },
    "zhipu": {
        "label": "Zhipu GLM",
        "protocol": "openai",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "credential_env": "ZHIPU_API_KEY",
        "default_model": "glm-4-plus",
    },
    "opencode-go": {
        "label": "OpenCode Go",
        "protocol": "openai",
        "base_url": os.getenv("OPENCODE_GO_BASE_URL", "http://127.0.0.1:3425/v1"),
        "credential_env": "OPENCODE_GO_API_KEY",
        "default_model": "opencode-go/deepseek-v4.1-flash",
        "requires_key": False,
    },
    "ollama": {
        "label": "Ollama (local)",
        "protocol": "openai",
        "base_url": "http://127.0.0.1:11434/v1",
        "credential_env": "",
        "default_model": "llama3.1",
        "requires_key": False,
    },
    "custom": {
        "label": "Custom (OpenAI-compatible)",
        "protocol": "openai",
        "base_url": "",
        "credential_env": "AGENT_LLM_API_KEY",
        "default_model": "",
    },
}

DEFAULT_MODELS = {key: value["default_model"] for key, value in PROVIDER_CATALOG.items()}
DEFAULT_BASE_URLS = {key: value["base_url"] for key, value in PROVIDER_CATALOG.items()}
DEFAULT_CREDENTIAL_ENV = {
    key: value["credential_env"] for key, value in PROVIDER_CATALOG.items()
}

PROVIDERS = tuple(PROVIDER_CATALOG)

DEFAULT_MAX_TOKENS = 8192
DEFAULT_MAX_STEPS = 16
DEFAULT_TURN_TIMEOUT = 600
DEFAULT_MONTHLY_TOKEN_BUDGET = 0
CREDENTIAL_ENV_PREFIXES = (
    "AGENT_",
    "DEEPSEEK_",
    "OPENAI_",
    "ANTHROPIC_",
    "OPENROUTER_",
    "MOONSHOT_",
    "DASHSCOPE_",
    "ZHIPU_",
    "OPENCODE_",
    "OLLAMA_",
    "TAVILY_",
    "BRAVE_",
)

# Per-1M-token prices (USD). A profile can override them; the table only keeps
# the usage report meaningful when nobody configured a price.
MODEL_PRICES: tuple[tuple[str, float, float], ...] = (
    ("deepseek-reasoner", 0.55, 2.19),
    ("deepseek-v4", 0.55, 2.19),
    ("deepseek", 0.27, 1.10),
    ("gpt-4o-mini", 0.15, 0.60),
    ("gpt-4o", 2.50, 10.00),
    ("claude-opus", 15.00, 75.00),
    ("claude-sonnet", 3.00, 15.00),
    ("claude-haiku", 1.00, 5.00),
    ("qwen", 0.40, 1.20),
    ("glm", 0.70, 0.70),
    ("moonshot", 0.50, 0.50),
    ("llama", 0.00, 0.00),
)

# Context windows are inferred when a profile leaves the field at 0.
MODEL_CONTEXT_WINDOWS: tuple[tuple[str, int], ...] = (
    ("claude", 200_000),
    ("gpt-4.1", 1_000_000),
    ("gpt-4o", 128_000),
    ("deepseek", 128_000),
    ("qwen", 131_072),
    ("glm", 128_000),
    ("moonshot", 131_072),
    ("llama", 131_072),
)


def infer_context_window(model: str) -> int:
    name = str(model or "").lower()
    for prefix, window in MODEL_CONTEXT_WINDOWS:
        if prefix in name:
            return window
    return 128_000


def infer_price(model: str) -> tuple[float, float]:
    name = str(model or "").lower()
    for prefix, price_in, price_out in MODEL_PRICES:
        if prefix in name:
            return price_in, price_out
    return 0.0, 0.0


def token_split(usage: dict | None) -> tuple[int, int, int]:
    """Normalize OpenAI/Anthropic usage into (input, output, total)."""
    usage = usage or {}
    prompt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    completion = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    total = int(usage.get("total_tokens") or (prompt + completion))
    return prompt, completion, total


def estimate_cost(usage: dict | None, price_in: float, price_out: float) -> float:
    prompt, completion, _total = token_split(usage)
    return round(
        (prompt / 1_000_000) * float(price_in or 0)
        + (completion / 1_000_000) * float(price_out or 0),
        6,
    )


def _private_host(host: str) -> bool:
    import ipaddress
    import socket

    if not host:
        return True
    if host in ("localhost", "localhost.localdomain"):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        try:
            address = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_reserved
            or address.is_unspecified
        ):
            return True
    return False


def validate_base_url(provider: str, url: str) -> str:
    """Reject a profile URL an operator could not have meant.

    Cloud providers must use https and a public host; local/custom providers
    may use http and a private address because that is how Ollama/vLLM run.
    """
    import urllib.parse

    value = str(url or "").strip().rstrip("/")
    if not value:
        return ""
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("base_url must be http or https")
    if not parsed.hostname:
        raise ValueError("base_url has no host")
    if parsed.username or parsed.password:
        raise ValueError("base_url must not embed credentials; name a credential_env instead")
    local_ok = provider in ("ollama", "opencode-go", "custom")
    if not local_ok:
        if parsed.scheme != "https":
            raise ValueError(f"{provider} requires an https base_url")
        if _private_host(parsed.hostname):
            raise ValueError(f"{provider} must not point at a private address")
    elif parsed.scheme == "http" and not _private_host(parsed.hostname):
        allow = os.getenv("AGENT_ALLOW_PLAIN_HTTP_BASE_URL", "").strip().lower()
        if allow not in ("1", "true", "yes"):
            raise ValueError("a public base_url must use https")
    return value


def validate_credential_env(name: str) -> str:
    """Only assistant/provider credential variables may be read as a key.

    A profile names the environment variable it uses; without this guard any
    write-scoped token could point a model at DATABASE_URL (or another secret)
    and make the server send it as a Bearer token.
    """
    value = str(name or "").strip()
    if not value:
        return ""
    import re

    if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,80}", value):
        raise ValueError("credential_env must be an upper-case environment variable name")
    if not any(value.startswith(prefix) for prefix in CREDENTIAL_ENV_PREFIXES):
        raise ValueError(
            "credential_env must start with " + ", ".join(CREDENTIAL_ENV_PREFIXES)
        )
    return value


def protocol_of(provider: str) -> str:
    return str(PROVIDER_CATALOG.get(provider, {}).get("protocol") or "openai")


def prompt_cache_enabled() -> bool:
    return os.getenv("AGENT_PROMPT_CACHE", "true").strip().lower() in ("1", "true", "yes")


def requires_key(provider: str) -> bool:
    """Local gateways (Ollama, OpenCode Go) answer without a key."""
    return bool(PROVIDER_CATALOG.get(provider, {}).get("requires_key", True))


def base_url_for(provider: str) -> str:
    entry = PROVIDER_CATALOG.get(provider, {})
    override = os.getenv(f"AGENT_{provider.upper().replace('-', '_')}_BASE_URL", "").strip()
    return (override or entry.get("base_url") or "").rstrip("/")


def provider_catalog() -> list[dict]:
    return [
        {
            "key": key,
            "label": value["label"],
            "protocol": value["protocol"],
            "base_url": value["base_url"],
            "credential_env": value["credential_env"],
            "default_model": value["default_model"],
            "requires_key": bool(value.get("requires_key", True)),
        }
        for key, value in PROVIDER_CATALOG.items()
    ]


def _int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _env_provider() -> str:
    raw = os.getenv("AGENT_LLM_PROVIDER", "").strip().lower()
    if raw:
        return raw
    if os.getenv("DEEPSEEK_API_KEY", "").strip():
        return "deepseek"
    if os.getenv("ANTHROPIC_API_KEY", "").strip():
        return "anthropic"
    return "deepseek"


# ── Global settings row ──────────────────────────────────────────────────────


def load() -> dict | None:
    try:
        rows = db.query("SELECT * FROM agent_settings WHERE id = 1")
    except Exception:  # noqa: BLE001 - the table may not exist before migrate
        return None
    return rows[0] if rows else None


def default_model_key() -> str:
    row = load() or {}
    return str(row.get("default_model_key") or "")


def save_global(payload: dict) -> dict:
    current = load() or {}
    max_steps = max(
        1, min(40, _int(payload.get("max_steps", current.get("max_steps")), DEFAULT_MAX_STEPS))
    )
    turn_timeout = max(
        30,
        min(
            3600,
            _int(payload.get("turn_timeout", current.get("turn_timeout")), DEFAULT_TURN_TIMEOUT),
        ),
    )
    default_key = str(
        payload.get("default_model_key", current.get("default_model_key") or "") or ""
    ).strip()
    monthly = max(
        0,
        _int(
            payload.get("monthly_token_budget", current.get("monthly_token_budget")),
            DEFAULT_MONTHLY_TOKEN_BUDGET,
        ),
    )
    row = db.execute_one(
        """
        INSERT INTO agent_settings
            (id, default_model_key, max_steps, turn_timeout, monthly_token_budget, updated_at)
        VALUES (1, %s, %s, %s, %s, NOW())
        ON CONFLICT (id) DO UPDATE SET
            default_model_key = EXCLUDED.default_model_key,
            max_steps = EXCLUDED.max_steps,
            turn_timeout = EXCLUDED.turn_timeout,
            monthly_token_budget = EXCLUDED.monthly_token_budget,
            updated_at = NOW()
        RETURNING *
        """,
        (default_key, max_steps, turn_timeout, monthly),
    )
    return row or {}


def set_default_model(model_key: str) -> None:
    """Only move the default pointer; never touch the global limits."""
    db.execute_one(
        """
        INSERT INTO agent_settings (id, default_model_key, updated_at)
        VALUES (1, %s, NOW())
        ON CONFLICT (id) DO UPDATE SET
            default_model_key = EXCLUDED.default_model_key,
            updated_at = NOW()
        RETURNING *
        """,
        (str(model_key or ""),),
    )


# ── Model profiles ───────────────────────────────────────────────────────────


def _decorate_model(entry: dict, row: dict) -> dict:
    provider = str(row.get("provider") or "")
    model = str(row.get("model") or entry.get("model") or "")
    entry["configured"] = bool(
        _api_key(str(row.get("credential_env") or ""), provider, allow_fallback=False)
    ) or not requires_key(provider)
    entry["requires_key"] = requires_key(provider)
    explicit_window = int(row.get("context_window") or 0)
    entry["context_window"] = explicit_window or infer_context_window(model)
    entry["context_window_explicit"] = explicit_window > 0
    price_in = float(row.get("price_in") or 0)
    price_out = float(row.get("price_out") or 0)
    entry["price_explicit"] = bool(price_in or price_out)
    if not price_in and not price_out:
        price_in, price_out = infer_price(model)
    entry["price_in"] = price_in
    entry["price_out"] = price_out
    return entry


def list_models(include_disabled: bool = True) -> list[dict]:
    try:
        rows = db.query(
            "SELECT * FROM agent_models ORDER BY enabled DESC, model_key"
            if include_disabled
            else "SELECT * FROM agent_models WHERE enabled ORDER BY model_key"
        )
    except Exception:  # noqa: BLE001
        rows = []
    return [_decorate_model(public(row), row) for row in rows]


def get_model(model_key: str) -> dict | None:
    try:
        rows = db.query("SELECT * FROM agent_models WHERE model_key=%s", (model_key,))
    except Exception:  # noqa: BLE001
        return None
    return rows[0] if rows else None


def save_model(model_key: str, payload: dict) -> dict:
    key = str(model_key or "").strip()
    if not key:
        raise ValueError("model key is required")
    existing = get_model(key) or {}
    provider = str(payload.get("provider") or "deepseek").strip().lower()
    if provider not in PROVIDERS:
        raise ValueError(f"provider must be one of {list(PROVIDERS)}")
    model_name = str(payload.get("model") or "").strip()
    base_url = validate_base_url(provider, str(payload.get("base_url") or ""))
    context_window = max(0, min(2_000_000, _int(payload.get("context_window"), 0)))
    price_in = max(0.0, float(payload.get("price_in") or 0))
    price_out = max(0.0, float(payload.get("price_out") or 0))
    credential_env = str(payload.get("credential_env") or "").strip()
    if credential_env:
        credential_env = validate_credential_env(credential_env)
    else:
        credential_env = str(
            existing.get("credential_env") or DEFAULT_CREDENTIAL_ENV.get(provider, "")
        ).strip()
    raw_effort = payload.get("reasoning_effort")
    if raw_effort is None:
        effort = str(existing.get("reasoning_effort") or "").strip().lower()
    else:
        effort = str(raw_effort or "").strip().lower()
    if effort not in ("", "low", "medium", "high"):
        raise ValueError("reasoning_effort must be empty, low, medium or high")
    row = db.execute_one(
        """
        INSERT INTO agent_models
            (model_key, label, provider, model, base_url, credential_env, max_tokens,
             context_window, price_in, price_out, reasoning_effort, enabled, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (model_key) DO UPDATE SET
            label = EXCLUDED.label,
            provider = EXCLUDED.provider,
            model = EXCLUDED.model,
            base_url = EXCLUDED.base_url,
            credential_env = EXCLUDED.credential_env,
            max_tokens = EXCLUDED.max_tokens,
            context_window = EXCLUDED.context_window,
            price_in = EXCLUDED.price_in,
            price_out = EXCLUDED.price_out,
            reasoning_effort = EXCLUDED.reasoning_effort,
            enabled = EXCLUDED.enabled,
            updated_at = NOW()
        RETURNING *
        """,
        (
            key,
            str(payload.get("label") or key).strip()[:120],
            provider,
            model_name,
            base_url,
            credential_env,
            max(256, min(32768, _int(payload.get("max_tokens"), DEFAULT_MAX_TOKENS))),
            context_window,
            price_in,
            price_out,
            effort,
            bool(payload.get("enabled", True)),
        ),
    )
    if payload.get("make_default"):
        set_default_model(key)
    return _decorate_model(public(row or {}), row or {})


def delete_model(model_key: str) -> bool:
    removed = db.execute("DELETE FROM agent_models WHERE model_key=%s", (model_key,)) > 0
    if removed and default_model_key() == model_key:
        remaining = list_models(include_disabled=False)
        save_global({"default_model_key": remaining[0]["model_key"] if remaining else ""})
    return removed


def ensure_default_model() -> None:
    """Seed one profile from the environment (or the legacy settings row)."""
    try:
        existing = db.query("SELECT model_key FROM agent_models LIMIT 1")
    except Exception:  # noqa: BLE001
        return
    if existing:
        return
    legacy = load() or {}
    provider = str(legacy.get("provider") or "").strip().lower() or _env_provider()
    legacy_credential = str(legacy.get("credential_env") or "").strip()
    if legacy_credential:
        try:
            legacy_credential = validate_credential_env(legacy_credential)
        except ValueError:
            legacy_credential = ""
    save_model(
        "default",
        {
            "label": "默认",
            "provider": provider,
            "model": str(legacy.get("model") or "").strip()
            or os.getenv("AGENT_LLM_MODEL", "").strip(),
            "base_url": str(legacy.get("base_url") or "").strip()
            or os.getenv("AGENT_LLM_BASE_URL", "").strip(),
            "credential_env": legacy_credential,
            "max_tokens": _int(legacy.get("max_tokens"), DEFAULT_MAX_TOKENS),
            "enabled": True,
        },
    )
    save_global({"default_model_key": "default"})


def _api_key(credential_env: str, provider: str, *, allow_fallback: bool = True) -> str:
    """Resolve the key for one profile.

    A profile that names a variable uses that variable and nothing else; the
    old cross-provider fallback (a missing OPENAI key silently borrowing a
    DeepSeek one) is only kept for the legacy env-only path, where no named
    profile exists. A profile's key must never be swapped for another
    provider's secret.
    """
    named = str(credential_env or "").strip()
    explicit = os.getenv("AGENT_LLM_API_KEY", "").strip()
    if named and named != "AGENT_LLM_API_KEY":
        value = os.getenv(named, "").strip()
        if value:
            return value
        if not allow_fallback:
            return ""
    elif named == "AGENT_LLM_API_KEY" and explicit:
        return explicit
    if not allow_fallback:
        return explicit if not named else ""
    if explicit:
        return explicit
    for name in (
        DEFAULT_CREDENTIAL_ENV.get(provider, ""),
        "DEEPSEEK_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
    ):
        if not name:
            continue
        value = os.getenv(name, "").strip()
        if value:
            return value
    return ""


def api_key_for(credential_env: str, provider: str, *, allow_fallback: bool = True) -> str:
    """The key a profile uses: its own variable, else the provider's."""
    return _api_key(credential_env, provider, allow_fallback=allow_fallback)


def pick_model_key(model_key: str = "") -> str:
    """Explicit choice, else the default, else the first enabled profile."""
    if model_key:
        return model_key
    preferred = default_model_key()
    if preferred:
        return preferred
    rows = list_models(include_disabled=False)
    return str(rows[0]["model_key"]) if rows else ""


def effective(model_key: str = "") -> dict:
    """The profile actually in force, with env fallbacks already applied."""
    key = pick_model_key(model_key)
    row = get_model(key) if key else None
    if row is not None and not row.get("enabled", True):
        # A disabled profile is not selectable, even by an explicit key; fall
        # back to the default/first enabled profile.
        key = pick_model_key("")
        row = get_model(key) if key else None
    if key and row is None and key not in PROVIDERS:
        # A stored profile that was deleted or renamed: fall back to the first
        # enabled profile. A provider name (deepseek, openai, …) is not a
        # profile key and keeps its env-only meaning.
        key = pick_model_key("")
        row = get_model(key) if key else None
    globals_row = load() or {}

    provider = str((row or {}).get("provider") or "").strip().lower() or _env_provider()
    model = (
        str((row or {}).get("model") or "").strip()
        or os.getenv("AGENT_LLM_MODEL", "").strip()
        or DEFAULT_MODELS.get(provider, "")
    )
    base_url = (
        str((row or {}).get("base_url") or "").strip()
        or os.getenv("AGENT_LLM_BASE_URL", "").strip()
        or base_url_for(provider)
    ).rstrip("/")
    credential_env = (
        str((row or {}).get("credential_env") or "").strip()
        or os.getenv("AGENT_LLM_CREDENTIAL_ENV", "").strip()
        or DEFAULT_CREDENTIAL_ENV.get(provider, "")
    )
    api_key = _api_key(credential_env, provider, allow_fallback=not row)
    explicit_window = _int((row or {}).get("context_window"), 0)
    context_window = explicit_window
    if context_window <= 0:
        override = _int(os.getenv("AGENT_LLM_CONTEXT_WINDOW", "0"), 0)
        context_window = override or infer_context_window(model)
    price_in = float((row or {}).get("price_in") or 0)
    price_out = float((row or {}).get("price_out") or 0)
    if not price_in and not price_out:
        price_in, price_out = infer_price(model)
    return {
        "model_key": key,
        "label": str((row or {}).get("label") or key or provider),
        "provider": provider,
        "protocol": protocol_of(provider),
        "model": model,
        "base_url": base_url,
        "credential_env": credential_env,
        "api_key": api_key,
        "configured": bool(api_key) or not requires_key(provider),
        "requires_key": requires_key(provider),
        "max_tokens": _int(
            (row or {}).get("max_tokens") or os.getenv("AGENT_LLM_MAX_TOKENS", "8192"),
            DEFAULT_MAX_TOKENS,
        ),
        "context_window": context_window,
        "context_window_explicit": explicit_window > 0,
        "price_in": price_in,
        "price_out": price_out,
        "price_explicit": bool(
            float((row or {}).get("price_in") or 0) or float((row or {}).get("price_out") or 0)
        ),
        "reasoning_effort": str((row or {}).get("reasoning_effort") or "").strip().lower(),
        "max_steps": _int(
            globals_row.get("max_steps") or os.getenv("AGENT_LLM_MAX_STEPS", "16"),
            DEFAULT_MAX_STEPS,
        ),
        "turn_timeout": _int(
            globals_row.get("turn_timeout") or os.getenv("AGENT_LLM_TURN_TIMEOUT", "600"),
            DEFAULT_TURN_TIMEOUT,
        ),
        "monthly_token_budget": _int(
            globals_row.get("monthly_token_budget"), DEFAULT_MONTHLY_TOKEN_BUDGET
        ),
        "timeout": float(os.getenv("AGENT_LLM_TIMEOUT", "120")),
        "source": "db" if row else "env",
    }


def apply_model(profile: dict, model: str) -> dict:
    """Point a profile at another model id of the same provider.

    The window and the prices are inferred for the new model unless the
    profile states them explicitly, so picking "gpt-4o" instead of
    "gpt-4o-mini" reports the right context size.
    """
    name = str(model or "").strip()
    if not name or name == profile.get("model"):
        return profile
    updated = dict(profile)
    updated["model"] = name
    if not profile.get("context_window_explicit"):
        updated["context_window"] = infer_context_window(name)
    if not profile.get("price_explicit"):
        price_in, price_out = infer_price(name)
        updated["price_in"] = price_in
        updated["price_out"] = price_out
    return updated


def public(settings: dict | None = None) -> dict:
    """Everything except the key itself, for the Settings page."""
    resolved = dict(settings if settings is not None else effective())
    resolved.pop("api_key", None)
    return resolved


__all__ = [
    "DEFAULT_BASE_URLS",
    "DEFAULT_CREDENTIAL_ENV",
    "DEFAULT_MAX_STEPS",
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_MODELS",
    "DEFAULT_MONTHLY_TOKEN_BUDGET",
    "DEFAULT_TURN_TIMEOUT",
    "MODEL_CONTEXT_WINDOWS",
    "MODEL_PRICES",
    "PROVIDERS",
    "apply_model",
    "api_key_for",
    "default_model_key",
    "delete_model",
    "effective",
    "ensure_default_model",
    "estimate_cost",
    "get_model",
    "infer_context_window",
    "infer_price",
    "list_models",
    "load",
    "PROVIDER_CATALOG",
    "base_url_for",
    "pick_model_key",
    "prompt_cache_enabled",
    "requires_key",
    "protocol_of",
    "provider_catalog",
    "public",
    "save_global",
    "save_model",
    "set_default_model",
    "token_split",
    "validate_base_url",
    "validate_credential_env",
]
