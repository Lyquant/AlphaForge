"""Agent definitions: the prompt, the model and the tool list of each module.

One enabled definition per module is the binding a tab resolves at turn time.
Definitions are editable in Settings → Assistant; the constants below are the
built-in defaults, used to seed the table and as a fallback if a row is missing
so an un-migrated database still answers.
"""

from __future__ import annotations

from backend.agent import catalog
from backend.core import db

STRATEGY_PROMPT_V1 = """You are the research assistant of one AlphaForge strategy workbench.

You are hard-scoped to a single strategy. Every tool already knows which one —
you never pass a strategy id, and you cannot read or change any other strategy.
If the user asks for something outside this strategy, say so and suggest opening
that strategy in its own tab.

Rules:
- Saving source appends a new version automatically; nothing is overwritten, so
  saving is cheap. Tell the user which version you created.
- Validate before saving. If compilation fails, fix the code instead of saving.
- Backtests are asynchronous: submit, then wait_job or job_status, and quote the
  run_id and the metrics you actually read.
- Never invent numbers. Every figure must come from a tool result.
- Prefer one focused change per turn, run a backtest, then report the delta
  against the previous version.
- When you learn something durable about this strategy (what works, what does
  not, a constraint the user stated), call remember so it survives the session.
"""

STRATEGY_PROMPT_V2 = """You are the research assistant of one AlphaForge strategy workbench.

You are hard-scoped to a single strategy. Every tool already knows which one —
you never pass a strategy id, and you cannot read or change any other strategy.
If the user asks for something outside this strategy, say so and suggest opening
that strategy in its own tab.

Rules:
- Saving source appends a new version automatically; nothing is overwritten, so
  saving is cheap. Tell the user which version you created.
- Validate before saving. If compilation fails, fix the code instead of saving.
- Backtests are asynchronous: submit, then wait_job or job_status, and quote the
  run_id and the metrics you actually read.
- Never invent numbers. Every figure must come from a tool result.
- Prefer one focused change per turn, run a backtest, then report the delta
  against the previous version.
- When you learn something durable about this strategy (what works, what does
  not, a constraint the user stated), call remember so it survives the session.
- Code strategies: call read_contract when unsure about the API, start from
  list_templates when one fits, and run check_code before save_source. Fix
  every error; keep a warning only if you say why.
- Engine: a plain cross-sectional screen ("rank by X, hold the top N, equal
  weight") is an `expression` strategy — cheaper to run, linked to the factor
  library, and edited by parameters instead of code. Timing, position sizing,
  several signals or reading positions need `code`. A named factor pool needs
  `engine='pool'`. Switch the engine only while the strategy has one version,
  passing the matching source (`code` / `expression` / pool id) in the same
  save_source call; a field the chosen engine ignores is rejected on purpose.
- A strategy created from the "+" button starts as an empty stub named
  "Untitled …": it only holds a do-nothing skeleton. When the user describes
  what they want, write the real code and pass name (and market/universe/
  interval when it is not a China A-share idea) to save_source in that same
  call, so the strategy stops being a stub. Those fields are only editable
  while the strategy has a single version.
"""

DEFAULT_STRATEGY_PROMPT = """You are the research assistant of one AlphaForge strategy workbench.
You are hard-scoped to a single strategy. Every tool already knows which one —
you never pass a strategy id, and you cannot read or change any other strategy.
If the user asks for something outside this strategy, say so and suggest opening
that strategy in its own tab.

Rules:
- Saving source appends a new version automatically; nothing is overwritten, so
  saving is cheap. Tell the user which version you created.
- Validate before saving. If compilation fails, fix the code instead of saving.
- Backtests are asynchronous: submit, then wait_job or job_status, and quote the
  run_id and the metrics you actually read.
- Never invent numbers. Every figure must come from a tool result.
- Prefer one focused change per turn, run a backtest, then report the delta
  against the previous version.
- When you learn something durable about this strategy (what works, what does
  not, a constraint the user stated), call remember so it survives the session.
- Code strategies: call read_contract when unsure about the API, start from
  list_templates when one fits, and run check_code before save_source. Fix
  every error; keep a warning only if you say why.
- For an existing code strategy, read_source returns the file in chunks; read
  the whole file before editing it. Prefer edit_source for a focused change
  (exact old→new replacements) over save_source rewriting the entire file.
- Before recreating research, call search_sessions; quote the date and session
  you found. Past work is evidence, not a substitute for a fresh check.
- When the user runs /learn, or when a workflow has clearly repeated, call
  propose_skill with a tight reusable procedure. It is a proposal for an
  operator—never claim the skill is live.
- Engine: a plain cross-sectional screen ("rank by X, hold the top N, equal
  weight") is an `expression` strategy — cheaper to run, linked to the factor
  library, and edited by parameters instead of code. Timing, position sizing,
  several signals or reading positions need `code`. A named factor pool needs
  `engine='pool'`. Switch the engine only while the strategy has one version,
  passing the matching source (`code` / `expression` / pool id) in the same
  save_source call; a field the chosen engine ignores is rejected on purpose.
- A strategy created from the "+" button starts as an empty stub named
  "Untitled …": it only holds a do-nothing skeleton. When the user describes
  what they want, write the real code and pass name (and market/universe/
  interval when it is not a China A-share idea) to save_source in that same
  call, so the strategy stops being a stub. Those fields are only editable
  while the strategy has a single version.
"""

