#!/usr/bin/env python3
"""Batch research task creator — generates 100+ factor mining + 100+ ML training tasks.

Usage:
    python scripts/batch_research.py --url http://162.14.115.79:8200 --token <token>
    python scripts/batch_research.py --count-factors 120 --count-ml 120
"""
from __future__ import annotations

import json
import random
import sys
import time
from datetime import datetime

import httpx

# ── Configuration ──────────────────────────────────────────────────────────

STOCK_POOLS = ["", "hs300", "zz500", "csi1000"]

# Factor mining parameter space
MINING_PARAM_SPACE = [
    # (name_suffix, min_abs_ic, min_ir, min_symbols, train_ratio)
    ("relaxed", 0.01, 0.05, 30, 0.6),
    ("medium", 0.015, 0.1, 50, 0.6),
    ("strict", 0.02, 0.15, 80, 0.7),
    ("loose", 0.008, 0.03, 20, 0.5),
    ("tight", 0.025, 0.2, 100, 0.8),
]

# Genetic factor mining: generate factor expressions via combination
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
ML_BATCH_SIZE = [32, 64, 128, 256]


def make_client(url: str, token: str = "") -> httpx.Client:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Cookie"] = f"af_token={token}"
    return httpx.Client(base_url=f"{url}/api", headers=headers, timeout=60)


# ── Factor mining task generation ─────────────────────────────────────────

def generate_factor_mining_tasks(client: httpx.Client, count: int = 100) -> list[dict]:
    """Create factor mining tasks with varied parameters."""
    created = []

    # 1. Standard mining jobs (varied thresholds) — ~50 tasks
    for i, (suffix, min_ic, min_ir, min_sym, train_rat) in enumerate(MINING_PARAM_SPACE):
        for pool in STOCK_POOLS:
            name = f"mining-{suffix}-{pool or 'all'}-{i+1}"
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
                    data = r.json()
                    created.append({"name": name, "task_id": data.get("task_id"), "type": "mining"})
                    print(f"  ✓ {name} → {data.get('task_id')}")
                else:
                    print(f"  ✗ {name} → {r.status_code}: {r.text[:100]}")
            except Exception as e:
                print(f"  ✗ {name} → {e}")

    # 2. Genetic-style mining: create mining tasks with different category focus
    for i in range(count - len(created)):
        category = random.choice(GENETIC_CATEGORIES)
        w = random.choice(GENETIC_WINDOWS)
        pool = random.choice(STOCK_POOLS)
        name = f"mining-gen-{category}-w{w}-{pool or 'all'}-{i+1}"
        try:
            r = client.post("/factor/mining/jobs", json={
                "name": name,
                "stock_pool": pool,
                "min_abs_ic": random.uniform(0.008, 0.025),
                "min_ir": random.uniform(0.05, 0.2),
                "min_symbols": random.choice([20, 30, 50, 80, 100]),
                "train_ratio": round(random.uniform(0.5, 0.8), 2),
            })
            if r.status_code in (200, 201):
                data = r.json()
                created.append({"name": name, "task_id": data.get("task_id"), "type": "genetic-mining"})
                print(f"  ✓ {name} → {data.get('task_id')}")
        except Exception as e:
            print(f"  ✗ {name} → {e}")

        if len(created) >= count:
            break

    return created


# ── ML training task generation ────────────────────────────────────────────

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
        batch_size = random.choice(ML_BATCH_SIZE)

        # Genetic-style: vary architecture
        n_layers = random.choice([1, 2, 3])
        hidden_dim = random.choice([64, 128, 256, 512])
        activation = random.choice(["tanh", "relu"])

        name = f"ml-{algo.lower()}-{env_type}-t{timesteps}-lr{lr:.0e}-g{gamma}-{i+1}"

        task_type = "training"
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

        # Add random factor inputs for some tasks
        if random.random() > 0.5:
            n_factors = random.randint(1, 5)
            params["factor_names"] = [f"factor_{j}" for j in range(n_factors)]

        try:
            r = client.post("/tasks", json={
                "name": name,
                "type": task_type,
                "env": "rl",
                "params": params,
                "priority": random.choice([0, 0, 0, 1]),  # mostly normal priority
            })
            if r.status_code in (200, 201):
                data = r.json()
                created.append({"name": name, "task_id": data.get("id"), "type": "ml-training"})
                print(f"  ✓ {name} → {data.get('id')}")
            else:
                print(f"  ✗ {name} → {r.status_code}: {r.text[:100]}")
        except Exception as e:
            print(f"  ✗ {name} → {e}")

        # Add HPO tasks periodically (every 5th task)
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
                    data = r.json()
                    created.append({"name": hpo_name, "task_id": data.get("id"), "type": "hpo"})
                    print(f"  ✓ {hpo_name} → {data.get('id')}")
            except Exception as e:
                print(f"  ✗ {hpo_name} → {e}")

    return created


# ── Main ───────────────────────────────────────────────────────────────────

def main():
    import argparse

    parser = argparse.ArgumentParser(description="Batch research task creator")
    parser.add_argument("--url", default="http://localhost:8200", help="Backend URL")
    parser.add_argument("--token", default="", help="Auth token")
    parser.add_argument("--count-factors", type=int, default=100, help="Number of factor mining tasks")
    parser.add_argument("--count-ml", type=int, default=100, help="Number of ML training tasks")
    parser.add_argument("--dry-run", action="store_true", help="Print tasks without creating")
    args = parser.parse_args()

    print(f"=" * 60)
    print(f"Batch Research Task Creator")
    print(f"Server: {args.url}")
    print(f"Factor tasks: {args.count_factors}")
    print(f"ML tasks: {args.count_ml}")
    print(f"Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"=" * 60)

    if args.dry_run:
        print("DRY RUN — no tasks will be created")
        return

    client = make_client(args.url, args.token)

    # Phase 1: Factor mining
    print(f"\n[Phase 1] Creating {args.count_factors} factor mining tasks...")
    t0 = time.time()
    factor_tasks = generate_factor_mining_tasks(client, args.count_factors)
    t1 = time.time()
    print(f"  Created {len(factor_tasks)} factor tasks in {t1-t0:.1f}s")

    # Phase 2: ML training
    print(f"\n[Phase 2] Creating {args.count_ml} ML training tasks...")
    t0 = time.time()
    ml_tasks = generate_ml_training_tasks(client, args.count_ml)
    t1 = time.time()
    print(f"  Created {len(ml_tasks)} ML tasks in {t1-t0:.1f}s")

    # Summary
    total = len(factor_tasks) + len(ml_tasks)
    print(f"\n{'=' * 60}")
    print(f"SUMMARY")
    print(f"  Total tasks created: {total}")
    print(f"  Factor mining: {len(factor_tasks)}")
    print(f"  ML training: {len(ml_tasks)}")
    print(f"  HPO: {len([t for t in ml_tasks if t['type'] == 'hpo'])}")
    print(f"  Time: {t1 - t0:.1f}s")
    print(f"{'=' * 60}")

    # Write task list to file for tracking
    output_file = f"batch_tasks_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    with open(output_file, "w") as f:
        json.dump({"factor_tasks": factor_tasks, "ml_tasks": ml_tasks}, f, indent=2)
    print(f"  Task list saved to: {output_file}")


if __name__ == "__main__":
    main()
