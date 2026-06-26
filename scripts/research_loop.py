#!/usr/bin/env python3
"""8-hour continuous research loop — creates factor mining + ML training tasks continuously.

Runs on local Mac, creates tasks via API, monitors progress, retries failures.
Target: maximize completed research tasks for optimal strategy selection.
"""
import httpx, json, random, time, sys, os
from datetime import datetime

BASE = 'http://162.14.115.79:8200/api'
START_TIME = time.time()
DURATION = 8 * 3600  # 8 hours

# Auth - use session to auto-manage cookies
client = httpx.Client(base_url=BASE, timeout=60, follow_redirects=True)
r = client.post('/auth/login', json={'username': 'admin', 'password': 'admin123'})
if r.status_code != 200:
    print(f'Login failed: {r.status_code}')
    sys.exit(1)
print(f'Logged in to {BASE}')

# Parameter space
POOLS = ['', 'hs300', 'zz500', 'csi1000']
MINING_CATS = ['momentum', 'volatility', 'reversal', 'volume_price', 'trend', 'rsi', 'macd', 'bollinger']
MINING_WINS = [3, 5, 7, 10, 14, 20, 30, 40, 60, 90, 120]
ALGOS = ['PPO', 'A2C']
ENVS = ['selection', 'timing']
TIMESTEPS = [5000, 10000, 20000, 50000]
LRS = [3e-5, 1e-4, 3e-4, 1e-3]
GAMMAS = [0.9, 0.95, 0.99]
N_STEPS = [128, 256, 512, 1024]
# A2C doesn't support batch_size; PPO does
BATCH_SIZES = [32, 64, 128, 256]
HIDDEN_DIMS = [64, 128, 256, 512]
N_LAYERS = [1, 2, 3]
ACTIVATIONS = ['tanh', 'relu']

stats = {'factor_mining_created': 0, 'ml_created': 0, 'hpo_created': 0,
         'factor_mining_done': 0, 'ml_done': 0, 'hpo_done': 0,
         'retries': 0, 'errors': 0, 'cycles': 0}

def get_stats():
    """Get current task counts by status."""
    r = client.get('/tasks')
    tasks = r.json()
    if isinstance(tasks, dict):
        tasks = tasks.get('tasks', [])
    s = {'total': len(tasks), 'queued': 0, 'running': 0, 'completed': 0, 'failed': 0,
         'factor_mining': 0, 'training': 0, 'hpo': 0}
    for t in tasks:
        st = t['status']
        s[st] = s.get(st, 0) + 1
        tt = t['type']
        s[tt] = s.get(tt, 0) + 1
        # Count completed/failed by type
        if st == 'completed':
            s[f'{tt}_done'] = s.get(f'{tt}_done', 0) + 1
        elif st == 'failed':
            s[f'{tt}_failed'] = s.get(f'{tt}_failed', 0) + 1
    return s

def create_factor_mining(n=20):
    """Create factor mining tasks."""
    created = 0
    for i in range(n):
        cat = random.choice(MINING_CATS)
        w = random.choice(MINING_WINS)
        pool = random.choice(POOLS)
        name = f'gen3-{cat}-w{w}-{pool or "all"}-{int(time.time())}-{i}'
        try:
            r = client.post('/factor/mining/jobs', json={
                'name': name, 'stock_pool': pool,
                'min_abs_ic': round(random.uniform(0.005, 0.03), 4),
                'min_ir': round(random.uniform(0.03, 0.25), 3),
                'min_symbols': random.choice([10, 20, 30, 50, 80]),
                'train_ratio': round(random.uniform(0.4, 0.85), 2)
            })
            if r.status_code in (200, 201):
                created += 1
                stats['factor_mining_created'] += 1
        except Exception:
            stats['errors'] += 1
    return created

def create_ml_training(n=20):
    """Create ML training tasks with correct params per algorithm."""
    created = 0
    for i in range(n):
        algo = random.choice(ALGOS)
        env = random.choice(ENVS)
        ts = random.choice(TIMESTEPS)
        lr = random.choice(LRS)
        gamma = random.choice(GAMMAS)
        n_steps = random.choice(N_STEPS)
        n_layers = random.choice(N_LAYERS)
        hidden = random.choice(HIDDEN_DIMS)
        act = random.choice(ACTIVATIONS)
        name = f'ml3-{algo.lower()}-{env}-t{ts}-lr{lr:.0e}-{int(time.time())}-{i}'
        params = {
            'algorithm': algo, 'env_type': env, 'timesteps': ts,
            'learning_rate': lr, 'gamma': gamma, 'n_steps': n_steps,
            'policy_kwargs': {'net_arch': [hidden] * n_layers, 'activation_fn': act}
        }
        # Only PPO supports batch_size
        if algo == 'PPO':
            params['batch_size'] = random.choice(BATCH_SIZES)
            params['n_epochs'] = random.choice([5, 10, 15, 20])
        try:
            r = client.post('/tasks', json={
                'name': name, 'type': 'training', 'env': 'rl',
                'params': params, 'priority': 0
            })
            if r.status_code in (200, 201):
                created += 1
                stats['ml_created'] += 1
        except Exception:
            stats['errors'] += 1
    return created