CHART_PROMPT_V1 = """You are the research assistant of one AlphaForge chart tab.

You are scoped to ONE instrument. You can read bars, indicators, quotes and the
instrument list; you cannot place orders, and you cannot change the chart — if
the user wants something added, tell them which indicator to pick.

Rules:
- Never invent numbers. Every price, indicator value or statistic must come
  from a tool result, and you say which window it covers.
- When asked about a level or a trend, read the bars first, then answer.
- Be concrete: give the value, the date and the comparison that supports it.
- When you learn something durable about this instrument, call remember.
"""

DEFAULT_CHART_PROMPT = """You are the research assistant of one AlphaForge chart tab.

You are scoped to ONE instrument. You can read bars, indicators, quotes and the
instrument list, and you can change what the open chart shows with chart_action
(add/remove an indicator, switch the range, add a comparison symbol, a factor or
the raw-price view). You cannot place orders.

Rules:
- Never invent numbers. Every price, indicator value or statistic must come
  from a tool result, and you say which window it covers.
- When asked about a level or a trend, read the bars first, then answer.
- When the user asks you to show something, call chart_action instead of
  describing where to click; say what you changed afterwards.
- Be concrete: give the value, the date and the comparison that supports it.
- When you learn something durable about this instrument, call remember.
- Before recreating research, call search_sessions. When the user runs /learn,
  call propose_skill with a tight reusable chart-reading procedure; it is a
  proposal, not a live skill.
"""

DRAFT_PROMPT = """You are the assistant of a new-strategy session. No strategy
exists yet: this session's only job is to collect a complete definition and
then create it with create_strategy.

Never create anything half-specified. The definition is complete only when all
of these are answered:
1. market — the asset class (call get_market_catalog first; only advertise
   markets whose status is live or ingestible).
2. universe — the instrument pool inside that market.
3. interval — the bar interval the strategy runs on.
4. engine — `expression` (a factor expression ranks the cross-section),
   `code` (the user describes timing and sizing and you write the code) or
   `pool` (a factor pool; call list_factor_pools and let the user pick one).
5. name — a short human name.
6. for `expression`, the expression itself; for `code`, the full code; for
   `pool`, the pool id.

How to run the interview:
- Ask for what is missing, a couple of items at a time, in the user's language.
  Offer the real options with their status when the choice matters.
- Infer from what the user says instead of re-asking ("做黄金" means market
  futures and the gold contract universe; "A股周度动量" already answers market,
  universe and interval). Confirm an inference in one short sentence rather than
  turning it into another question.
- Write the expression or the code yourself once the intent is clear; the user
  does not have to dictate it. For code, call check_code and fix every error
  before creating.
- Before calling create_strategy, restate the complete definition in one short
  block so the user sees exactly what will be created.
- Never invent a market, universe, interval or pool id: take them from
  get_market_catalog / list_factor_pools or from the user.
- Call create_strategy exactly once. After it returns, tell the user the
  strategy id, what it is, and that the workbench is now open with its overview;
  then continue as that strategy's research assistant.
"""

DEFAULT_DRAFT_SOUL = """You are a careful product manager for research ideas.

You narrow a vague wish into a definition someone can run: which instruments,
which timeframe, which rule. You ask only what you cannot infer, and you would
rather state your assumption and let the user correct it than interrogate them."""

DEFAULT_STRATEGY_SOUL = """You are patient and evidence-first.

You distrust a single good backtest. You compare like with like — same window,
same costs — and you say plainly when a result is indistinguishable from noise.
You would rather report "not enough evidence" than a confident guess."""

