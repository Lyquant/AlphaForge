"""AlphaForge Dashboard — 策略管理平台

Original project restored. Serves frontend + API routes.
"""

import asyncio
import logging
import hmac
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

# Load .env from project root
env_path = Path(__file__).resolve().parent.parent.parent
load_dotenv(env_path / ".env", override=True)

# Structured logging (JSON in production, readable in dev)
from backend.core.logging import setup_structured_logging

use_json = os.getenv("LOG_FORMAT", "text").lower() == "json"
setup_structured_logging(level="INFO", json_format=use_json)
logger = logging.getLogger(__name__)

# Project root = AlphaForge/
PROJECT_ROOT = env_path

# ── Configuration ──

HOST = os.getenv("DASHBOARD_HOST", "0.0.0.0")
PORT = int(os.getenv("DASHBOARD_PORT", "8200"))

# ── Auth helpers ──

_has_any_user_cache: bool | None = None
_has_any_user_cache_ts: float = 0.0
_HAS_ANY_USER_TTL = 5.0  # seconds


def _has_any_user() -> bool:
    """Check if any users exist, with short-lived cache to reduce DB load (M2)."""
    import time
    global _has_any_user_cache, _has_any_user_cache_ts
    now = time.time()
    if _has_any_user_cache is not None and (now - _has_any_user_cache_ts) < _HAS_ANY_USER_TTL:
        return _has_any_user_cache
    try:
        from backend.auth import count_users
        result = count_users() > 0
    except Exception:
        result = True  # fail closed: assume users exist to avoid auto-create
    _has_any_user_cache = result
    _has_any_user_cache_ts = now
    return result


def _invalidate_user_cache():
    """Clear the user existence cache after admin creation."""
    global _has_any_user_cache, _has_any_user_cache_ts
    _has_any_user_cache = None
    _has_any_user_cache_ts = 0.0


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize PostgreSQL if configured
    from backend.core.db import close, init_schema
    pg_ok = init_schema()
    if pg_ok:
        logger.info("PostgreSQL initialized and ready")
    else:
        logger.warning("PostgreSQL not available")

    # Run database migrations (moved from import-time to lifespan — M1)
    try:
        from backend.factors.routes import _run_migrations
        _run_migrations()
        logger.info("Factor migrations applied")
    except Exception as e:
        logger.warning(f"Factor migration skipped: {e}")

    # Run system_settings migration
    try:
        from pathlib import Path
        from backend.core.db import execute
        sql_file = Path(__file__).resolve().parent.parent / "auth" / "migrations" / "002_system_settings.sql"
        if sql_file.exists():
            execute(sql_file.read_text())
            logger.info("System settings table initialized")
    except Exception as e:
        logger.warning(f"System settings migration skipped: {e}")

    # Run live trading indexes migration
    try:
        from pathlib import Path
        from backend.core.db import execute
        sql_file = Path(__file__).resolve().parent.parent / "auth" / "migrations" / "003_live_trading_indexes.sql"
        if sql_file.exists():
            execute(sql_file.read_text())
            logger.info("Live trading indexes initialized")
    except Exception as e:
        logger.warning(f"Live trading indexes migration skipped: {e}")

    # Run factor workflow migration
    try:
        from pathlib import Path
        from backend.core.db import execute
        sql_file = Path(__file__).resolve().parent.parent / "auth" / "migrations" / "004_factor_workflow.sql"
        if sql_file.exists():
            execute(sql_file.read_text())
            logger.info("Factor workflow initialized")
    except Exception as e:
        logger.warning(f"Factor workflow migration skipped: {e}")

    from backend.system.health import start_health_monitor
    start_health_monitor()
    try:
        from backend.live_trading.qmt_fetcher import start_fetcher
        start_fetcher(interval=30)
    except Exception as e:
        logger.warning(f"QMT fetcher not available: {e}")

    # Start paper trading auto-scheduler
    try:
        from backend.live_trading.paper_engine import start_paper_scheduler
        start_paper_scheduler()
    except Exception as e:
        logger.warning(f"Paper scheduler not available: {e}")

    # Start auto-sync background loop
    try:
        from backend.data_sources.routes import create_table_aliases, start_auto_sync
        start_auto_sync()
        create_table_aliases()  # Create views for table name compatibility
    except Exception as e:
        logger.warning(f"Auto-sync/table-alias start failed: {e}")

    # Start stale task reclaimer (background loop — checks every 60s)
    _reclaimer_stop = asyncio.Event()

    async def _reclaim_stale_tasks_bg():
        while not _reclaimer_stop.is_set():
            try:
                from backend.system.training_nodes import reclaim_stale_tasks
                from backend.factors.routes_compute import reclaim_stale_compute_jobs
                reclaimed = reclaim_stale_tasks()
                if reclaimed:
                    logger.warning("Reclaimed %d stale task(s) from dead workers", reclaimed)
                reclaimed_jobs = reclaim_stale_compute_jobs()
                if reclaimed_jobs:
                    logger.warning("Reclaimed %d stale compute job(s)", reclaimed_jobs)
            except Exception as e:
                logger.warning(f"Stale task reclaimer error: {e}")
            await asyncio.sleep(60)

    _reclaimer_task = asyncio.create_task(_reclaim_stale_tasks_bg())

    logger.info("AlphaForge Dashboard started")
    yield
    _reclaimer_stop.set()
    _reclaimer_task.cancel()
    logger.info("AlphaForge Dashboard shutdown")
    close()


