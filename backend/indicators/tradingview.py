"""The TradingView indicator library, imported.

Two sources are captured into ``tradingview_popular.json`` and seeded into
``tradingview_scripts``:

- the desktop client's standard catalogues — 143 built-in indicators and 45
  candlestick patterns, the scripts its indicator dialog inserts;
- the community lists it ranks — the all-time most popular 50 and the current
  trending 50, with their metadata and Pine source where the author published it.

These entries are references, not computations: a script is Pine, while this
module computes TDX-flavoured indicators in ``compute.py``. The two languages
are deliberately kept apart, so a TradingView script is shown but never run.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from backend.core import db
from backend.indicators import tradingview_ports

_DATA = Path(__file__).with_name("tradingview_popular.json")

SOURCE = "tradingview.com (pine-facade list + pubscripts-library)"

LISTS = (
    ("standard", "TradingView · Built-in"),
    ("candlestick", "TradingView · Candlestick patterns"),
    ("top", "TradingView · Most popular"),
    ("trending", "TradingView · Trending"),
)

_BUILTIN_KINDS = ("standard", "candlestick")

_META_COLUMNS = """
    script_key, name, title, short_name, author, likes, kind, is_strategy, access,
    script_id, version, image_id, url, catalog_kind, top_rank, trending_rank,
    builtin_rank, captured_at, (pine_source <> '') AS has_source
"""

_SEED_SQL = """
    INSERT INTO tradingview_scripts (
        script_key, name, title, short_name, author, likes, kind, is_strategy, access,
        script_id, version, image_id, url, pine_source, catalog_kind,
        top_rank, trending_rank, builtin_rank, captured_at
    ) VALUES %s
    ON CONFLICT (script_key) DO UPDATE SET
        name = EXCLUDED.name,
        title = EXCLUDED.title,
        short_name = EXCLUDED.short_name,
        author = EXCLUDED.author,
        likes = EXCLUDED.likes,
        kind = EXCLUDED.kind,
        is_strategy = EXCLUDED.is_strategy,
        access = EXCLUDED.access,
        script_id = EXCLUDED.script_id,
        version = EXCLUDED.version,
        image_id = EXCLUDED.image_id,
        url = EXCLUDED.url,
        pine_source = EXCLUDED.pine_source,
        catalog_kind = EXCLUDED.catalog_kind,
        top_rank = EXCLUDED.top_rank,
        trending_rank = EXCLUDED.trending_rank,
        builtin_rank = EXCLUDED.builtin_rank,
        captured_at = EXCLUDED.captured_at
