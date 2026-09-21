"""Shared Pydantic models for factor module routes."""

from pydantic import BaseModel, Field


# ── Analysis Jobs ────────────────────────────────────────────────────────

class AnalysisJobCreate(BaseModel):
    """Create or save an analysis job result."""
    type: str
    name: str = ""
    params: dict = {}
    result: dict = {}
    duration_seconds: float = 0
    error: str = ""


# ── Portfolio Risk ───────────────────────────────────────────────────────

class PortfolioRiskRequest(BaseModel):
    """Analyze risk for a portfolio value curve."""
    portfolio_value: list[dict] = Field(description="List of {date, value}")
    commission_rate: float = 0.0003
    stamp_duty_rate: float = 0.0005
    slippage_bps: float = 3.0
    market_impact_coeff: float = 0.1
    max_drawdown_pct: float = 0.15
    max_single_weight: float = 0.10
    var_confidence: float = 0.95
