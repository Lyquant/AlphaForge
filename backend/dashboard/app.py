"""AlphaForge Dashboard — 因子管理平台

Serves frontend + factor/system API routes.
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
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
    from backend.core.config import app_env, schema_auto_init, validate_startup
    from backend.core.db import close, init_pool, init_schema
    from backend.core.market_db import close_market_pool, init_market_pool

    problems = validate_startup()
    if problems:
        message = "Refusing to start: " + "; ".join(problems)
        logger.error(message)
        raise RuntimeError(message)
    logger.info("Starting AlphaForge in %s mode", app_env())

    try:
        init_pool()
        if schema_auto_init():
            if init_schema():
                logger.info("PostgreSQL initialized and ready")
            else:
                logger.error("PostgreSQL schema initialization failed")
        else:
            logger.info("Schema auto-init disabled; expecting scripts/migrate.py")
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
        from backend.agent import definitions as agent_definitions
        from backend.agent import skills as agent_skills

        agent_definitions.ensure_seeded()
        agent_skills.ensure_seeded()
        from backend.agent import settings as agent_model_settings

        agent_model_settings.ensure_default_model()
    except Exception as e:
        logger.warning("Agent definitions seeding skipped: %s", e)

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
        from backend.trading.brokers import seed_data_defaults, seed_defaults

        if seed_defaults():
            logger.info("Seeded the default paper broker connection")
        if seed_data_defaults():
            logger.info("Seeded the shared Eastmoney data connection")
    except Exception as e:
        logger.warning("Broker seed skipped: %s", e)

    try:
        from backend.markets.quotes import seed_defaults as seed_quote_feeds

        seeded = seed_quote_feeds()
        if seeded:
            logger.info("Seeded %s default quote feeds", seeded)
    except Exception as e:
        logger.warning("Quote feed seed skipped: %s", e)

    try:
        from backend.markets.history import seed_defaults as seed_history_feeds

        seeded = seed_history_feeds()
        if seeded:
            logger.info("Seeded %s default history feeds", seeded)
    except Exception as e:
        logger.warning("History feed seed skipped: %s", e)

    try:
        from backend.markets.instruments import seed_forex_extras

        seeded = seed_forex_extras()
        if seeded:
            logger.info("Seeded %s extra forex instruments (metals and CNH)", seeded)
    except Exception as e:
        logger.warning("Forex extras seed skipped: %s", e)

    if os.getenv("SEED_INSTRUMENT_RULES", "true").strip().lower() not in ("0", "false", "no", "off"):
        try:
            from backend.markets.rules import seed_defaults as seed_instrument_rules

            seeded = seed_instrument_rules()
            if seeded:
                logger.info("Seeded %s instrument rule rows", seeded)
        except Exception as e:
            logger.warning("Instrument rule seed skipped: %s", e)

    try:
        from backend.datafeed.scheduler import SCHEDULER

        SCHEDULER.start()
    except Exception as e:
        logger.warning("Data scheduler unavailable: %s", e)

    try:
        from backend.core.retention import start_thread as start_retention

        start_retention()
    except Exception as e:
        logger.warning("Retention thread unavailable: %s", e)

    try:
        from backend.indicators.alerts import start_scheduler as start_alert_scheduler

        start_alert_scheduler()
    except Exception as e:
        logger.warning("Indicator alert scheduler unavailable: %s", e)

    try:
        from backend.agent.schedule import start_scheduler as start_agent_scheduler

        start_agent_scheduler()
    except Exception as e:
        logger.warning("Agent scheduler unavailable: %s", e)

    try:
        from backend.agent.tasks import start_scheduler as start_task_scheduler

        start_task_scheduler()
    except Exception as e:
        logger.warning("Agent task scheduler unavailable: %s", e)

    try:
        from backend.core.realtime import hub as realtime_hub

        realtime_hub.start(asyncio.get_running_loop())
    except Exception as e:
        logger.warning("Realtime listener unavailable: %s", e)

    logger.info("AlphaForge Dashboard started")
    yield
    logger.info("AlphaForge Dashboard shutdown")
    try:
        from backend.core.realtime import hub as realtime_hub

        realtime_hub.stop()
    except Exception:
        pass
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
    try:
        from backend.agent.schedule import stop_scheduler as stop_agent_scheduler

        stop_agent_scheduler()
    except Exception:
        pass
    try:
        from backend.agent.tasks import stop_scheduler as stop_task_scheduler

        stop_task_scheduler()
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
    # Desktop shells: Tauri serves from a custom scheme, Electron from its own
    # window origin. The browser keeps the two dev origins above.
    "tauri://localhost",
    "https://tauri.localhost",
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
# Injects X-Request-ID into every request and logs it. Registered last so it is
# the outermost middleware: auth and rate-limit denials carry the id too.


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        from backend.core.logging import generate_request_id, set_request_id

        rid = (request.headers.get("X-Request-ID") or "").strip()
        if rid:
            token = set_request_id(rid)
        else:
            rid = generate_request_id()
            token = None
        try:
            response = await call_next(request)
        finally:
            if token is not None:
                from backend.core.logging import request_id_ctx

                request_id_ctx.reset(token)
        response.headers["X-Request-ID"] = rid
        return response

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
    """Rate limiter; in-process by default, PostgreSQL-backed when configured.

    Limits:
    - Write endpoints (POST/PUT/DELETE/PATCH): 60 req/min
    - Read endpoints (GET): 300 req/min
    """

    WRITE_LIMIT = 60
    READ_LIMIT = 300
    WINDOW = 60

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api/"):
            return await call_next(request)
        if path in ("/api/system/ready", "/api/system/metrics"):
            return await call_next(request)

        from backend.auth_tokens import request_identity
        from backend.core.logging import get_request_id
        from backend.core.ratelimit import check

        try:
            ident = request_identity(request)
        except Exception:  # noqa: BLE001 - a token-store outage must not 500 every request
            ident = None
        project = (ident.project_name if ident else "") or "anonymous"
        ip = request.client.host if request.client else "unknown"
        if os.getenv("TRUST_PROXY_HEADERS", "false").lower() in ("1", "true", "yes"):
            forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
            if forwarded:
                ip = forwarded
        bucket = "|".join(path.split("/")[:3])
        write = request.method in ("POST", "PUT", "DELETE", "PATCH")
        limit = self.WRITE_LIMIT if write else self.READ_LIMIT
        # Reads and writes share a path prefix; separate counters so busy quote
        # polling cannot exhaust the much smaller write allowance.
        allowed, _count = check(
            f"{project}:{ip}:{bucket}:{'w' if write else 'r'}", limit, self.WINDOW
        )
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": f"Rate limit exceeded. Max {limit} requests per {self.WINDOW}s."},
                headers={
                    "Retry-After": str(self.WINDOW),
                    "X-Request-ID": get_request_id(),
                },
            )
        return await call_next(request)


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        import time

        from backend.core.metrics import observe

        started = time.perf_counter()
        response = await call_next(request)
        route = request.scope.get("route")
        template = getattr(route, "path", None) or "unmatched"
        # A stream lives for as long as the client keeps it open; recording that
        # as request latency would drown the histogram.
        if response.headers.get("X-AlphaForge-Stream"):
            return response
        observe(request.method, template, response.status_code, time.perf_counter() - started)
        return response

app.add_middleware(RateLimitMiddleware)
app.add_middleware(MetricsMiddleware)
app.add_middleware(RequestIDMiddleware)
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

    try:
        from backend.core.schema_version import SCHEMA_VERSION, current_version

        current = current_version()
        checks["schema"] = {
            "status": "ok" if current == SCHEMA_VERSION else "degraded",
            "current": current,
            "expected": SCHEMA_VERSION,
        }
    except Exception as e:  # noqa: BLE001
        checks["schema"] = {"status": "down", "error": str(e)}

    if os.getenv("WORKER_MODE", "inline").strip().lower() == "external":
        try:
            from backend.core.jobs import worker_status

            workers = worker_status()
            fresh = [
                worker
                for worker in workers
                if worker.get("age_seconds") is not None
                and float(worker["age_seconds"]) <= 120
            ]
            covered: set[str] = set()
            for worker in fresh:
                covered.update(
                    part.strip()
                    for part in str(worker.get("types") or "").split(",")
                    if part.strip()
                )
                if worker.get("role"):
                    covered.add(str(worker["role"]))
            required = [
                part.strip()
                for part in os.getenv("WORKER_REQUIRED_TYPES", "backtest").split(",")
                if part.strip()
            ]
            missing = [job_type for job_type in required if job_type not in covered]
            checks["worker"] = {
                "status": "ok" if fresh and not missing else "down",
                "count": len(fresh),
                "required_types": required,
                "missing_types": missing,
                "last_poll_age_seconds": (
                    float(fresh[0]["age_seconds"]) if fresh else None
                ),
            }
        except Exception as e:  # noqa: BLE001
            checks["worker"] = {"status": "down", "error": str(e)}

    ready_ok = checks["database"].get("status") == "ok"
    if checks["schema"].get("status") != "ok":
        ready_ok = False
    if checks.get("worker", {}).get("status") == "down":
        ready_ok = False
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

try:
    from backend.agent.settings_routes import router as agent_settings_router

    app.include_router(agent_settings_router)
except ImportError as e:
    logger.warning(f"Assistant settings routes not available: {e}")

try:
    from backend.agent.assistant_routes import chart_router as chart_assistant_router
    from backend.agent.assistant_routes import strategy_router as strategy_assistant_router

    app.include_router(strategy_assistant_router)
    app.include_router(chart_assistant_router)
except ImportError as e:
    logger.warning(f"Assistant routes not available: {e}")

try:
    from backend.agent.rsi_routes import router as agent_rsi_router

    app.include_router(agent_rsi_router)
except ImportError as e:
    logger.warning(f"Assistant learning/task routes not available: {e}")

# System monitoring API
try:
    from backend.system.routes import router as system_router

    app.include_router(system_router)
except ImportError as e:
    logger.warning(f"System routes not available: {e}")

try:
    from backend.system.search import router as search_router
    app.include_router(search_router)
except ImportError as e:
    logger.warning(f"Search routes not available: {e}")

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

# Cross-module job queue (Task Center)
try:
    from backend.core.job_routes import router as jobs_router
    app.include_router(jobs_router)

    from backend.realtime.routes import router as realtime_router
    app.include_router(realtime_router)
except ImportError as e:
    logger.warning(f"Job routes not available: {e}")


# ═══════════════════════════════════════════════════════════
# SPA Fallback — must be AFTER all API routes
# ═══════════════════════════════════════════════════════════


def _route_paths(routes) -> set[str]:
    """Collect paths from FastAPI's lazily included routers too."""
    paths: set[str] = set()
    for route in routes:
        path = getattr(route, "path", None)
        if path:
            paths.add(path)
        nested = getattr(route, "original_router", None)
        if nested is not None:
            paths.update(_route_paths(getattr(nested, "routes", [])))
    return paths


_ROUTE_PATHS = _route_paths(app.router.routes)


@app.get("/{path:path}")
async def spa_fallback(path: str, request: Request):
    if path.startswith("assets/"):
        raise HTTPException(status_code=404)
    if path.startswith("api/"):
        # The catch-all otherwise swallows Starlette's slash redirect for
        # collection endpoints such as /api/jobs and /api/strategy.
        target = "/" + path + "/"
        if target in _ROUTE_PATHS:
            query = request.url.query
            return RedirectResponse(
                target + (f"?{query}" if query else ""), status_code=307
            )
        raise HTTPException(status_code=404)
    vue_index = vue_dist / "index.html"
    if vue_index.exists():
        return FileResponse(str(vue_index))
    raise HTTPException(status_code=404)


if __name__ == "__main__":
    import uvicorn

    logger.info(f"Starting AlphaForge Dashboard on port {PORT}")
    uvicorn.run(app, host=HOST, port=PORT, reload=True)