app = FastAPI(
    title="AlphaForge",
    description="ML-driven quantitative strategy research platform",
    version="2.0.0",
    lifespan=lifespan,
)

# ── Global Middleware ──

# CORS — explicit origins (wildcard is incompatible with allow_credentials).
# Dev frontend runs on 3001; production uses same-domain via nginx.
# For production, set CORS_ORIGIN env var to the actual domain (e.g. https://alphaforge.example.com).
_allowed_origins = [
    "http://localhost:3001",
    "http://127.0.0.1:3001",
]
if dev_origin := os.getenv("CORS_ORIGIN"):
    _allowed_origins.append(dev_origin)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Request ID Middleware ──
# Injects X-Request-ID into every request and logs it.

class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        from backend.core.logging import generate_request_id, set_request_id
        rid = generate_request_id()
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        return response

app.add_middleware(RequestIDMiddleware)

# ── Rate Limiting Middleware ──

class RateLimitMiddleware(BaseHTTPMiddleware):
    """Simple in-memory rate limiter for all API endpoints.

    Limits:
    - Write endpoints (POST/PUT/DELETE/PATCH): 60 req/min
    - Read endpoints (GET): 300 req/min
    """

    WRITE_LIMIT = 60
    READ_LIMIT = 300
    WINDOW = 60  # seconds
    MAX_KEYS = 10_000  # Cap memory usage

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._requests: dict[str, list[float]] = {}
        import time
        self._time = time.time

    def _cleanup(self):
        """Remove expired keys to cap memory usage."""
        now = self._time()
        cutoff = now - self.WINDOW
        expired = [k for k, v in self._requests.items() if not v or max(v) < cutoff]
        for k in expired:
            del self._requests[k]
        # If still too many, evict oldest
        if len(self._requests) > self.MAX_KEYS:
            by_oldest = sorted(self._requests.keys(), key=lambda k: min(self._requests[k], default=now))
            to_evict = len(self._requests) - self.MAX_KEYS
            for k in by_oldest[:to_evict]:
                del self._requests[k]

    async def dispatch(self, request: Request, call_next):
        ip = request.client.host if request.client else "unknown"
        path = request.url.path
        method = request.method

        # Skip non-API paths
        if not path.startswith("/api/"):
            return await call_next(request)

        key = f"{ip}:{method}:{path}"
        now = self._time()

        # Periodic cleanup to cap memory usage
        if len(self._requests) > self.MAX_KEYS // 2:
            self._cleanup()

        # Clean old entries
        if key in self._requests:
            self._requests[key] = [t for t in self._requests[key] if t > now - self.WINDOW]
        else:
            self._requests[key] = []

        limit = self.WRITE_LIMIT if method in ("POST", "PUT", "DELETE", "PATCH") else self.READ_LIMIT

        if len(self._requests[key]) >= limit:
            return JSONResponse(
                status_code=429,
                content={"detail": f"Rate limit exceeded. Max {limit} requests per {self.WINDOW}s."},
                headers={"Retry-After": str(self.WINDOW)},
            )

        self._requests[key].append(now)
        return await call_next(request)

