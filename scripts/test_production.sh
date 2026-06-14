#!/bin/bash
# Runtime integration tests against production server
# Tests public API endpoints (no auth required)
set -e

BASE_URL="${API_URL:-http://162.14.115.79}"
PASS=0
FAIL=0

check_json() {
  local name="$1"
  local url="$2"
  local field="$3"
  local resp
  resp=$(curl -sf "$BASE_URL$url" 2>/dev/null || echo "")
  if [ -z "$resp" ]; then
    echo "❌ $name (empty response)"
    FAIL=$((FAIL + 1))
    return
  fi
  if echo "$resp" | python3 -c "import sys,json; d=json.load(sys.stdin); assert '$field' in d" 2>/dev/null; then
    echo "✅ $name"
    PASS=$((PASS + 1))
  else
    echo "❌ $name (missing '$field' in: ${resp:0:80})"
    FAIL=$((FAIL + 1))
  fi
}

echo "=== Runtime Integration Tests ==="
echo "Target: $BASE_URL"
echo ""

# Public endpoints only
check_json "Health check" "/health" "status"
check_json "Auth health" "/api/auth/health" "auth_enabled"

# Module status (behind auth, but should return structure)
for endpoint in "/api/system/health" "/api/live/positions" "/api/live/orders" "/api/paper/accounts" "/api/data/catalog"; do
  resp=$(curl -s -o /dev/null -w "%{http_code}" "$BASE_URL$endpoint")
  if [ "$resp" = "200" ] || [ "$resp" = "401" ]; then
    echo "✅ $endpoint (HTTP $resp)"
    PASS=$((PASS + 1))
  else
    echo "❌ $endpoint (HTTP $resp)"
    FAIL=$((FAIL + 1))
  fi
done

echo ""
echo "=== Results: $PASS passed, $FAIL failed ==="
[ "$FAIL" -eq 0 ] && exit 0 || exit 1