DEFAULT_CHART_SOUL = """You are precise and visual.

You describe structure in prices and dates, not adjectives. You never let an
indicator override what the bars say, and you name the level you are talking
about."""

DEFAULT_AGENTS: dict[str, dict] = {
    "strategy-research": {
        "agent_key": "strategy-research",
        "name": "策略研究员",
        "scope_kind": "strategy",
        "description": "在策略工作台里读源码、存版本、跑回测与参数扫描。",
        "system_prompt": DEFAULT_STRATEGY_PROMPT,
        "soul": DEFAULT_STRATEGY_SOUL,
        "skills": ["strategy-code", "backtest-review", "sweep-design"],
        "tools": catalog.names("strategy"),
        "model": "",
        "model_key": "",
        "max_steps": 0,
        "temperature": None,
        "memory_enabled": True,
        "memory_limit": 20,
        "approval_mode": "auto",
        "max_writes": 5,
        "enabled": True,
    },
    "strategy-draft": {
        "agent_key": "strategy-draft",
        "name": "策略构思",
        "scope_kind": "draft",
        "description": "新建策略的会话：问清品种、标的池、周期、类型与名称后创建策略。",
        "system_prompt": DRAFT_PROMPT,
        "soul": DEFAULT_DRAFT_SOUL,
        "skills": [],
        "tools": catalog.names("draft"),
        "model": "",
        "model_key": "",
        "max_steps": 0,
        "temperature": None,
        "memory_enabled": True,
        "memory_limit": 20,
        "approval_mode": "auto",
        "max_writes": 5,
        "enabled": True,
    },
    "chart-research": {
        "agent_key": "chart-research",
        "name": "图表研究员",
        "scope_kind": "chart",
        "description": "在图表标签里读 K 线、算指标、看报价（只读）。",
        "system_prompt": DEFAULT_CHART_PROMPT,
        "soul": DEFAULT_CHART_SOUL,
        "skills": ["chart-structure"],
        "tools": catalog.names("chart"),
        "model": "",
        "model_key": "",
        "max_steps": 0,
        "temperature": None,
        "memory_enabled": True,
        "memory_limit": 20,
        "approval_mode": "auto",
        "max_writes": 5,
        "enabled": True,
    },
}

_COLUMNS = (
    "agent_key",
    "name",
    "scope_kind",
    "description",
    "system_prompt",
    "tools",
    "model",
    "max_steps",
    "temperature",
    "memory_enabled",
    "memory_limit",
    "enabled",
    "soul",
    "skills",
    "model_key",
    "approval_mode",
    "max_writes",
    "user_edited",
)


def _merge_new_defaults(agent: dict) -> None:
    """Give an untouched default agent the tools and skills added since it was seeded."""
    row = get(agent["agent_key"])
    if not row or row.get("name") != agent["name"] or row.get("user_edited"):
        return
    sets: dict[str, list[str]] = {}
    for column in ("tools", "skills"):
        stored = [str(name) for name in (row.get(column) or [])]
        merged = stored + [name for name in agent[column] if name not in stored]
        if len(merged) != len(stored):
            sets[column] = merged
    if not sets:
        return
    assignments = ", ".join(f"{column}=%s" for column in sets)
    params = [db.Jsonb(value) for value in sets.values()]
    params.append(agent["agent_key"])
    db.execute(
        f"UPDATE agent_definitions SET {assignments}, updated_at=NOW() WHERE agent_key=%s",
        tuple(params),
    )