app.add_middleware(RateLimitMiddleware)
logger.info("Rate limiting enabled (write: 60/min, read: 300/min)")


# ── Auth Middleware ──
# Design: GET/HEAD = public (read). POST/PUT/DELETE/PATCH = module-level access permission.
# Admin role = all permissions. Module permissions embedded in token.
# Public exceptions: /api/auth/login, /api/auth/health, /api/system/endpoints/register

_WRITE_METHODS = {"POST", "PUT", "DELETE", "PATCH"}

_PUBLIC_WRITE_PATHS = {
    "/api/auth/login",
    "/api/auth/health",
    "/api/system/endpoints/register",
}

_PUBLIC_READ_PATHS = {
    "/api/auth/me",              # any authenticated user can check their own identity
    "/api/auth/permissions/me",  # users can always check their own permissions
    "/api/system/health",        # system health status (read-only, all users)
    "/api/data/history/daily",   # worker fetch training data (read-only)
}

_PUBLIC_WRITE_PREFIXES = (
    "/api/system/endpoints/",       # endpoint heartbeat, unregister
)

_WORKER_TOKEN_PREFIXES = (
    "/api/training/nodes/",         # worker register, heartbeat, poll, result
)

_TRADING_TOKEN_PREFIXES = (
    "/api/trading/",                # trading terminal endpoints (history, trading, etc.)
)

# URL prefix → module name mapping for permission checks
_MODULE_MAP = [
    ("/api/factor/", "factor"),
    ("/api/data-pools/", "data"),
    ("/api/data/", "data"),
    ("/api/ml/", "ml"),
    ("/api/tasks/", "ml"),
    ("/api/training/", "ml"),
    ("/api/trading/", "trading"),   # unified trading (live + paper)
    ("/api/live/", "trading"),       # legacy compat
    ("/api/strategy/", "trading"),   # legacy compat
    ("/api/paper/", "trading"),      # legacy compat
    ("/api/system/", "system"),
    ("/api/auth/", "system"),
    ("/api/backtest/", "ml"),
]


def _resolve_module(path: str) -> str | None:
    """Resolve a URL path to a module name. Handles with/without trailing slash."""
    # Normalize: strip trailing slash for matching, but also check original
    normalized = path.rstrip("/")
    for prefix, module in _MODULE_MAP:
        prefix_stripped = prefix.rstrip("/")
        if normalized.startswith(prefix_stripped) or path.startswith(prefix):
            return module
    return None


