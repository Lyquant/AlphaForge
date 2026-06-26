#!/usr/bin/env python3
"""Run batch research on production server with cookie-based auth."""
import json, random, time, sys
from datetime import datetime
import httpx

STOCK_POOLS = ['', 'hs300', 'zz500', 'csi1000']
MINING_CONFIGS = [
    ('relaxed', 0.01, 0.05, 30, 0.6),
    ('medium', 0.015, 0.1, 50, 0.6),
    ('strict', 0.02, 0.15, 80, 0.7),
    ('loose', 0.008, 0.03, 20, 0.5),
    ('tight', 0.025, 0.2, 100, 0.8),
]
GENETIC_CATEGORIES = ['momentum', 'volatility', 'reversal', 'volume_price', 'trend', 'rsi', 'macd', 'bollinger']
GENETIC_WINDOWS = [3, 5, 7, 10, 14, 20, 30, 40, 60, 90, 120]
ML_ALGORITHMS = ['PPO', 'A2C']
ML_ENV_TYPES = ['selection', 'timing']
ML_TIMESTEPS = [5000, 10000, 20000, 50000]
ML_LR = [3e-5, 1e-4, 3e-4, 1e-3]
ML_GAMMA = [0.9, 0.95, 0.99]
ML_N_STEPS = [128, 256, 512, 1024]
ML_BATCH_SIZES = [32, 64, 128, 256]

BASE = 'http://localhost:8200/api'

# Login with cookie jar
jar = httpx.Cookies()
r = httpx.post(f'{BASE}/auth/login', json={'username': 'admin', 'password': 'admin123'}, cookies=jar)
if r.status_code != 200:
    print(f'Login failed: {r.status_code} {r.text}')
    sys.exit(1)
jar.extract_cookies(r)
print(f'Logged in as admin')

client = httpx.Client(base_url=BASE, cookies=jar, timeout=60)
created = []

# Phase 1a: Standard mining (20 tasks)
print('[Phase 1a] Standard factor mining...')
for suffix, min_ic, min_ir, min_sym, train_rat in MINING_CONFIGS:
    for pool in STOCK_POOLS:
        name = f'mining-{suffix}-{pool or "all"}'
        try:
            r = client.post('/factor/mining/jobs', json={'name': name, 'stock_pool': pool, 'min_abs_ic': min_ic, 'min_ir': min_ir, 'min_symbols': min_sym, 'train_ratio': train_rat})
            if r.status_code in (200, 201):
                d = r.json()
                tid = d.get('task_id', '')
                created.append({'name': name, 'task_id': tid, 'type': 'mining'})
                print(f'  + {name} -> {tid}')
            else:
                print(f'  x {name} -> {r.status_code}')
        except Exception as e:
            print(f'  x {name} -> {e}')

# Phase 1b: Genetic mining (80 tasks)
remaining = 100 - len(created)
print(f'[Phase 1b] Genetic factor mining (target: {remaining})...')
for i in range(remaining):
    category = random.choice(GENETIC_CATEGORIES)
    w = random.choice(GENETIC_WINDOWS)
    pool = random.choice(STOCK_POOLS)
    name = f'gen-mining-{category}-w{w}-{pool or "all"}-{i+1}'
    try:
        r = client.post('/factor/mining/jobs/genetic', json={'name': name, 'base_factors': [], 'stock_pool': pool, 'n_generations': random.choice([15, 20, 30]), 'population_size': random.choice([30, 50, 80])})
        if r.status_code in (200, 201):
            d = r.json()
            tid = d.get('task_id', '')
            created.append({'name': name, 'task_id': tid, 'type': 'genetic-mining'})
            print(f'  + {name} -> {tid}')
        else:
            # Fallback to standard mining
            r2 = client.post('/factor/mining/jobs', json={'name': name, 'stock_pool': pool, 'min_abs_ic': round(random.uniform(0.008, 0.025), 4), 'min_ir': round(random.uniform(0.05, 0.2), 3), 'min_symbols': random.choice([20, 30, 50, 80]), 'train_ratio': round(random.uniform(0.5, 0.8), 2)})
            if r2.status_code in (200, 201):
                d = r2.json()
                tid = d.get('task_id', '')
                created.append({'name': name, 'task_id': tid, 'type': 'mining-fallback'})
                print(f'  + {name} -> {tid}')
    except Exception as e:
        print(f'  x {name} -> {e}')
    if len(created) >= 100:
        break

# Phase 2: ML training (100 tasks)
print(f'[Phase 2] ML training ({len(created)} factor tasks done, creating 100 ML tasks)...')
for i in range(100):
    algo = random.choice(ML_ALGORITHMS)
    env_type = random.choice(ML_ENV_TYPES)
    timesteps = random.choice(ML_TIMESTEPS)
    lr = random.choice(ML_LR)
    gamma = random.choice(ML_GAMMA)
    n_steps = random.choice(ML_N_STEPS)
    batch_size = random.choice(ML_BATCH_SIZES)
    n_layers = random.choice([1, 2, 3])
    hidden_dim = random.choice([64, 128, 256, 512])
    activation = random.choice(['tanh', 'relu'])
    name = f'ml-{algo.lower()}-{env_type}-t{timesteps}-lr{lr:.0e}-{i+1}'
    params = {'algorithm': algo, 'env_type': env_type, 'timesteps': timesteps, 'learning_rate': lr, 'gamma': gamma, 'n_steps': n_steps, 'batch_size': batch_size, 'policy_kwargs': {'net_arch': [hidden_dim] * n_layers, 'activation_fn': activation}}
    if random.random() > 0.5:
        params['factor_names'] = [f'factor_{j}' for j in range(random.randint(1, 5))]
    try:
        r = client.post('/tasks', json={'name': name, 'type': 'training', 'env': 'rl', 'params': params, 'priority': random.choice([0, 0, 0, 1])})
        if r.status_code in (200, 201):
            d = r.json()
            tid = d.get('id', '')
            created.append({'name': name, 'task_id': tid, 'type': 'ml-training'})
            print(f'  + {name} -> {tid}')
    except Exception as e:
        print(f'  x {name} -> {e}')
    # Add HPO every 5th
    if i > 0 and i % 5 == 0:
        hpo_name = f'hpo-{env_type}-{i+1}'
        try:
            r = client.post('/tasks', json={'name': hpo_name, 'type': 'hpo', 'env': 'optuna', 'params': {'algorithm': random.choice(ML_ALGORITHMS), 'env_type': env_type, 'n_trials': random.choice([50, 100, 200]), 'timesteps': random.choice([5000, 10000])}, 'priority': 0})
            if r.status_code in (200, 201):
                d = r.json()
                tid = d.get('id', '')
                created.append({'name': hpo_name, 'task_id': tid, 'type': 'hpo'})
                print(f'  + {hpo_name} -> {tid}')
        except Exception as e:
            pass

# Summary
print(f'\n=== SUMMARY ===')
print(f'Total tasks created: {len(created)}')
type_counts = {}
for t in created:
    type_counts[t['type']] = type_counts.get(t['type'], 0) + 1
for t, c in sorted(type_counts.items()):
    print(f'  {t}: {c}')
with open('batch_tasks_result.json', 'w') as f:
    json.dump({'created_at': datetime.now().isoformat(), 'total': len(created), 'tasks': created}, f, indent=2)
print(f'Saved to batch_tasks_result.json')
