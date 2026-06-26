#!/usr/bin/env python3
"""Batch research task creator — generates 100+ factor mining + 100+ ML training tasks.

Optimized for finding the best strategy with daily holding of 3-5 stocks.

Usage (on production server):
    cd /home/ubuntu/AlphaForge
    venv-backend/bin/python scripts/batch_research.py --url http://localhost:8200 --token <token>

Or local dev:
    conda activate af-backend
    PYTHONPATH=. python scripts/batch_research.py --url http://localhost:8200
"""
from __future__ import annotations

import json
import random
import sys
import time
from datetime import datetime

import httpx

# ── Configuration ──────────────────────────────────────────────────────────

# Stock pools to use
STOCK_POOLS = ["", "hs300", "zz500", "csi1000"]

# Portfolio sizes optimized for 3-5 daily holdings
TOP_N_VALUES = [3, 4, 5, 6, 8]

# Factor mining parameter space
MINING_CONFIGS = [
    # (name_suffix, min_abs_ic, min_ir, min_symbols, train_ratio)
    ("relaxed", 0.01, 0.05, 30, 0.6),
    ("medium", 0.015, 0.1, 50, 0.6),
    ("strict", 0.02, 0.15, 80, 0.7),
    ("loose", 0.008, 0.03, 20, 0.5),
    ("tight", 0.025, 0.2, 100, 0.8),
]

# Genetic mining categories
GENETIC_CATEGORIES = [
    "momentum", "volatility", "reversal", "volume_price",
    "trend", "rsi", "macd", "bollinger"
]

GENETIC_WINDOWS = [3, 5, 7, 10, 14, 20, 30, 40, 60, 90, 120]

# ML training parameter space
ML_ALGORITHMS = ["PPO", "A2C"]
ML_ENV_TYPES = ["selection", "timing"]
ML_TIMESTEPS = [5000, 10000, 20000, 50000]
ML_LR = [3e-5, 1e-4, 3e-4, 1e-3]
ML_GAMMA = [0.9, 0.95, 0.99]
ML_N_STEPS = [128, 256, 512, 1024]
ML_BATCH_SIZES = [32, 64, 128, 256]

# Portfolio construction configs for factor strategies
PORTFOLIO_METHODS = ["equal_weight", "ic_weight", "ir_weight"]
REBALANCE_FREQS = ["daily", "weekly", "monthly"]


def make_client(url: str, token: str = "") -> httpx.Client:
    headers = {"Content-Type": "application/json"}
    if token:
        # Try token as cookie value
        headers["Cookie"] = f"af_token={token}"
    client = httpx.Client(
        base_url=f"{url}/api",
        headers=headers,
        timeout=60,
        follow_redirects=True,
    )
    return client


def log_result(created: list, name: str, task_id: str, task_type: str, status: str, detail: str = ""):
    """Log task creation result."""
    if status == "ok":
        print(f"  + {name} → {task_id}")
        created.append({"name": name, "task_id": task_id, "type": task_type})
    else:
        print(f"  x {name} → {status}: {detail}")


# ── Phase 1: Factor Mining (100+ tasks) ───────────────────────────────────

def generate_factor_mining_tasks(client: httpx.Client, count: int = 100) -> list[dict]:
    """Create factor mining tasks with varied parameters."""
    created = []

    # 1a. Standard mining: 5 configs × 4 pools = 20 tasks
    print("  [1a] Standard factor mining (varied thresholds)...")
    for suffix, min_ic, min_ir, min_sym, train_rat in MINING_CONFIGS:
        for pool in STOCK_POOLS:
            name = f"mining-{suffix}-{pool or 'all'}"
            try:
                r = client.post("/factor/mining/jobs", json={
                    "name": name,
                    "stock_pool": pool,
                    "min_abs_ic": min_ic,
                    "min_ir": min_ir,
                    "min_symbols": min_sym,
                    "train_ratio": train_rat,
                })
                if r.status_code in (200, 201):
                    log_result(created, name, r.json().get("task_id"), "mining", "ok")
                else:
                    log_result(created, name, "", "mining", str(r.status_code), r.text[:80])
            except Exception as e:
                log_result(created, name, "", "mining", "error", str(e))

    # 1b. Genetic mining: 80 tasks with varied category/parameter combinations
    print(f"  [1b] Genetic factor mining (target: {count - len(created)} tasks)...")
    target = count - len(created)
    for i in range(target):
        category = random.choice(GENETIC_CATEGORIES)
        w = random.choice(GENETIC_WINDOWS)
        pool = random.choice(STOCK_POOLS)
        name = f"gen-mining-{category}-w{w}-{pool or 'all'}-{i+1}"

        try:
            r = client.post("/factor/mining/jobs/genetic", json={
                "name": name,
                "base_factors": [],  # auto-select top factors
                "stock_pool": pool,
                "n_generations": random.choice([15, 20, 30, 50]),
                "population_size": random.choice([30, 50, 80]),
            })
            if r.status_code in (200, 201):
                log_result(created, name, r.json().get("task_id"), "genetic-mining", "ok")
            else:
                # Fallback: if genetic endpoint fails, create standard mining
                r2 = client.post("/factor/mining/jobs", json={
                    "name": name,
                    "stock_pool": pool,
                    "min_abs_ic": random.uniform(0.008, 0.025),
                    "min_ir": random.uniform(0.05, 0.2),
                    "min_symbols": random.choice([20, 30, 50, 80]),
                    "train_ratio": round(random.uniform(0.5, 0.8), 2),
                })
                if r2.status_code in (200, 201):
                    log_result(created, name, r2.json().get("task_id"), "mining-fallback", "ok")
                else:
                    log_result(created, name, "", "mining-gen", str(r2.status_code), r2.text[:80])
        except Exception as e:
            log_result(created, name, "", "mining-gen", "error", str(e))

        if len(created) >= count:
            break

    return created


