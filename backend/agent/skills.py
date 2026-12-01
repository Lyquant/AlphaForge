"""Skills: instruction packs an agent loads on demand.

The system prompt carries only the skill index (name + one line + how to load
it); the body comes back from the `use_skill` tool. That is the same
progressive-disclosure shape a standard agent uses: the context stays small
until a skill is actually needed.
"""

from __future__ import annotations

from backend.core import db

DEFAULT_SKILLS: dict[str, dict] = {
    "strategy-code": {
        "skill_key": "strategy-code",
        "name": "策略代码规范",
        "description": "写或改策略代码前先加载：API 契约、项目规范、检查清单与常见错误。",
        "scope_kind": "strategy",
        "content": """Writing strategy code in this project.

Shape
- engine=code has two optional entrypoints: initialize(context) and
  handle_data(context, data). Declare in initialize what the step needs.
- numpy/pandas are NOT importable (the AST whitelist blocks them). Use
  get_history / get_indicator / get_factor, which hand you pandas frames.
- Daily bars only, long-only. order_target_percent(symbol, weight) takes a
  weight in [0, 1]; weights across symbols should sum to <= 1.

initialize(context)
- context.set_universe([...]) before anything places an order.
- context.subscribe(frequency="1d", fields=[...]).
- context.set_warmup(n) whenever the step calls get_history/get_indicator.
- context.run_daily() / run_weekly() / run_monthly() if there is no handle_data.
- context.use_indicator(key, params) / use_factor(name) / use_pool(id, version)
  declare library inputs; undeclared calls return empty frames.

Per step
- Compute targets only; the engine reads the signal at the close and fills at
  the next open.
- g and child state do NOT persist between steps. Rebuild state from context
  and get_position(symbol).
- Keep handle_data short: compute, then order.

House style
- 100-column lines, double quotes, no bare except, named helpers instead of one
  long function, a comment only where the WHY is non-obvious.

Before saving
1. read_contract() when unsure about a context method.
2. list_templates(key=…) and start from one when it fits.
3. check_code(code) — fix every error; keep a warning only if you say why.
4. For an existing file, read_source() in chunks; prefer edit_source() with
   exact old→new replacements over rewriting the whole file with save_source.

Common failures
- "defines neither handle_data nor a scheduled callback" → add handle_data or
  context.run_daily().
- empty history → missing set_warmup, or the symbol is not in the universe.
- no trades → weight 0, or the universe resolved empty for the window.
- import errors → pandas/numpy are blocked by the AST whitelist.""",
        "enabled": True,
    },
    "backtest-review": {
        "skill_key": "backtest-review",
        "name": "回测复盘",
        "description": "按固定顺序读一次回测：窗口、成本、换手、回撤，并与上一版对比。",
        "scope_kind": "strategy",
        "content": """Reading a backtest, in this order:
1. Window and data — start/end, whether the instrument actually traded, and how
   many bars the strategy saw. A result outside the stored data is not a result.
2. Costs — commission, stamp duty and slippage in the run's spec. A high-turnover
   strategy that looks profitable at zero cost is not profitable.
3. Return vs benchmark — total return, excess, beta, alpha. Say whether the
   return is the strategy or the market.
4. Risk — max drawdown, volatility, Calmar. Compare drawdown to the return: a
   strategy that earns 20% with a 40% drawdown is a different product.
5. Turnover and holdings — average holdings vs the selection cap, and whether
   the strategy is actually rebalancing or just holding.
6. Delta vs the previous version — same window, same costs. If the windows
   differ, say so before comparing; a better number over a different period is
   not evidence.
Always cite run_id and source_version.""",
        "enabled": True,
    },
    "sweep-design": {
        "skill_key": "sweep-design",
        "name": "参数扫描设计",
        "description": "一次只扫一个有意义的维度，控制次数，避免把噪声当信号。",
        "scope_kind": "strategy",
        "content": """Designing a parameter sweep:
- One dimension at a time, three to five values. A full grid multiplies cost and
  hides which parameter did the work.
- Keep the window and costs fixed across the sweep; otherwise the comparison is
  meaningless.
- Sweep a parameter the strategy's logic actually depends on (lookback,
  rebalance, selection size), not a cosmetic one.
- After the sweep, report the shape, not just the best point: monotone, plateau
  or noise. A single spike is a warning, not a finding.
- Compare the best combination against the baseline on the same window before
  recommending a save.""",
        "enabled": True,
    },
    "chart-structure": {
        "skill_key": "chart-structure",
        "name": "图表结构",
        "description": "按结构读图：摆动高低点、趋势/区间、量能、指标确认。",
        "scope_kind": "chart",
        "content": """Reading a chart:
1. Read the bars first (get_bars). Identify the last two swing highs and swing
   lows; state them as prices with dates.
2. Classify: uptrend, downtrend or range — by whether the swings are rising,
   falling, or overlapping.
3. Volume: is the move backed by expanding volume, or drifting on thin volume?
4. Indicators confirm or contradict the structure; quote their latest values and
   say which they do. Never let an indicator replace the price structure.
5. Answer with levels, not adjectives: 'support 3,430 (2026-11-21 low)', not
   'strong support'.""",
        "enabled": True,
    },
}

