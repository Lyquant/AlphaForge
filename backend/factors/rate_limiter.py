"""Rate limiter for factor module APIs.

In-memory sliding window rate limiter to prevent abuse.
Default: 100 requests per minute per IP for factor APIs.
"""

import time
from collections import defaultdict
from threading import Lock

# Simple in-memory rate limiter
# ip -> {endpoint -> [timestamps]}
_rate_store: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
_lock = Lock()

# Default limits
_DEFAULT_LIMIT = 100  # requests per window
_DEFAULT_WINDOW = 60  # seconds


def check_rate_limit(ip: str, endpoint: str, limit: int = _DEFAULT_LIMIT, window: int = _DEFAULT_WINDOW) -> tuple[bool, dict]:
    """Check if a request is within rate limit.

    Returns:
        (allowed: bool, info: dict with remaining/limit/reset)
    """
    now = time.time()
    with _lock:
        # Clean old entries
        timestamps = _rate_store[ip][endpoint]
        cutoff = now - window
        _rate_store[ip][endpoint] = [t for t in timestamps if t > cutoff]
        timestamps = _rate_store[ip][endpoint]

        if len(timestamps) >= limit:
            reset_at = timestamps[0] + window if timestamps else now + window
            return False, {
                "limit": limit,
                "remaining": 0,
                "reset": int(reset_at),
                "retry_after": int(reset_at - now),
            }

        # Record request
        timestamps.append(now)
        return True, {
            "limit": limit,
            "remaining": limit - len(timestamps),
            "reset": int(now + window),
        }


# Endpoint-specific limits
_ENDPOINT_LIMITS: dict[str, int] = {
    # Heavy endpoints - lower limit
    "/factor/compute": 10,
    "/factor/mining/jobs": 10,
    "/factor/analysis/batch": 20,
    "/factor/risk/batch-walk-forward": 10,
    # Light endpoints - higher limit
    "/factor/": 200,
    "/factor/factors-with-ic": 200,
}


def get_limit_for_endpoint(endpoint: str) -> int:
    """Get rate limit for a specific endpoint."""
    for prefix, limit in _ENDPOINT_LIMITS.items():
        if endpoint.startswith(prefix):
            return limit
    return _DEFAULT_LIMIT
