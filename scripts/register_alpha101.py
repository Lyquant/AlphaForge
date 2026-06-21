"""Register all 101 WorldQuant Alpha101 factors in the factor_registry table.

Checks current state and inserts any missing factors. Idempotent.
"""

import sys
import json
import uuid
from datetime import datetime
from pathlib import Path

# Add project root to Python path
sys.path.insert(0, str(Path(__file__).parent.parent))

from backend.core.db import query, execute, _connection


ALPHA_CATEGORY = "alpha101"
ALPHA_SOURCE = "alpha101"
ALPHA_FACTOR_TYPE = "time_series"


def _make_description(i: int) -> str:
    """Generate description for Alpha#i."""
    return f"WorldQuant Alpha{i} factor (Kakushadze 2016, 101 Formulaic Alphas)"


def register_all_alpha101() -> dict:
    """Register all 101 Alpha101 factors in factor_registry.

    Returns:
        dict with keys: registered (new), skipped (already existed), errors
    """
    results = {"registered": 0, "skipped": 0, "errors": 0, "ids": []}

    # Get existing factor names
    existing_rows = query(
        "SELECT factor_name FROM factor_registry WHERE factor_name LIKE 'alpha_%'"
    )
    existing = {r["factor_name"] for r in (existing_rows or [])}

    source_detail = json.dumps({
        "source_type": "worldquant",
        "reference": "Kakushadze, 2016. 101 Formulaic Alphas.",
        "registered_at": datetime.now().isoformat(),
        "registered_by": "admin",
    })

    for i in range(1, 102):
        factor_name = f"alpha_{i:03d}"

        if factor_name in existing:
            results["skipped"] += 1
            continue

        factor_id = f"FAC-ALPHA-{i:03d}"
        description = _make_description(i)

        try:
            execute(
                "INSERT INTO factor_registry "
                "(factor_id, factor_name, category, description, status, source, source_detail, factor_type) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (factor_name) DO NOTHING",
                (
                    factor_id,
                    factor_name,
                    ALPHA_CATEGORY,
                    description,
                    "active",
                    ALPHA_SOURCE,
                    source_detail,
                    ALPHA_FACTOR_TYPE,
                ),
            )
            results["registered"] += 1
            results["ids"].append(factor_name)
        except Exception as e:
            results["errors"] += 1
            print(f"  ERROR registering {factor_name}: {e}")

    return results


def check_current_state() -> dict:
    """Query current state of alpha factors in factor_registry."""
    total = query("SELECT COUNT(*) as cnt FROM factor_registry WHERE factor_name LIKE 'alpha_%'")
    active = query("SELECT COUNT(*) as cnt FROM factor_registry WHERE factor_name LIKE 'alpha_%' AND status = 'active'")

    count = int(total[0]["cnt"]) if total else 0
    active_count = int(active[0]["cnt"]) if active else 0

    # Check if all 101 are present
    present = query("SELECT factor_name FROM factor_registry WHERE factor_name LIKE 'alpha_%' ORDER BY factor_name")
    names = [r["factor_name"] for r in (present or [])]

    expected = sorted([f"alpha_{i:03d}" for i in range(1, 102)])
    missing = [n for n in expected if n not in set(names)]
    extra = [n for n in names if n not in set(expected)]

    return {
        "total": count,
        "active": active_count,
        "all_101_present": len(missing) == 0,
        "missing": missing,
        "extra": extra,
        "names": names,
    }


if __name__ == "__main__":
    print("=" * 60)
    print("Alpha101 Factor Registration")
    print("=" * 60)

    # Check current state
    print("\nChecking current state...")
    state = check_current_state()
    print(f"  Total alpha factors registered: {state['total']}")
    print(f"  Active: {state['active']}")
    print(f"  All 101 present: {state['all_101_present']}")
    if state['missing']:
        print(f"  Missing: {state['missing']}")
    if state['extra']:
        print(f"  Extra: {state['extra']}")

    # Register any missing
    if state['all_101_present']:
        print("\nAll 101 Alpha101 factors are already registered. Nothing to do.")
    else:
        print(f"\nRegistering {len(state['missing'])} missing factor(s)...")
        result = register_all_alpha101()
        print(f"\n  Registered: {result['registered']}")
        print(f"  Skipped (already existed): {result['skipped']}")
        print(f"  Errors: {result['errors']}")
        if result['errors'] == 0 and result['registered'] == len(state['missing']):
            print("  All missing factors registered successfully.")
        if result['ids']:
            print(f"  New IDs: {result['ids']}")

    # Final state
    if not state['all_101_present']:
        print("\nFinal state:")
        final_state = check_current_state()
        print(f"  Total alpha factors: {final_state['total']}")
        print(f"  All 101 present: {final_state['all_101_present']}")
        if final_state['missing']:
            print(f"  Still missing: {final_state['missing']}")

    print("\nDone.")