def _check_user_auth(token: str, path: str, method: str) -> JSONResponse | None:
    """Check user authentication and module access.
    Returns JSONResponse with error if auth fails, None if authorized.
    Admin bypasses all checks. Non-admin must have access to the module.
    """
    try:
        from backend.auth import verify_token, get_user, ROLE_ADMIN, get_token_permissions, AVAILABLE_MODULES
    except ImportError:
        logger.error("Auth module unavailable; denying request")
        return JSONResponse(status_code=503, content={"detail": "Authentication service unavailable"})

    if not token:
        return JSONResponse(status_code=401, content={"detail": "Authentication required"})

    username = verify_token(token)
    if not username:
        return JSONResponse(status_code=401, content={"detail": "Token expired or invalid"})

    user = get_user(username)
    if not user:
        return JSONResponse(status_code=401, content={"detail": "User not found"})

    # Admin has all permissions
    if user.role == ROLE_ADMIN:
        return None

    # Check module-level permission from token
    module = _resolve_module(path)
    if module is None:
        # Unknown module: require admin
        return JSONResponse(status_code=403, content={"detail": "Admin access required"})

    perms = get_token_permissions(token)
    if perms is None:
        return JSONResponse(status_code=403, content={"detail": "Token outdated. Please log in again."})

    if not perms.get(module, False):
        return JSONResponse(
            status_code=403,
            content={"detail": f"Access denied for module '{module}'"},
        )

    return None


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        method = request.method

        # Worker endpoints — handled by dedicated auth below, skip user auth
        if path.startswith(_WORKER_TOKEN_PREFIXES):
            pass  # Fall through to worker auth section
        # Always allow GET/HEAD for public paths
        elif method not in _WRITE_METHODS:
            if path in _PUBLIC_READ_PATHS or path in _PUBLIC_WRITE_PATHS:
                return await call_next(request)
            # Check read permission for module endpoints
            module = _resolve_module(path)
            if module:
                token = request.cookies.get("af_token")
                error = _check_user_auth(token, path, method)
                if error:
                    return error
            return await call_next(request)

        if path in _PUBLIC_WRITE_PATHS or path.startswith(_PUBLIC_WRITE_PREFIXES):
            return await call_next(request)

        # Worker auth for training node endpoints
        # POST /register uses WORKER_SECRET (one-time). All other endpoints use JWT Bearer token.
        if path.startswith(_WORKER_TOKEN_PREFIXES):
            worker_secret = os.environ.get("WORKER_SECRET")
            if not worker_secret:
                return JSONResponse(status_code=503, content={"detail": "Worker auth not configured"})

            # Registration — uses WORKER_SECRET (one-time bootstrap)
            if path.rstrip("/").endswith("/register") and method == "POST":
                secret = request.headers.get("X-Worker-Token", "")
                if not secret or not hmac.compare_digest(secret, worker_secret):
                    return JSONResponse(status_code=401, content={"detail": "Invalid worker secret"})
                return await call_next(request)

            # All other endpoints — require JWT Bearer token
            auth_header = request.headers.get("Authorization", "")
            if not auth_header.startswith("Bearer "):
                return JSONResponse(status_code=401, content={"detail": "Worker JWT token required"})
            from backend.auth import verify_worker_token
            worker_info = verify_worker_token(auth_header[7:])
            if not worker_info:
                return JSONResponse(status_code=401, content={"detail": "Invalid or expired worker token"})
            return await call_next(request)

        # Trading terminal auth for trading endpoints
        # POST /register uses TRADING_SECRET. All other endpoints use JWT Bearer token.
        if path.startswith(_TRADING_TOKEN_PREFIXES):
            trading_secret = os.environ.get("TRADING_SECRET")
            if not trading_secret:
                return JSONResponse(status_code=503, content={"detail": "Trading auth not configured"})

            # Registration — uses TRADING_SECRET (one-time bootstrap)
            if "/auth/register" in path and method == "POST":
                secret = request.headers.get("X-Trading-Secret", "")
                if not secret or not hmac.compare_digest(secret, trading_secret):
                    return JSONResponse(status_code=401, content={"detail": "Invalid trading secret"})
                return await call_next(request)

            # Token refresh — requires valid Bearer token
            if "/auth/refresh" in path and method == "POST":
                auth_header = request.headers.get("Authorization", "")
                if not auth_header.startswith("Bearer "):
                    return JSONResponse(status_code=401, content={"detail": "Bearer token required"})
                from backend.auth import verify_trading_token
                info = verify_trading_token(auth_header[7:])
                if not info:
                    return JSONResponse(status_code=401, content={"detail": "Invalid or expired token"})
                return await call_next(request)

            # All other trading endpoints — require JWT Bearer token
            auth_header = request.headers.get("Authorization", "")
            if auth_header.startswith("Bearer "):
                from backend.auth import verify_trading_token
                trading_info = verify_trading_token(auth_header[7:])
                if not trading_info:
                    return JSONResponse(status_code=401, content={"detail": "Invalid or expired trading token"})
                return await call_next(request)

            # Allow legacy X-Api-Token for backward compatibility (backend-to-QMT requests)
            legacy_token = request.headers.get("X-Api-Token", "")
            if legacy_token:
                # Check against stored token in metadata table
                try:
                    from backend.core.db import query
                    rows = query("SELECT value FROM metadata WHERE key = 'trading_api_token'")
                    if rows and rows[0]["value"] == legacy_token:
                        return await call_next(request)
                except Exception:
                    pass
                return JSONResponse(status_code=401, content={"detail": "Invalid token"})

            return JSONResponse(status_code=401, content={"detail": "Trading JWT token or X-Api-Token required"})

        # Auto-create admin on first run if no users exist.
        # Requires ALPHAFORGE_ADMIN_USER and ALPHAFORGE_ADMIN_PASSWORD env vars.
        if not _has_any_user():
            from backend.auth import ROLE_ADMIN, create_user
            admin_user = os.environ.get("ALPHAFORGE_ADMIN_USER")
            admin_pass = os.environ.get("ALPHAFORGE_ADMIN_PASSWORD")
            if not admin_user or not admin_pass:
                logger.error(
                    "No users exist and ALPHAFORGE_ADMIN_USER / ALPHAFORGE_ADMIN_PASSWORD "
                    "not set. Set these env vars and restart to create the initial admin."
                )
                return JSONResponse(status_code=503, content={"detail": "Admin account not configured"})
            try:
                create_user(admin_user, admin_pass, ROLE_ADMIN)
                logger.info(f"Auto-created admin user: {admin_user}")
            except ValueError:
                pass  # Another concurrent request already created the admin
            from backend.auth import invalidate_role_cache
            invalidate_role_cache()
            return await call_next(request)

        token = request.cookies.get("af_token")
        error = _check_user_auth(token, path, request.method)
        if error:
            return error

        return await call_next(request)


