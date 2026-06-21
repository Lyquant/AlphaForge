"""数据管道配置"""

import os
from pathlib import Path
from dataclasses import dataclass, field
from datetime import datetime, date

# Base directory for all data storage
_DATA_ROOT = Path(__file__).parent.parent / "data" / "runtime"
DATA_ROOT = Path(os.environ.get("DATA_ROOT", _DATA_ROOT))

# Storage paths
DAILY_DATA_DIR = DATA_ROOT / "daily"
MINUTE_DATA_DIR = DATA_ROOT / "minute"
FUNDAMENTAL_DB = DATA_ROOT / "fundamental.db"
METADATA_DIR = DATA_ROOT / "metadata"
LOG_DIR = DATA_ROOT / "logs"

# qlib integration
QLIB_DATA_DIR = DATA_ROOT / "qlib"
QLIB_PROVIDER_CONFIG = {
    "provider_uri": str(QLIB_DATA_DIR),
    "calendar_provider": "LocalCalendarProvider",
    "instrument_provider": "LocalInstrumentProvider",
    "feature_provider": "LocalFeatureProvider",
    "expression_provider": "LocalExpressionProvider",
    "dataset_provider": "LocalDatasetProvider",
    "dataset_cache_dir": DATA_ROOT / "qlib_cache",
}

# Data source settings
AKSHARE_MAX_RETRIES = 3
AKSHARE_RETRY_DELAY = 2  # seconds
AKSHARE_REQUEST_DELAY = 0.1  # seconds between requests
BAOSTOCK_LOGIN_MAX_RETRIES = 2

# Trading calendar
TRADING_HOURS = {
    "morning_start": "09:30",
    "morning_end": "11:30",
    "afternoon_start": "13:00",
    "afternoon_end": "15:00",
}

# Supported minute frequencies
MINUTE_FREQS = ["1min", "5min", "15min", "30min", "60min"]

# Data retention policy
MINUTE_DATA_RETENTION_DAYS = 90  # Keep 90 days of minute data
DAILY_DATA_RETENTION_DAYS = 3650  # Keep 10 years of daily data


@dataclass
class StockUniverse:
    """股票池配置"""

    # A 股主要板块
    MAIN_BOARDS = ["sh", "sz"]  # 上交所、深交所
    EXCLUDED_PREFIXES = ["ST", "*ST", "BJ"]  # 排除 ST 和北交所
    EXCLUDED_CODES: list[str] = field(default_factory=list)

    # 指数代码
    MAJOR_INDICES = {
        "000001.SH": "上证指数",
        "399001.SZ": "深证成指",
        "399006.SZ": "创业板指",
        "000300.SH": "沪深300",
        "000905.SH": "中证500",
        "000852.SH": "中证1000",
    }


@dataclass
class DownloadConfig:
    """下载配置"""

    start_date: date = date(2015, 1, 1)
    end_date: date = date.today()
    parallel_workers: int = 4
    batch_size: int = 50
    max_retries: int = 3
    retry_delay: float = 2.0
    request_delay: float = 0.1


@dataclass
class QualityConfig:
    """数据质量配置"""

    # 缺失值检测
    max_missing_pct: float = 5.0  # 最多允许 5% 缺失
    # 异常值检测
    price_change_threshold: float = 20.0  # 单日涨跌幅超过 20% 告警
    volume_spike_threshold: float = 50.0  # 成交量突增 50 倍告警
    zero_volume_days_threshold: int = 10  # 连续零成交量天数告警
    # 时间连续性
    max_consecutive_missing_days: int = 10  # 最大连续缺失交易日


# Global instances
stock_universe = StockUniverse()
quality_config = QualityConfig()

# Trading terminal connection (used by strategy deploy API)
QMT_TERMINAL_URL = os.environ.get("QMT_TERMINAL_URL") or os.environ.get("QMT_URL", "http://localhost:9000")

# Trading terminal API token — legacy static token, kept for backward compatibility.
# New deployments should use JWT via TRADING_SECRET.
# Read order: env var > PostgreSQL metadata table.
def _get_trading_token() -> str:
    env_token = os.environ.get("TRADING_API_TOKEN", "")
    if env_token:
        return env_token
    try:
        from backend.core.db import query
        rows = query("SELECT value FROM metadata WHERE key = 'trading_api_token'")
        if rows:
            return rows[0]["value"]
    except Exception:
        pass
    return ""


def _get_backend_to_qmt_token() -> str:
    """Generate a JWT token for backend→QMT requests.

    The backend acts as a 'trading client' — generates its own JWT using
    the same signing secret as the auth module. QMT validates it.

    Token is cached in metadata table for reuse across restarts.
    """
    import time
    try:
        from backend.core.db import execute, query
        # Check for existing valid token
        rows = query("SELECT value FROM metadata WHERE key = 'backend_to_qmt_token'")
        if rows:
            token = rows[0]["value"]
            # Quick check: if it's a JWT, verify expiry
            if "." in token:
                parts = token.split(".")
                if len(parts) == 3:
                    import base64, json
                    try:
                        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=="))
                        if payload.get("exp", 0) > time.time() + 3600:  # Still valid for 1+ hour
                            return token
                    except Exception:
                        pass

        # Generate new token
        auth_secret = os.environ.get("ALPHAFORGE_AUTH_SECRET")
        if not auth_secret:
            # Fallback to legacy static token
            return _get_trading_token()

        from itsdangerous import URLSafeTimedSerializer
        s = URLSafeTimedSerializer(auth_secret, salt="alphaforge-auth-token")
        max_age = 24 * 3600  # 24 hours
        payload = {
            "u": "backend:server",
            "r": "backend",
            "n": "backend",
            "exp": int(time.time()) + max_age,
        }
        token = s.dumps(payload)
        # Store for reuse
        execute(
            "INSERT INTO metadata (key, value) VALUES ('backend_to_qmt_token', %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            (token,),
        )
        return token
    except Exception:
        return _get_trading_token()


def get_qmt_headers() -> dict:
    """Get headers for HTTP requests to QMT terminal.

    Prefers legacy X-Api-Token for compatibility with QMT server.
    JWT is not used because QMT server may not have the same auth secret configured.
    """
    # Use legacy X-Api-Token (most compatible)
    token = _get_trading_token()
    if token:
        return {"X-Api-Token": token}
    # Fallback to JWT if no legacy token
    jwt_token = _get_backend_to_qmt_token()
    if jwt_token and "." in jwt_token:  # Looks like a JWT
        return {"Authorization": f"Bearer {jwt_token}"}
    return {}


def ensure_dirs():
    """确保所有数据目录存在"""
    for d in [DAILY_DATA_DIR, MINUTE_DATA_DIR, METADATA_DIR, LOG_DIR, QLIB_DATA_DIR]:
        d.mkdir(parents=True, exist_ok=True)
