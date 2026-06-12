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

# Memory cap — cleanup thresholds
_MAX_IPS = 10_000  # Max unique IPs to track
_CLEANUP_THRESHOLD = 12_000  # Trigger cleanup at this many IPs


def _cleanup_store():
    """Remove expired entries and cap total IP count."""
    now = time.time()
    with _lock:
        # Remove IPs with no recent timestamps
        empty_ips = []
        for ip, endpoints in _rate_store.items():
            for ep in list(endpoints.keys()):
                cutoff = now - _DEFAULT_WINDOW
                endpoints[ep] = [t for t in endpoints[ep] if t > cutoff]
                if not endpoints[ep]:
                    del endpoints[ep]
            if not endpoints:
                empty_ips.append(ip)
        for ip in empty_ips:
            del _rate_store[ip]

        # If still too many, evict oldest
        if len(_rate_store) > _MAX_IPS:
            by_latest = sorted(
                _rate_store.keys(),
                key=lambda ip: max(
                    (max(ts) for ts in _rate_store[ip].values() if ts),
                    default=0,
                ),
            )
            to_evict = len(_rate_store) - _MAX_IPS
            for ip in by_latest[:to_evict]:
                del _rate_store[ip]


def check_rate_limit(ip: str, endpoint: str, limit: int = _DEFAULT_LIMIT, window: int = _DEFAULT_WINDOW) -> tuple[bool, dict]:
    """Check if a request is within rate limit.

    Returns:
        (allowed: bool, info: dict with remaining/limit/reset)
    """
    # Trigger cleanup if IP count exceeds threshold
    if len(_rate_store) >= _CLEANUP_THRESHOLD:
        _cleanup_store()

    now = time.time()
    with _lock:
        # Clean old entries for this IP/endpoint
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