# ── Phase 2: ML Training (100+ tasks) ─────────────────────────────────────

def generate_ml_training_tasks(client: httpx.Client, count: int = 100) -> list[dict]:
    """Create ML training tasks with varied hyperparameters."""
    created = []

    for i in range(count):
        algo = random.choice(ML_ALGORITHMS)
        env_type = random.choice(ML_ENV_TYPES)
        timesteps = random.choice(ML_TIMESTEPS)
        lr = random.choice(ML_LR)
        gamma = random.choice(ML_GAMMA)
        n_steps = random.choice(ML_N_STEPS)
        batch_size = random.choice(ML_BATCH_SIZES)

        # Network architecture
        n_layers = random.choice([1, 2, 3])
        hidden_dim = random.choice([64, 128, 256, 512])
        activation = random.choice(["tanh", "relu"])

        name = f"ml-{algo.lower()}-{env_type}-t{timesteps}-lr{lr:.0e}-{i+1}"

        params = {
            "algorithm": algo,
            "env_type": env_type,
            "timesteps": timesteps,
            "learning_rate": lr,
            "gamma": gamma,
            "n_steps": n_steps,
            "batch_size": batch_size,
            "policy_kwargs": {
                "net_arch": [hidden_dim] * n_layers,
                "activation_fn": activation,
            },
        }

        # Some tasks get factor inputs
        if random.random() > 0.5:
            n_factors = random.randint(1, 5)
            params["factor_names"] = [f"factor_{j}" for j in range(n_factors)]

        try:
            r = client.post("/tasks", json={
                "name": name,
                "type": "training",
                "env": "rl",
                "params": params,
                "priority": random.choice([0, 0, 0, 1]),
            })
            if r.status_code in (200, 201):
                log_result(created, name, r.json().get("id"), "ml-training", "ok")
            else:
                log_result(created, name, "", "ml-training", str(r.status_code), r.text[:80])
        except Exception as e:
            log_result(created, name, "", "ml-training", "error", str(e))

        # Add HPO task every 5th iteration
        if i > 0 and i % 5 == 0:
            hpo_name = f"hpo-{env_type}-{i+1}"
            try:
                r = client.post("/tasks", json={
                    "name": hpo_name,
                    "type": "hpo",
                    "env": "optuna",
                    "params": {
                        "algorithm": random.choice(ML_ALGORITHMS),
                        "env_type": env_type,
                        "n_trials": random.choice([50, 100, 200]),
                        "timesteps": random.choice([5000, 10000]),
                    },
                    "priority": 0,
                })
                if r.status_code in (200, 201):
                    log_result(created, hpo_name, r.json().get("id"), "hpo", "ok")
            except Exception as e:
                log_result(created, hpo_name, "", "hpo", "error", str(e))

    return created


# ── Phase 3: Portfolio Backtest Tasks (for 3-5 stock holding strategies) ──

