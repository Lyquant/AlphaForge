"""Pydantic models for live trading data (extends shared types)."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class LivePosition(BaseModel):
    """Position snapshot from QMT."""
    symbol: str
    volume: int
    available_volume: int = 0
    cost_price: float
    current_price: float
    market_value: float
    pnl: float = 0.0
    pnl_ratio: float = 0.0
    account_type: str = "live"
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat())


class LiveOrder(BaseModel):
    """Order record from QMT."""
    order_id: str
    symbol: str
    direction: str
    price_type: str
    order_price: float
    volume: int
    traded_volume: int = 0
    traded_price: Optional[float] = None
    status: str
    account_type: str = "live"
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat())


class LiveAccount(BaseModel):
    """Account snapshot from QMT."""
    account_type: str
    total_assets: float
    cash: float
    market_value: float
    today_pnl: float = 0.0
    total_pnl: float = 0.0
    total_pnl_ratio: float = 0.0
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat())


class PnLSnapshot(BaseModel):
    """P&L time-series data point."""
    account_type: str
    timestamp: str
    total_assets: float
    daily_pnl: float
    daily_pnl_ratio: float
    cash: float
    market_value: float
