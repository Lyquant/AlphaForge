#!/usr/bin/env python3
"""Quick task status check."""
import httpx, json, sys

jar = httpx.Cookies()
httpx.post('http://localhost:8200/api/auth/login', json={'username': 'admin', 'password': 'admin123'})
client = httpx.Client(base_url='http://localhost:8200/api', cookies=jar, timeout=30)

r = client.get('/tasks')
tasks = r.json()
today = [t for t in tasks if t['created_at'] > '2026-06-26T09:30']
print(f"Today new tasks: {len(today)}")
s = {}
for t in today:
    s[t['status']] = s.get(t['status'], 0) + 1
print(f"Status: {json.dumps(s, indent=2)}")

completed = [t for t in today if t['status'] == 'completed']
print(f"\nCompleted: {len(completed)}")
for t in completed[:5]:
    print(f"  {t['id']} {t['type']} duration={t.get('duration_seconds', '?')}s")

failed = [t for t in today if t['status'] == 'failed']
print(f"\nFailed: {len(failed)}")
for t in failed[:5]:
    err = (t.get('error') or '')[:80]
    print(f"  {t['id']} {t['type']} err={err}")