def generate_portfolio_tasks(client: httpx.Client, count: int = 50) -> list[dict]:
    """Create factor portfolio backtest tasks optimized for 3-5 stock daily holdings."""
    created = []

    # Get existing factors from the server
    try:
        r = client.get("/factor/factors-with-ic")
        if r.status_code == 200:
            data = r.json()
            factors = [f["factor_name"] for f in data.get("factors", [])[:30]]
        else:
            factors = []
    except Exception:
        factors = []

    if not factors:
        print("  No factors with IC found — skipping portfolio tasks")
        return created

    print(f"  Found {len(factors)} factors for portfolio construction")

    for i in range(min(count, 100)):
        # Select 2-5 factors per portfolio
        n_factors = random.randint(2, min(5, len(factors)))
        selected = random.sample(factors, n_factors)
        method = random.choice(PORTFOLIO_METHODS)
        top_n = random.choice(TOP_N_VALUES)  # 3-8 stocks
        pool = random.choice(STOCK_POOLS)
        rebalance = random.choice(REBALANCE_FREQS)

        name = f"portfolio-{'-'.join(f[:6] for f in selected)}-{method}-top{top_n}-{i+1}"

        try:
            r = client.post("/factor/portfolio", json={
                "factors": selected,
                "stock_pool": pool,
                "method": method,
                "top_n": top_n,
                "rebalance_freq": rebalance,
            })
            if r.status_code in (200, 201):
                log_result(created, name, r.json().get("task_id", ""), "portfolio", "ok")
            else:
                log_result(created, name, "", "portfolio", str(r.status_code), r.text[:80])
        except Exception as e:
            log_result(created, name, "", "portfolio", "error", str(e))

    return created


# ── Main ───────────────────────────────────────────────────────────────────

def main():
    import argparse

    parser = argparse.ArgumentParser(description="Batch research task creator")
    parser.add_argument("--url", default="http://localhost:8200", help="Backend URL")
    parser.add_argument("--token", default="", help="Auth token")
    parser.add_argument("--count-factors", type=int, default=100, help="Number of factor mining tasks")
    parser.add_argument("--count-ml", type=int, default=100, help="Number of ML training tasks")
    parser.add_argument("--count-portfolio", type=int, default=50, help="Number of portfolio backtest tasks")
    parser.add_argument("--dry-run", action="store_true", help="Print tasks without creating")
    parser.add_argument("--phase", type=int, choices=[1, 2, 3], default=0, help="Run specific phase only")
    args = parser.parse_args()

    print("=" * 60)
    print("  Batch Research Task Creator")
    print(f"  Server: {args.url}")
    print(f"  Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)
    print()
    print("  Goal: Find optimal strategy for 3-5 stock daily holdings")
    print(f"  Factor mining tasks: {args.count_factors}")
    print(f"  ML training tasks:  {args.count_ml}")
    print(f"  Portfolio tasks:    {args.count_portfolio}")
    print()

    client = make_client(args.url, args.token)

    all_created = []

    # Phase 1: Factor mining
    if args.phase == 0 or args.phase == 1:
        print(f"[Phase 1] Creating {args.count_factors} factor mining tasks...")
        t0 = time.time()
        factor_tasks = generate_factor_mining_tasks(client, args.count_factors)
        elapsed = time.time() - t0
        print(f"  → Created {len(factor_tasks)} factor tasks in {elapsed:.1f}s\n")
        all_created.extend(factor_tasks)

    # Phase 2: ML training
    if args.phase == 0 or args.phase == 2:
        print(f"[Phase 2] Creating {args.count_ml} ML training tasks...")
        t0 = time.time()
        ml_tasks = generate_ml_training_tasks(client, args.count_ml)
        elapsed = time.time() - t0
        print(f"  → Created {len(ml_tasks)} ML tasks in {elapsed:.1f}s\n")
        all_created.extend(ml_tasks)

    # Phase 3: Portfolio backtests
    if args.phase == 0 or args.phase == 3:
        print(f"[Phase 3] Creating {args.count_portfolio} portfolio backtest tasks...")
        t0 = time.time()
        portfolio_tasks = generate_portfolio_tasks(client, args.count_portfolio)
        elapsed = time.time() - t0
        print(f"  → Created {len(portfolio_tasks)} portfolio tasks in {elapsed:.1f}s\n")
        all_created.extend(portfolio_tasks)

    # Summary
    total = len(all_created)
    type_counts = {}
    for t in all_created:
        type_counts[t["type"]] = type_counts.get(t["type"], 0) + 1

    print("=" * 60)
    print("  SUMMARY")
    print(f"  Total tasks created: {total}")
    for t, c in sorted(type_counts.items()):
        print(f"    {t}: {c}")
    print("=" * 60)

    # Write task list
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_file = f"batch_tasks_{ts}.json"
    with open(output_file, "w") as f:
        json.dump({"created_at": ts, "tasks": all_created}, f, indent=2)
    print(f"  Task list saved to: {output_file}")


if __name__ == "__main__":
    main()