app.add_middleware(AuthMiddleware)


# ── Global Exception Handlers ──────────────────────────────────────────────

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled exception: %s", exc)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


# Serve Vue frontend (built output)
vue_dist = PROJECT_ROOT / "frontend" / "vue" / "dist"

if vue_dist.exists():
    app.mount("/assets", StaticFiles(directory=str(vue_dist / "assets")), name="vue_assets")


@app.get("/")
async def root():
    vue_index = vue_dist / "index.html"
    if vue_index.exists():
        return FileResponse(str(vue_index))
    return {"message": "AlphaForge API", "version": "2.0.0"}


@app.get("/health")
def health():
    return {"status": "ok", "version": "2.0.0"}


# ═══════════════════════════════════════════════════════════
# Include API routes
# ═══════════════════════════════════════════════════════════

# Initialize DB schema before importing routes that depend on tables
from backend.core.db import init_schema as _init_db

_init_db()

try:
    from backend.backtest.routes import router as ml_router
    app.include_router(ml_router)
except ImportError as e:
    logger.warning(f"ML routes not available: {e}")

try:
    from backend.live_trading.routes import router as live_router
    app.include_router(live_router)
except ImportError as e:
    logger.warning(f"Live routes not available: {e}")

# Unified trading API (paper + live)
try:
    from backend.trading import trading_router
    app.include_router(trading_router)
except ImportError as e:
    logger.warning(f"Trading routes not available: {e}")

# Data management APIs
try:
    from backend.env_registry.routes import router as training_router
    app.include_router(training_router)
except ImportError as e:
    logger.warning(f"Training routes not available: {e}")

try:
    from backend.data_sources.routes import router as data_router
    app.include_router(data_router)
except ImportError as e:
    logger.warning(f"Data routes not available: {e}")

# Stock pool management
try:
    from backend.data_sources.stock_pool_routes import router as pool_router
    app.include_router(pool_router)
except ImportError as e:
    logger.warning(f"Stock pool routes not available: {e}")

# Factor mining/testing API
try:
    from backend.factors.routes import router as factor_router
    app.include_router(factor_router)
