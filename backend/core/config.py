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

# Data source settings
AKSHARE_MAX_RETRIES = 3
AKSHARE_RETRY_DELAY = 2  # seconds
AKSHARE_REQUEST_DELAY = 0.1  # seconds between requests
BAOSTOCK_LOGIN_MAX_RETRIES = 2

# TuShare requires an account token; without it validation degrades to skipped.
TUSHARE_TOKEN_ENV = "TUSHARE_TOKEN"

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

def ensure_dirs():
    """确保所有数据目录存在"""
    for d in [DAILY_DATA_DIR, MINUTE_DATA_DIR, METADATA_DIR, LOG_DIR]:
        d.mkdir(parents=True, exist_ok=True)
