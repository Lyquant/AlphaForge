"""AlphaForge Dashboard — 策略管理平台

Original project restored. Serves frontend + API routes.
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

# Load .env from project root
env_path = Path(__file__).resolve().parent.parent.parent
load_dotenv(env_path / ".env")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Project root = AlphaForge/
PROJECT_ROOT = env_path

# ── Configuration ──
from backend.core.config import DATA_ROOT

HOST = os.getenv("DASHBOARD_HOST", "0.0.0.0")
PORT = int(os.getenv("DASHBOARD_PORT", "8200"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize PostgreSQL if configured
    from backend.core.db import close, init_schema
    pg_ok = init_schema()
    if pg_ok:
        logger.info("PostgreSQL initialized and ready")
    else:
        logger.warning("PostgreSQL not available")

    from backend.system.health import start_health_monitor
    start_health_monitor()
    try:
        from backend.live_trading.qmt_fetcher import start_fetcher
        start_fetcher(interval=30)
    except Exception as e:
        logger.warning(f"QMT fetcher not available: {e}")
    logger.info("AlphaForge Dashboard started")
    yield
    logger.info("AlphaForge Dashboard shutdown")
    close()


app = FastAPI(
    title="AlphaForge",
    description="ML-driven quantitative strategy research platform",
    version="2.0.0",
    lifespan=lifespan,
)

# CORS: allow credentials requires explicit origins (wildcard is incompatible).
# Dev frontend runs on 3001; production uses same-domain via nginx (no CORS needed).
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


# ── Auth Middleware ──
# Design: GET = public, POST/PUT/DELETE/PATCH = admin required.
# Public exceptions: /api/auth/login, /api/auth/health, /health

_WRITE_METHODS = {"POST", "PUT", "DELETE", "PATCH"}

_PUBLIC_WRITE_PATHS = {
    "/api/auth/login",
    "/api/auth/health",
    "/api/system/endpoints/register",
}

_PUBLIC_WRITE_PREFIXES = (
    "/api/system/endpoints/",       # endpoint heartbeat, unregister
)

_WORKER_TOKEN_PREFIXES = (
    "/api/training/nodes/",         # worker register, heartbeat, poll, result
)


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method not in _WRITE_METHODS:
            return await call_next(request)

        path = request.url.path
        if path in _PUBLIC_WRITE_PATHS or path.startswith(_PUBLIC_WRITE_PREFIXES):
            return await call_next(request)

        # Worker token auth for training node endpoints
        if path.startswith(_WORKER_TOKEN_PREFIXES):
            worker_secret = os.environ.get("WORKER_SECRET")
            if not worker_secret:
                return JSONResponse(status_code=503, content={"detail": "Worker auth not configured"})
            header = request.headers.get("X-Worker-Token", "")
            if not header:
                return JSONResponse(status_code=401, content={"detail": "Worker token required"})
            import hmac
            if not hmac.compare_digest(header, worker_secret):
                return JSONResponse(status_code=403, content={"detail": "Invalid worker token"})
            return await call_next(request)

        from backend.auth import verify_token, get_user, count_users

        # Auto-create admin on first run if no users exist.
        # Requires ALPHAFORGE_ADMIN_USER and ALPHAFORGE_ADMIN_PASSWORD env vars.
        if count_users() == 0:
            from backend.auth import create_user, ROLE_ADMIN
            admin_user = os.environ.get("ALPHAFORGE_ADMIN_USER")
            admin_pass = os.environ.get("ALPHAFORGE_ADMIN_PASSWORD")
            if not admin_user or not admin_pass:
                logger.error(
                    "No users exist and ALPHAFORGE_ADMIN_USER / ALPHAFORGE_ADMIN_PASSWORD "
                    "not set. Set these env vars and restart to create the initial admin."
                )
                return JSONResponse(status_code=503, content={"detail": "Admin account not configured"})
            create_user(admin_user, admin_pass, ROLE_ADMIN)
            logger.info(f"Auto-created admin user: {admin_user}")
            return await call_next(request)

        token = request.cookies.get("af_token")
        if not token:
            return JSONResponse(status_code=401, content={"detail": "Authentication required"})

        username = verify_token(token)
        if not username:
            return JSONResponse(status_code=401, content={"detail": "Token expired or invalid"})

        user = get_user(username)
        if not user:
            return JSONResponse(status_code=401, content={"detail": "User not found"})
        if user.role != "admin":
            return JSONResponse(status_code=403, content={"detail": "Admin access required"})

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

try:
    from backend.data_sources.quality_routes import router as quality_router
    app.include_router(quality_router)
except ImportError as e:
    logger.warning(f"Data quality routes not available: {e}")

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

# Dashboard summary APIs (data overview for frontend)
try:
    from backend.data_sources.summary_routes import router as summary_router
    app.include_router(summary_router)
except ImportError as e:
    logger.warning(f"Dashboard summary routes not available: {e}")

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