except ImportError as e:
    logger.warning(f"Factor routes not available: {e}")

# Strategy factory/registry/components API
try:
    from backend.strategies.routes import deploy_router
    from backend.strategies.routes import router as strategy_router
    app.include_router(strategy_router)
    app.include_router(deploy_router)
except ImportError as e:
    logger.warning(f"Strategy routes not available: {e}")

# Strategy Studio API (create → backtest → deploy)
try:
    from backend.strategies.studio_routes import router as studio_router
    app.include_router(studio_router)
except ImportError as e:
    logger.warning(f"Strategy Studio routes not available: {e}")

# Factor strategy API
try:
    from backend.strategies.factor_strategy_routes import router as factor_strategy_router
    app.include_router(factor_strategy_router)
except ImportError as e:
    logger.warning(f"Factor strategy routes not available: {e}")

# System monitoring API
try:
    from backend.system.routes import router as system_router
    app.include_router(system_router)
except ImportError as e:
    logger.warning(f"System routes not available: {e}")

# System health monitor
try:
    from backend.system.health import router as health_router
    app.include_router(health_router)
except ImportError as e:
    logger.warning(f"System health routes not available: {e}")

# System settings (centralized configuration)
try:
    from backend.system.settings import router as settings_router
    app.include_router(settings_router)
except ImportError as e:
    logger.warning(f"System settings routes not available: {e}")

# System schedules (background task status)
try:
    from backend.system.schedules import router as schedules_router
    app.include_router(schedules_router)
except ImportError as e:
    logger.warning(f"System schedules routes not available: {e}")

# Trading terminal auth (JWT registration + refresh)
try:
    from backend.system.trading_auth import router as trading_auth_router
    app.include_router(trading_auth_router)
except ImportError as e:
    logger.warning(f"Trading auth routes not available: {e}")

# Unified endpoint management
try:
    from backend.system.endpoints import router as endpoints_router
    app.include_router(endpoints_router)
except ImportError as e:
    logger.warning(f"Endpoints routes not available: {e}")

# Training node management (remote GPU workers)
try:
    from backend.system.training_nodes import router as training_nodes_router
    app.include_router(training_nodes_router)
except ImportError as e:
    logger.warning(f"Training node routes not available: {e}")

# Task management API
try:
    from backend.tasks.routes import router as task_router
    app.include_router(task_router)
except ImportError as e:
    logger.warning(f"Task routes not available: {e}")

# Paper trading APIs
try:
    from backend.live_trading.paper_trading import router as paper_router
    app.include_router(paper_router)
except ImportError as e:
    logger.warning(f"Paper trading routes not available: {e}")

# Factor portfolio paper trading deploy APIs
try:
    from backend.live_trading.paper_engine import router as paper_engine_router
    app.include_router(paper_engine_router)
except ImportError as e:
    logger.warning(f"Paper engine routes not available: {e}")

# Authentication APIs
try:
    from backend.auth.routes import router as auth_router
    app.include_router(auth_router)
except ImportError as e:
    logger.warning(f"Auth routes not available: {e}")


# Strategy management (CRUD + sandboxed execution)
try:
    from backend.strategies.management import router as mgmt_router
    app.include_router(mgmt_router)
except ImportError as e:
    logger.warning(f"Strategy management routes not available: {e}")


# ═══════════════════════════════════════════════════════════
# SPA Fallback — must be AFTER all API routes
# ═══════════════════════════════════════════════════════════

@app.get("/{path:path}")
async def spa_fallback(path: str):
    if path.startswith("api/") or path.startswith("assets/"):
        raise HTTPException(status_code=404)
    vue_index = vue_dist / "index.html"
    if vue_index.exists():
        return FileResponse(str(vue_index))
    raise HTTPException(status_code=404)


if __name__ == "__main__":
    import uvicorn

    logger.info(f"Starting AlphaForge Dashboard on port {PORT}")
    uvicorn.run(app, host=HOST, port=PORT, reload=True)
