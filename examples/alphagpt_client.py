"""Reference client: push a batch of mined factors to an AlphaForge registry.

This is illustrative — both AlphaGPT and AlphaGen produce some output, but the
shape varies by project. The contract AlphaForge expects is:

  POST /api/factor/batch
  {
    "batch_id": "<uuid or run-id>",
    "factors": [
      {
        "factor_name": "<unique>",
        "expression":  "<factor expression>",
        "category":    "<momentum|reversal|...>",
        "source":      "alphagpt" | "alphagen" | "qlib" | ...,
        "mined_by":    "<project or model>",
        "mined_at":    "<ISO-8601>",
        "miner_config_hash": "<git sha or hyperparam hash>",
        "theoretical_basis": "...",
        "tags": ["run-..."]
      }
    ]
  }

To push a pre-computed IC summary afterwards:

  PUT /api/factor/<factor_name>/ic
  {
    "batch_id":   "<matches batch>",
    "stock_pool": "all" | "stocks" | "csi300",
    "ic_mean": 0.024, "ic_std": 0.08, "ic_ir": 0.30, "ic_positive_ratio": 0.55,
    "symbol_count": 5400, "date_count": 2400, "total_values": 12000000,
    "ic_series": [{"date": "2024-01-02", "ic_value": 0.01}, ...]
  }

Usage:
    python examples/alphagpt_client.py \\
        --url http://localhost:8200 \\
        --token <bearer> \\
        --factors-json mine_run_2026_10_01.json

The input file is just a JSON array of the per-factor dicts above; the client
mints a fresh batch_id and wraps them in the request body.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)


def _request(url: str, method: str, token: str | None, body: dict | None) -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        # Surface server-side detail so the operator can see the rejection reason.
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:
            payload = {"detail": str(e)}
        raise SystemExit(f"{method} {url} -> {e.code}: {payload}")


def push_batch(url: str, token: str, factors: list[dict], batch_id: str | None = None) -> dict:
    batch_id = batch_id or str(uuid.uuid4())
    body = {"batch_id": batch_id, "factors": factors}
    logger.info("POST /api/factor/batch batch_id=%s count=%d", batch_id, len(factors))
    return _request(f"{url}/api/factor/batch", "POST", token, body)


def push_ic(url: str, token: str, factor_name: str, batch_id: str,
            stock_pool: str, summary: dict, ic_series: list[dict] | None = None) -> dict:
    body = {"batch_id": batch_id, "stock_pool": stock_pool, **summary}
    if ic_series:
        body["ic_series"] = ic_series
    logger.info("PUT /api/factor/%s/ic stock_pool=%s", factor_name, stock_pool)
    return _request(f"{url}/api/factor/{factor_name}/ic", "PUT", token, body)


def load_factors(path: Path) -> list[dict]:
    raw = json.loads(path.read_text())
    if not isinstance(raw, list):
        raise SystemExit(f"Expected a JSON array of factor dicts in {path}")
    required = {"factor_name", "expression"}
    for i, item in enumerate(raw):
        missing = required - item.keys()
        if missing:
            raise SystemExit(f"factor[{i}] missing keys: {sorted(missing)}")
    return raw


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="Push mined factors to AlphaForge")
    p.add_argument("--url", default="http://localhost:8200", help="AlphaForge base URL")
    p.add_argument("--token", default=None, help="Bearer token (or set ALPHAFORGE_API_TOKEN)")
    p.add_argument("--factors-json", required=True, type=Path,
                   help="Path to a JSON array of factor dicts")
    p.add_argument("--ic-json", type=Path, default=None,
                   help="Optional path to a JSON object {factor_name: ic_summary}")
    p.add_argument("--batch-id", default=None,
                   help="Override batch_id (default: random UUID)")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    token = args.token or os.environ.get("ALPHAFORGE_API_TOKEN")
    factors = load_factors(args.factors_json)
    batch_id = args.batch_id or str(uuid.uuid4())
    result = push_batch(args.url, token, factors, batch_id=batch_id)
    logger.info("batch result: created=%d skipped=%d rejected=%d",
                result.get("created"), result.get("skipped"), result.get("rejected"))

    if args.ic_json:
        ic_payload = json.loads(args.ic_json.read_text())
        # Map of factor_name -> summary dict (and optional "ic_series" / "stock_pool").
        for fname, summary in ic_payload.items():
            push_ic(
                args.url, token, fname, batch_id,
                summary.get("stock_pool", "all"),
                {k: v for k, v in summary.items() if k not in {"stock_pool", "ic_series"}},
                summary.get("ic_series"),
            )

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