"""


@lru_cache(maxsize=1)
def _snapshot() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(_DATA.read_text(encoding="utf-8")))


def _row_meta(row: dict[str, Any]) -> dict[str, Any]:
    lists: list[str] = []
    ranks: dict[str, int] = {}
    if row.get("top_rank") is not None:
        lists.append("top")
        ranks["top"] = int(row["top_rank"])
    if row.get("trending_rank") is not None:
        lists.append("trending")
        ranks["trending"] = int(row["trending_rank"])
    catalog_kind = row.get("catalog_kind") or "community"
    if catalog_kind in _BUILTIN_KINDS:
        lists.append(catalog_kind)
        if row.get("builtin_rank") is not None:
            ranks[catalog_kind] = int(row["builtin_rank"])
    port_key = tradingview_ports.resolve(str(row["script_key"]), str(row["name"]), catalog_kind)
    return {
        "key": row["script_key"],
        "name": row["name"],
        "title": row.get("title") or "",
        "short_name": row.get("short_name") or row["name"],
        "author": row.get("author") or "",
        "likes": int(row.get("likes") or 0),
        "kind": row.get("kind") or "study",
        "is_strategy": bool(row.get("is_strategy")),
        "access": row.get("access"),
        "script_id": row.get("script_id") or "",
        "version": row.get("version") or "",
        "image_id": row.get("image_id") or "",
        "url": row.get("url") or "",
        "catalog_kind": catalog_kind,
        "lists": lists,
        "ranks": ranks,
        "has_source": bool(row.get("has_source")),
        "port_key": port_key,
        "computable": port_key is not None,
    }


def _catalog_from_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    metas = {row["script_key"]: _row_meta(row) for row in rows}
    captured = None
    for row in rows:
        value = row.get("captured_at")
        if value is not None:
            captured = value.isoformat() if hasattr(value, "isoformat") else str(value)
            break
    ranked: dict[str, list[dict[str, Any]]] = {key: [] for key, _ in LISTS}
    for row in rows:
        if row.get("top_rank") is not None:
            ranked["top"].append(row)
        if row.get("trending_rank") is not None:
            ranked["trending"].append(row)
        catalog_kind = row.get("catalog_kind")
        if catalog_kind in _BUILTIN_KINDS:
            ranked[catalog_kind].append(row)
    ranked["top"].sort(key=lambda row: row["top_rank"])
    ranked["trending"].sort(key=lambda row: row["trending_rank"])
    for kind in _BUILTIN_KINDS:
        ranked[kind].sort(key=lambda row: row.get("builtin_rank") or 0)
    return {
        "source": SOURCE,
        "captured_at": captured or "",
        "total": len(rows),
        "storage": "database",
        "lists": [
            {
                "key": key,
                "label": label,
                "count": len(ranked[key]),
                "scripts": [metas[row["script_key"]] for row in ranked[key]],
            }
            for key, label in LISTS
        ],
    }


def _catalog_from_snapshot() -> dict[str, Any]:
    data = _snapshot()
    scripts = data.get("scripts", {})
    ranked = data.get("lists", {})

    def meta(item: str) -> dict[str, Any]:
        script = scripts[item]
        port_key = tradingview_ports.resolve(
            item, script.get("name") or "", script.get("catalog_kind") or "community"
        )
        return {key: value for key, value in script.items() if key != "pine_source"} | {
            "has_source": bool(script.get("pine_source")),
            "port_key": port_key,
            "computable": port_key is not None,
        }

    return {
        "source": data.get("source", SOURCE),
        "captured_at": data.get("captured_at", ""),
        "total": len(scripts),
        "storage": "snapshot",
        "lists": [
            {
                "key": key,
                "label": label,
                "count": len(ranked.get(key, [])),
                "scripts": [meta(item) for item in ranked.get(key, []) if item in scripts],
            }
            for key, label in LISTS
        ],
    }


def catalog() -> dict[str, Any]:
    """Every captured list, read from the database, falling back to the snapshot."""
    try:
        rows = db.query(f"SELECT {_META_COLUMNS} FROM tradingview_scripts")
        if rows:
            return _catalog_from_rows(rows)
    except Exception:
        pass
    return _catalog_from_snapshot()


def info() -> dict[str, Any]:
    data = catalog()
    return {
        "source": data["source"],
        "captured_at": data["captured_at"],
        "total": data["total"],
        "storage": data["storage"],
    }


def lists() -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], catalog()["lists"])


def get(key: str) -> dict[str, Any] | None:
    """One script with its Pine source, from the database when available."""
    try:
        row = db.execute_one(
            f"SELECT {_META_COLUMNS}, pine_source FROM tradingview_scripts WHERE script_key = %s",
            (key,),
        )
        if row is not None:
            return {**_row_meta(row), "pine_source": row.get("pine_source") or ""}
    except Exception:
        pass
    scripts = _snapshot().get("scripts", {})
    return cast(dict[str, Any], scripts[key]) if key in scripts else None


def seed() -> int:
    """Upsert the captured snapshot into the database. Idempotent."""
    data = _snapshot()
    captured = data.get("captured_at")
    rows = []
    for key, script in data.get("scripts", {}).items():
        ranks = script.get("ranks", {})
        catalog_kind = script.get("catalog_kind") or "community"
        kind = script.get("kind") or "study"
        rows.append(
            (
                key,
                script.get("name") or "",
                script.get("title") or "",
                script.get("short_name") or script.get("name") or "",
                script.get("author") or "",
                int(script.get("likes") or 0),
                kind,
                bool(script.get("is_strategy")) or kind == "strategy",
                script.get("access"),
                script.get("script_id") or "",
                script.get("version") or "",
                script.get("image_id") or "",
                script.get("url") or "",
                script.get("pine_source") or "",
                catalog_kind,
                ranks.get("top"),
                ranks.get("trending"),
                ranks.get(catalog_kind) if catalog_kind in _BUILTIN_KINDS else None,
                captured,
            )
        )
    db.execute_values(None, _SEED_SQL, rows)
    return len(rows)


__all__ = ["LISTS", "catalog", "get", "info", "lists", "seed"]