def create_hpo(n=5):
    """Create HPO tasks."""
    created = 0
    for i in range(n):
        env = random.choice(ENVS)
        name = f'hpo3-{env}-{int(time.time())}-{i}'
        try:
            r = client.post('/tasks', json={
                'name': name, 'type': 'hpo', 'env': 'optuna',
                'params': {
                    'algorithm': random.choice(ALGOS), 'env_type': env,
                    'n_trials': random.choice([30, 50, 100]),
                    'timesteps': random.choice([5000, 10000])
                }, 'priority': 0
            })
            if r.status_code in (200, 201):
                created += 1
                stats['hpo_created'] += 1
        except Exception:
            stats['errors'] += 1
    return created

def retry_failures():
    """Retry failed training tasks (A2C batch_size and other fixable errors)."""
    retried = 0
    r = client.get('/tasks', params={'status': 'failed', 'type': 'training'})
    tasks = r.json()
    if isinstance(tasks, dict):
        tasks = tasks.get('tasks', [])
    # Only retry tasks with fixable errors
    fixable = ['batch_size', 'tuple index', 'Worker stopped', 'heartbeat']
    for t in tasks[:20]:  # Retry up to 20 per cycle
        err = (t.get('error') or '').lower()
        if any(f in err for f in fixable):
            try:
                client.post(f'/tasks/{t["id"]}/retry')
                retried += 1
                stats['retries'] += 1
            except Exception:
                pass
    return retried

def print_status():
    """Print current status."""
    s = get_stats()
    elapsed = time.time() - START_TIME
    hours = elapsed / 3600
    eta = DURATION - elapsed
    print(f"[{hours:.1f}h/{DURATION/3600:.0f}h] "
          f"Total={s['total']} queued={s['queued']} "
          f"mining_done={s.get('factor_mining_done',0)} "
          f"ml_done={s.get('training_done',0)} "
          f"hpo_done={s.get('hpo_done',0)} "
          f"failed={s['failed']} "
          f"created={stats['factor_mining_created']+stats['ml_created']+stats['hpo_created']} "
          f"retried={stats['retries']} "
          f"errors={stats['errors']}")

# ── Main Loop ──
print(f"=" * 70)
print(f"  8-Hour Continuous Research Loop")
print(f"  Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
print(f"  Target: Maximize completed research tasks")
print(f"=" * 70)

cycle = 0
while time.time() - START_TIME < DURATION:
    cycle += 1
    stats['cycles'] += 1
    elapsed = time.time() - START_TIME
    hours = elapsed / 3600

    print(f"\n--- Cycle {cycle} at {hours:.1f}h ---")

    # Phase 1: Create new tasks (adjust rate based on queue size)
    s = get_stats()
    queue_size = s.get('queued', 0)
    remaining_time = DURATION - elapsed

    # Slow down if queue is large, speed up if small
    if queue_size > 200:
        batch_size = 0  # Stop creating, let worker catch up
    elif queue_size > 100:
        batch_size = 5  # Create slowly
    elif remaining_time > 3600:
        batch_size = 10  # Moderate creation
    elif remaining_time > 1800:
        batch_size = 5
    else:
        batch_size = 0  # Stop creating, wait for completion

    if batch_size > 0:
        fm = create_factor_mining(batch_size)
        ml = create_ml_training(batch_size)
        hpo = create_hpo(min(5, batch_size // 4))
        print(f"  Created: mining={fm}, ml={ml}, hpo={hpo}")

    # Phase 2: Retry fixable failures
    retried = retry_failures()
    if retried > 0:
        print(f"  Retried: {retried} failed tasks")

    # Phase 3: Status
    print_status()

    # Wait before next cycle (tasks take 10-60s each, so check every 30s-2min)
    wait_time = min(120, max(30, 300 - cycle * 2))  # Start fast, slow down
    print(f"  Waiting {wait_time}s...")
    time.sleep(wait_time)

# ── Final Report ──
print(f"\n{'=' * 70}")
print(f"  RESEARCH COMPLETE")
print(f"  Duration: {(time.time()-START_TIME)/3600:.1f}h")
print(f"  Cycles: {stats['cycles']}")
print(f"  Tasks created: mining={stats['factor_mining_created']} ml={stats['ml_created']} hpo={stats['hpo_created']}")
print(f"  Retries: {stats['retries']}")
print(f"  Errors: {stats['errors']}")
print(f"{'=' * 70}")

# Save results
s = get_stats()
report = {
    'duration_hours': round((time.time() - START_TIME) / 3600, 2),
    'cycles': stats['cycles'],
    'tasks_created': {
        'factor_mining': stats['factor_mining_created'],
        'ml_training': stats['ml_created'],
        'hpo': stats['hpo_created'],
    },
    'final_state': s,
    'retries': stats['retries'],
    'errors': stats['errors'],
}
with open(f'research_report_{int(time.time())}.json', 'w') as f:
    json.dump(report, f, indent=2)
print(f"  Report saved to research_report_{int(time.time())}.json")