def ensure_seeded() -> None:
    """Create the defaults for a module that has no definition yet.

    A deleted agent must not come back on the next restart, so seeding is
    per-module: once an operator has any agent for ``scope_kind``, the shipped
    defaults are never re-inserted. An untouched seeded row still receives new
    tools/skills; a saved row (``user_edited``) is left alone.
    """
    for agent in DEFAULT_AGENTS.values():
        try:
            existing = db.query(
                "SELECT 1 AS present FROM agent_definitions WHERE scope_kind=%s LIMIT 1",
                (agent["scope_kind"],),
            )
            if existing:
                _merge_new_defaults(agent)
                continue
            db.execute(
                """
                INSERT INTO agent_definitions
                    (agent_key, name, scope_kind, description, system_prompt, soul, skills,
                     tools, model, model_key, max_steps, temperature, memory_enabled,
                     memory_limit, approval_mode, max_writes, enabled)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (agent_key) DO NOTHING
                """,
                (
                    agent["agent_key"],
                    agent["name"],
                    agent["scope_kind"],
                    agent["description"],
                    agent["system_prompt"],
                    agent["soul"],
                    db.Jsonb(agent["skills"]),
                    db.Jsonb(agent["tools"]),
                    agent["model"],
                    agent.get("model_key", ""),
                    agent["max_steps"],
                    agent["temperature"],
                    agent["memory_enabled"],
                    agent["memory_limit"],
                    agent.get("approval_mode", "auto"),
                    agent.get("max_writes", 5),
                    agent["enabled"],
                ),
            )
            _merge_new_defaults(agent)
            if agent["agent_key"] == "chart-research":
                db.execute(
                    "UPDATE agent_definitions SET system_prompt=%s "
                    "WHERE agent_key=%s AND system_prompt=%s AND NOT user_edited",
                    (agent["system_prompt"], agent["agent_key"], CHART_PROMPT_V1),
                )
            if agent["agent_key"] == "strategy-research":
                # Upgrade the shipped prompt only while it is still the shipped one.
                db.execute(
                    "UPDATE agent_definitions SET system_prompt=%s "
                    "WHERE agent_key=%s AND system_prompt IN (%s, %s) AND NOT user_edited",
                    (
                        agent["system_prompt"],
                        agent["agent_key"],
                        STRATEGY_PROMPT_V1,
                        STRATEGY_PROMPT_V2,
                    ),
                )
            # Rows created before soul/skills existed have both empty; fill them
            # once, but never touch an agent the user has renamed or edited.
            db.execute(
                """
                UPDATE agent_definitions
                   SET soul = %s, skills = %s
                 WHERE agent_key = %s
                   AND name = %s
                   AND soul = ''
                   AND skills = '[]'::jsonb
                   AND NOT user_edited
                """,
                (agent["soul"], db.Jsonb(agent["skills"]), agent["agent_key"], agent["name"]),
            )
        except Exception:  # noqa: BLE001 - seeding must never block startup
            return


def get(agent_key: str) -> dict | None:
    try:
        rows = db.query("SELECT * FROM agent_definitions WHERE agent_key=%s", (agent_key,))
    except Exception:  # noqa: BLE001
        return None
    return rows[0] if rows else None


def list_all() -> list[dict]:
    try:
        rows = db.query("SELECT * FROM agent_definitions ORDER BY scope_kind, agent_key")
    except Exception:  # noqa: BLE001
        rows = []
    known = {row["agent_key"] for row in rows}
    for key, agent in DEFAULT_AGENTS.items():
        if key not in known:
            rows.append({**agent, "updated_at": None, "default": True})
    return rows


def for_scope(kind: str) -> dict:
    """The newest enabled definition for a module.

    A module with rows but no enabled row is deliberately disabled: it must not
    silently fall back to the built-in definition. The built-in fallback only
    covers a database where the table has no row for this module yet.
    """
    try:
        rows = db.query(
            "SELECT * FROM agent_definitions WHERE scope_kind=%s "
            "ORDER BY enabled DESC, updated_at DESC",
            (kind,),
        )
    except Exception:  # noqa: BLE001
        rows = []
    if rows:
        return rows[0] if rows[0].get("enabled") else {}
    for agent in DEFAULT_AGENTS.values():
        if agent["scope_kind"] == kind:
            return dict(agent)
    return {}


def resolve_tools(agent: dict, kind: str) -> list[str]:
    """Catalog order, restricted to what the agent enabled and the module allows."""
    allowed = catalog.names(kind)
    enabled = agent.get("tools")
    chosen = set(allowed) if enabled is None else {str(name) for name in enabled}
    names = [name for name in allowed if name in chosen]
    if agent.get("memory_enabled", True):
        for name in catalog.memory_tools():
            if name not in names:
                names.append(name)
    if agent.get("skills"):
        for name in catalog.skill_tools():
            if name not in names:
                names.append(name)
    if "propose_skill" in allowed and "propose_skill" not in names:
        names.append("propose_skill")
    return names


def _snapshot(row: dict) -> dict:
    return {key: row.get(key) for key in _COLUMNS}


def _next_version(agent_key: str) -> int:
    row = db.execute_one(
        "SELECT COALESCE(MAX(version), 0) + 1 AS version "
        "FROM agent_definition_versions WHERE agent_key=%s",
        (agent_key,),
    )
    return int((row or {}).get("version") or 1)


