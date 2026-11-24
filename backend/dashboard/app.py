"""AlphaForge Dashboard — 因子管理平台

Serves frontend + factor/system API routes.
"""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

# Load .env from project root. Real process/container env wins over the file.
env_path = Path(__file__).resolve().parent.parent.parent
load_dotenv(env_path / ".env", override=False)

# Structured logging (JSON in production, readable in dev)
from backend.core.logging import setup_structured_logging  # noqa: E402

use_json = os.getenv("LOG_FORMAT", "text").lower() == "json"
setup_structured_logging(level="INFO", json_format=use_json)
logger = logging.getLogger(__name__)

# Project root = AlphaForge/
PROJECT_ROOT = env_path

# ── Configuration ──

HOST = os.getenv("DASHBOARD_HOST", "0.0.0.0")
PORT = int(os.getenv("DASHBOARD_PORT", "8200"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    from backend.core.db import close, init_pool, init_schema
    from backend.core.market_db import close_market_pool, init_market_pool

    try:
        init_pool()
        if init_schema():
            logger.info("PostgreSQL initialized and ready")
        else:
            logger.error("PostgreSQL schema initialization failed")
    except Exception as e:
        logger.error("PostgreSQL unavailable: %s", e)

    try:
        from backend.indicators import tradingview

        seeded = tradingview.seed()
        if seeded:
            logger.info("TradingView library ready (%s scripts)", seeded)
    except Exception as e:
        logger.warning("TradingView library seeding skipped: %s", e)

    try:
        from backend.system import settings as system_settings

        system_settings.apply_runtime_settings()
    except Exception as e:
        logger.warning("Runtime settings not applied: %s", e)

    try:
        from backend.runtime import sandbox as script_sandbox

        sandbox_info = script_sandbox.info()
        logger.info(
            "Script sandbox: %s (requested %s)",
            sandbox_info["effective"],
            sandbox_info["requested"],
        )
        if sandbox_info.get("warning"):
            logger.warning("Script sandbox: %s", sandbox_info["warning"])
    except Exception as e:
        logger.warning("Script sandbox status unavailable: %s", e)

    try:
        init_market_pool()
        logger.info("Market database pool ready")
    except Exception as e:
        logger.warning("Market database unavailable: %s", e)

    from backend.system.health import start_health_monitor

    start_health_monitor()

    try:
        from backend.trading.brokers import seed_defaults

        if seed_defaults():
            logger.info("Seeded the default paper broker connection")
    except Exception as e:
        logger.warning("Broker seed skipped: %s", e)

    try:
        from backend.datafeed.scheduler import SCHEDULER

        SCHEDULER.start()
    except Exception as e:
        logger.warning("Data scheduler unavailable: %s", e)

    logger.info("AlphaForge Dashboard started")
    yield
    logger.info("AlphaForge Dashboard shutdown")
    try:
        from backend.datafeed.scheduler import SCHEDULER

        SCHEDULER.stop()
    except Exception:
        pass
    try:
        from backend.datafeed.store import close_pools

        close_pools()
    except Exception:
        pass
    close()
    close_market_pool()


app = FastAPI(
    title="AlphaForge",
    description="Factor research and management platform",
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
        from backend.core.logging import generate_request_id

        rid = generate_request_id()
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        return response


app.add_middleware(RequestIDMiddleware)

# ── Token Auth Middleware ──
# Per-project API tokens. REQUIRE_API_TOKEN=false (default): middleware is
# permissive and resolves tokens only for scope checks. REQUIRE_API_TOKEN=true:
# missing/invalid tokens get 401 on /api/* paths.

from backend.auth_tokens import TokenAuthMiddleware  # noqa: E402

# Always mounted; the per-request is_required() check is the actual gate.
# This lets tests (and operators) flip REQUIRE_API_TOKEN at runtime without
# restarting the process.
app.add_middleware(TokenAuthMiddleware)
logger.info(
    "API token auth wired (REQUIRE_API_TOKEN=%s, ALPHAFORGE_API_TOKEN=%s)",
    os.getenv("REQUIRE_API_TOKEN", "false"),
    "set" if os.getenv("ALPHAFORGE_API_TOKEN") else "unset",
)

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
            by_oldest = sorted(
                self._requests.keys(), key=lambda k: min(self._requests[k], default=now)
            )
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

        limit = (
            self.WRITE_LIMIT if method in ("POST", "PUT", "DELETE", "PATCH") else self.READ_LIMIT
        )

        if len(self._requests[key]) >= limit:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": f"Rate limit exceeded. Max {limit} requests per {self.WINDOW}s."
                },
                headers={"Retry-After": str(self.WINDOW)},
            )

        self._requests[key].append(now)
        return await call_next(request)


app.add_middleware(RateLimitMiddleware)
logger.info("Rate limiting enabled (write: 60/min, read: 300/min)")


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
    """Liveness probe alias — kept for backward compat. Use /health/live for new code."""
    return live()


@app.get("/health/live")
def live():
    """Liveness probe: the process is up and the event loop is responsive.

    Returns 200 unconditionally. Suitable for Kubernetes liveness probe —
    failing this restarts the pod. Does NOT check dependencies.
    """
    return {"status": "ok", "version": "2.0.0"}


@app.get("/health/ready")
def ready():
    """Readiness probe: PostgreSQL is reachable and the schema exists.

    Suitable for Kubernetes readiness probe — failing this takes the pod
    out of the load balancer until the underlying issue clears.
    """
    from backend.core.db import is_available, query
    from backend.core.market_db import check_permissions

    checks: dict = {}

    if not is_available():
        checks["database"] = {"status": "down", "detail": "PostgreSQL not reachable"}
    else:
        try:
            row = query(
                "SELECT COUNT(*) AS n FROM information_schema.tables "
                "WHERE table_schema = current_schema()"
            )
            checks["database"] = {
                "status": "ok",
                "tables": int(row[0]["n"]) if row else 0,
            }
        except Exception as e:
            checks["database"] = {"status": "down", "error": str(e)}

    # Market data is reported for operators but does not gate readiness: the
    # registry still serves metadata and pushed IC when bars are unreachable.
    market = check_permissions()
    checks["market_data"] = {
        "status": "ok" if market.get("reachable") and market.get("can_select") else "down",
        **({"error": market["error"]} if market.get("error") else {}),
    }

    ready_ok = checks["database"].get("status") == "ok"
    payload = {
        "status": "ok" if ready_ok else "degraded",
        "version": "2.0.0",
        "checks": checks,
    }
    if ready_ok:
        return payload
    return JSONResponse(status_code=503, content=payload)


# ═══════════════════════════════════════════════════════════
# Include API routes
# ═══════════════════════════════════════════════════════════

# Factor registry API
try:
    from backend.factors.routes import router as factor_router

    app.include_router(factor_router)
except ImportError as e:
    logger.warning(f"Factor routes not available: {e}")

# Data module API (market + reference data acquisition)
try:
    from backend.datafeed.routes import router as data_router

    app.include_router(data_router)
except ImportError as e:
    logger.warning(f"Data routes not available: {e}")

# Market catalog (asset classes, universes, coverage)
try:
    from backend.markets.routes import router as market_router

    app.include_router(market_router)
except ImportError as e:
    logger.warning(f"Market routes not available: {e}")

# Indicators module API (technical indicator library)
try:
    from backend.indicators.routes import router as indicator_router

    app.include_router(indicator_router)
except ImportError as e:
    logger.warning(f"Indicator routes not available: {e}")

# User-authored Python indicators and strategies (sandboxed runtime)
try:
    from backend.runtime.routes import router as script_router

    app.include_router(script_router)
except ImportError as e:
    logger.warning(f"Script routes not available: {e}")

try:
    from backend.runtime.strategy_routes import router as strategy_script_router

    app.include_router(strategy_script_router)
except ImportError as e:
    logger.warning(f"Strategy script routes not available: {e}")

# Strategies, backtest and trading modules
try:
    from backend.strategies.routes import router as strategy_router

    app.include_router(strategy_router)
except ImportError as e:
    logger.warning(f"Strategy routes not available: {e}")

try:
    from backend.backtest.routes import router as backtest_router

    app.include_router(backtest_router)
except ImportError as e:
    logger.warning(f"Backtest routes not available: {e}")

try:
    from backend.trading.routes import router as trading_router

    app.include_router(trading_router)
except ImportError as e:
    logger.warning(f"Trading routes not available: {e}")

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
