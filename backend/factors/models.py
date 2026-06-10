"""Shared Pydantic models for factor module routes.

Extracted from duplicate definitions in:
- routes_mining.py
- routes_portfolio.py
- routes_risk.py
- routes_custom.py
"""

from pydantic import BaseModel, Field


# ── Mining & Testing ────────────────────────────────────────────────────

class MiningJobCreate(BaseModel):
    """Start a factor mining job."""
    name: str
    stock_pool: str = ""
    min_abs_ic: float = 0.015
    min_ir: float = 0.1
    min_symbols: int = 50
    train_ratio: float = 0.6


class TestJobCreate(BaseModel):
    """Run factor testing on existing factors."""
    factors: list[str]
    stock_pool: str = ""
    start_date: str = ""
    end_date: str = ""
    benchmark: str = "000300"


# ── Portfolio ────────────────────────────────────────────────────────────

class PortfolioRequest(BaseModel):
    """Build a factor portfolio strategy."""
    factors: list[str] = Field(min_length=1, description="Factor names to combine")
    stock_pool: str = Field(default="", description="Stock pool ID or name (required)")
    method: str = Field(default="equal_weight", description="equal_weight, ic_weight, ir_weight")
    top_n: int = Field(default=30, ge=1, le=200, description="Number of stocks to hold")
    initial_capital: float = Field(default=1_000_000.0)
    start_date: str = Field(default="")
    end_date: str = Field(default="")
    orthogonalize: bool = Field(default=False, description="Apply Gram-Schmidt orthogonalization")
    industry_neutral: bool = Field(default=False, description="Industry-neutralize factor values")
    winsorize: bool = Field(default=False, description="Winsorize extreme values")
    winsorize_pct: int = Field(default=5, description="Winsorize percentile (1-10)")
    rebalance_freq: str = Field(default="daily", description="Rebalance frequency: daily, weekly, monthly")


# ── Correlation ──────────────────────────────────────────────────────────

class CorrelationRequest(BaseModel):
    """Compute pairwise factor correlation matrix."""
    factors: list[str]
    stock_pool: str = ""
    start_date: str = ""
    end_date: str = ""


# ── Analysis Jobs ────────────────────────────────────────────────────────

class AnalysisJobCreate(BaseModel):
    """Create or save an analysis job result."""
    type: str
    name: str = ""
    params: dict = {}
    result: dict = {}
    duration_seconds: float = 0
    error: str = ""


# ── Strategy Backtest ────────────────────────────────────────────────────

class StrategyBacktestRequest(BaseModel):
    """Run a full strategy backtest with cost modeling."""
    factors: list[str] = Field(min_length=1)
    stock_pool: str = ""
    method: str = "equal_weight"
    top_n: int = 30
    initial_capital: float = 1_000_000.0
    start_date: str = ""
    end_date: str = ""
    rebalance_freq: str = "monthly"
    commission_rate: float = 0.0003
    stamp_duty_rate: float = 0.0005
    slippage_bps: float = 3.0


# ── Portfolio Walk-Forward ───────────────────────────────────────────────

class PortfolioWalkForwardRequest(BaseModel):
    """Walk-forward validation for a factor portfolio."""
    factors: list[str] = Field(min_length=1)
    stock_pool: str = ""
    method: str = "equal_weight"
    top_n: int = 30
    scheme: str = "expanding"
    train_months: int = 12
    test_months: int = 3
    embargo_days: int = 5
    start_date: str = ""
    end_date: str = ""


# ── Batch Walk-Forward ───────────────────────────────────────────────────

class BatchWalkForwardRequest(BaseModel):
    """Batch walk-forward for multiple factors."""
    factors: list[str] = Field(min_length=1, max_length=100)
    stock_pool: str = ""
    scheme: str = "expanding"
    train_months: int = 12
    test_months: int = 3
    embargo_days: int = 5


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


# ── Batch Analysis ───────────────────────────────────────────────────────

class BatchAnalysisRequest(BaseModel):
    """Batch pre-compute analysis for multiple factors."""
    factors: list[str] = Field(min_length=1, max_length=100)
    stock_pool: str = Field(default="")