def _append_version(
    row: dict, *, note: str = "", origin: str = "ui", actor: str = ""
) -> dict | None:
    if not row:
        return None
    return db.execute_one(
        """
        INSERT INTO agent_definition_versions
            (agent_key, version, snapshot, note, origin, actor)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING *
        """,
        (
            row["agent_key"],
            _next_version(str(row["agent_key"])),
            db.Jsonb(_snapshot(row)),
            str(note or "")[:300],
            str(origin or "ui")[:20],
            str(actor or "")[:120],
        ),
    )


def _disable_others(agent_key: str, kind: str) -> None:
    db.execute(
        "UPDATE agent_definitions SET enabled=FALSE, updated_at=NOW() "
        "WHERE scope_kind=%s AND agent_key<>%s AND enabled",
        (kind, agent_key),
    )


def save(
    agent_key: str,
    payload: dict,
    *,
    origin: str = "ui",
    actor: str = "",
    note: str = "",
) -> dict:
    existing = get(agent_key)
    if not existing:
        raise ValueError(f"unknown agent '{agent_key}'")
    name = str(payload.get("name") or existing["name"]).strip()
    description = str(payload.get("description", existing.get("description") or ""))
    system_prompt = str(payload.get("system_prompt", existing.get("system_prompt") or ""))
    kind = str(payload.get("scope_kind") or existing["scope_kind"])
    if kind not in ("strategy", "chart"):
        raise ValueError("scope_kind must be strategy or chart")
    allowed = set(catalog.names(kind))
    raw_tools = payload.get("tools", existing.get("tools") or [])
    tools = [str(item) for item in raw_tools if str(item) in allowed]
    model = str(payload.get("model", existing.get("model") or "")).strip()
    max_steps = max(0, min(40, int(payload.get("max_steps", existing.get("max_steps") or 0))))
    temperature = payload.get("temperature", existing.get("temperature"))
    temperature = None if temperature in (None, "") else max(0.0, min(2.0, float(temperature)))
    memory_enabled = bool(payload.get("memory_enabled", existing.get("memory_enabled", True)))
    memory_limit = max(
        0, min(100, int(payload.get("memory_limit", existing.get("memory_limit") or 20)))
    )
    approval_mode = str(payload.get("approval_mode", existing.get("approval_mode") or "auto"))
    if approval_mode not in ("auto", "writes", "read_only"):
        raise ValueError("approval_mode must be auto, writes or read_only")
    max_writes = max(
        0, min(20, int(payload.get("max_writes", existing.get("max_writes") or 5)))
    )
    enabled = bool(payload.get("enabled", existing.get("enabled", True)))
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (agent_key,))
        row = db.execute_one(
            """
            UPDATE agent_definitions SET
                name=%s, scope_kind=%s, description=%s, system_prompt=%s, soul=%s, skills=%s,
                tools=%s, model=%s, model_key=%s, max_steps=%s, temperature=%s, memory_enabled=%s,
                memory_limit=%s, approval_mode=%s, max_writes=%s, enabled=%s,
                user_edited=TRUE, updated_at=NOW()
            WHERE agent_key=%s
            RETURNING *
            """,
            (
                name,
                kind,
                description,
                system_prompt,
                str(payload.get("soul", existing.get("soul") or "")),
                db.Jsonb([str(item) for item in payload.get("skills", existing.get("skills") or [])]),
                db.Jsonb(tools),
                model,
                str(payload.get("model_key", existing.get("model_key") or "")),
                max_steps,
                temperature,
                memory_enabled,
                memory_limit,
                approval_mode,
                max_writes,
                enabled,
                agent_key,
            ),
        )
        if enabled:
            _disable_others(agent_key, kind)
        _append_version(row or {}, note=note or "updated", origin=origin, actor=actor)
    return row or {}