_COLUMNS = ("skill_key", "name", "description", "scope_kind", "content", "enabled", "deleted")


def _has_any() -> bool:
    try:
        return bool(db.query("SELECT 1 AS present FROM agent_skills LIMIT 1"))
    except Exception:  # noqa: BLE001
        return False


def ensure_seeded() -> None:
    for skill in DEFAULT_SKILLS.values():
        try:
            db.execute(
                """
                INSERT INTO agent_skills
                    (skill_key, name, description, scope_kind, content, enabled)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (skill_key) DO NOTHING
                """,
                (
                    skill["skill_key"],
                    skill["name"],
                    skill["description"],
                    skill["scope_kind"],
                    skill["content"],
                    skill["enabled"],
                ),
            )
        except Exception:  # noqa: BLE001 - seeding must never block startup
            return


def list_all() -> list[dict]:
    try:
        rows = db.query(
            "SELECT * FROM agent_skills WHERE NOT deleted ORDER BY scope_kind, skill_key"
        )
    except Exception:  # noqa: BLE001
        rows = []
    if rows:
        return rows
    if _has_any():
        # Every row was intentionally removed; do not resurrect the defaults.
        return []
    return [{**skill, "default": True, "updated_at": None} for skill in DEFAULT_SKILLS.values()]


def get(skill_key: str) -> dict | None:
    try:
        rows = db.query(
            "SELECT * FROM agent_skills WHERE skill_key=%s AND NOT deleted", (skill_key,)
        )
    except Exception:  # noqa: BLE001
        return None
    if rows:
        return rows[0]
    if _has_any():
        return None
    return DEFAULT_SKILLS.get(skill_key)


def save(skill_key: str, payload: dict) -> dict:
    key = str(skill_key or "").strip()
    if not key:
        raise ValueError("skill key is required")
    name = str(payload.get("name") or key).strip()[:120]
    description = str(payload.get("description") or "")[:400]
    scope_kind = str(payload.get("scope_kind") or "any").strip().lower()
    if scope_kind not in ("strategy", "chart", "any"):
        raise ValueError("scope_kind must be strategy, chart or any")
    content = str(payload.get("content") or "")[:20000]
    enabled = bool(payload.get("enabled", True))
    row = db.execute_one(
        """
        INSERT INTO agent_skills
            (skill_key, name, description, scope_kind, content, enabled, deleted, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, FALSE, NOW())
        ON CONFLICT (skill_key) DO UPDATE SET
            name = EXCLUDED.name,
            description = EXCLUDED.description,
            scope_kind = EXCLUDED.scope_kind,
            content = EXCLUDED.content,
            enabled = EXCLUDED.enabled,
            deleted = FALSE,
            updated_at = NOW()
        RETURNING *
        """,
        (key, name, description, scope_kind, content, enabled),
    )
    return row or {}


def remove(skill_key: str) -> bool:
    """Delete a skill without letting the next startup seed it back."""
    return (
        db.execute(
            "UPDATE agent_skills SET deleted=TRUE, enabled=FALSE, updated_at=NOW() "
            "WHERE skill_key=%s AND NOT deleted",
            (skill_key,),
        )
        > 0
    )


def for_agent(agent: dict, kind: str) -> list[dict]:
    """The enabled skills the agent lists and this module may use."""
    keys = [str(key) for key in (agent.get("skills") or [])]
    if not keys:
        return []
    rows = []
    for key in keys:
        skill = get(key)
        if not skill or not skill.get("enabled", True):
            continue
        if skill.get("scope_kind") not in (kind, "any"):
            continue
        rows.append(skill)
    return rows


def index_block(skills: list[dict]) -> str:
    if not skills:
        return ""
    lines = [
        f"- {skill['skill_key']} — {skill.get('name') or skill['skill_key']}: "
        f"{skill.get('description') or ''}".rstrip()
        for skill in skills
    ]
    return (
        "Skills you can load with use_skill(<key>) when they apply:\n" + "\n".join(lines)
    )


__all__ = [
    "DEFAULT_SKILLS",
    "ensure_seeded",
    "for_agent",
    "get",
    "index_block",
    "list_all",
    "remove",
    "save",
]