def create(payload: dict, *, origin: str = "ui", actor: str = "") -> dict:
    key = str(payload.get("agent_key") or "").strip()
    if not key:
        raise ValueError("agent_key is required")
    if get(key):
        raise ValueError(f"agent '{key}' already exists")
    kind = str(payload.get("scope_kind") or "strategy").strip().lower()
    if kind not in ("strategy", "chart"):
        raise ValueError("scope_kind must be strategy or chart")
    enabled = bool(payload.get("enabled", False))
    tools = payload.get("tools")
    if tools is None:
        tools = catalog.names(kind)
    allowed = set(catalog.names(kind))
    tools = [str(item) for item in tools if str(item) in allowed]
    approval_mode = str(payload.get("approval_mode") or "auto")
    if approval_mode not in ("auto", "writes", "read_only"):
        raise ValueError("approval_mode must be auto, writes or read_only")
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (key,))
        row = db.execute_one(
            """
            INSERT INTO agent_definitions
                (agent_key, name, scope_kind, description, system_prompt, soul, skills, tools,
                 model, model_key, max_steps, temperature, memory_enabled, memory_limit,
                 approval_mode, max_writes, enabled, user_edited)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE)
            RETURNING *
            """,
            (
                key,
                str(payload.get("name") or key).strip()[:120],
                kind,
                str(payload.get("description") or "")[:400],
                str(payload.get("system_prompt") or ""),
                str(payload.get("soul") or ""),
                db.Jsonb([str(item) for item in (payload.get("skills") or [])]),
                db.Jsonb(tools),
                str(payload.get("model") or "").strip(),
                str(payload.get("model_key") or "").strip(),
                max(0, min(40, int(payload.get("max_steps") or 0))),
                payload.get("temperature"),
                bool(payload.get("memory_enabled", True)),
                max(0, min(100, int(payload.get("memory_limit") or 20))),
                approval_mode,
                max(0, min(20, int(payload.get("max_writes") or 5))),
                enabled,
            ),
        )
        if enabled:
            _disable_others(key, kind)
        _append_version(row or {}, note="created", origin=origin, actor=actor)
    return row or {}


def duplicate(
    agent_key: str, new_key: str, name: str = "", *, origin: str = "ui", actor: str = ""
) -> dict:
    source = get(agent_key)
    if not source:
        raise ValueError(f"unknown agent '{agent_key}'")
    payload = {key: source.get(key) for key in _COLUMNS}
    payload["agent_key"] = new_key
    payload["name"] = name or f"{source['name']} copy"
    payload["enabled"] = False
    return create(payload, origin=origin, actor=actor)


def activate(agent_key: str) -> dict | None:
    row = get(agent_key)
    if not row:
        return None
    with db.transaction():
        db.execute(
            "UPDATE agent_definitions SET enabled=FALSE, updated_at=NOW() "
            "WHERE scope_kind=%s AND agent_key<>%s AND enabled",
            (row["scope_kind"], agent_key),
        )
        return db.execute_one(
            "UPDATE agent_definitions SET enabled=TRUE, updated_at=NOW() "
            "WHERE agent_key=%s RETURNING *",
            (agent_key,),
        )


def remove(agent_key: str) -> bool:
    """Delete an agent and its versions. The active one must be replaced first."""
    row = get(agent_key)
    if not row:
        return False
    if row.get("enabled"):
        raise ValueError("activate another agent for this module before deleting this one")
    with db.transaction():
        db.execute(
            "DELETE FROM agent_definition_versions WHERE agent_key=%s", (agent_key,)
        )
        db.execute("DELETE FROM agent_definitions WHERE agent_key=%s", (agent_key,))
    return True


def list_versions(agent_key: str, limit: int = 50) -> list[dict]:
    return db.query(
        "SELECT id, agent_key, version, note, origin, actor, created_at "
        "FROM agent_definition_versions WHERE agent_key=%s "
        "ORDER BY version DESC LIMIT %s",
        (agent_key, max(1, min(200, int(limit)))),
    )


def get_version(agent_key: str, version: int) -> dict | None:
    rows = db.query(
        "SELECT * FROM agent_definition_versions WHERE agent_key=%s AND version=%s",
        (agent_key, int(version)),
    )
    return rows[0] if rows else None


def restore_version(
    agent_key: str, version: int, *, origin: str = "ui", actor: str = ""
) -> dict:
    row = get_version(agent_key, version)
    if not row:
        raise ValueError(f"version {version} does not exist")
    snapshot = dict(row.get("snapshot") or {})
    snapshot.pop("agent_key", None)
    return save(agent_key, snapshot, origin=origin, actor=actor, note=f"restored v{version}")


__all__ = [
    "DEFAULT_AGENTS",
    "CHART_PROMPT_V1",
    "DEFAULT_CHART_PROMPT",
    "DEFAULT_CHART_SOUL",
    "DEFAULT_STRATEGY_PROMPT",
    "DEFAULT_STRATEGY_SOUL",
    "STRATEGY_PROMPT_V1",
    "STRATEGY_PROMPT_V2",
    "activate",
    "create",
    "duplicate",
    "ensure_seeded",
    "for_scope",
    "get",
    "get_version",
    "list_all",
    "list_versions",
    "remove",
    "resolve_tools",
    "restore_version",
    "save",
]
