"""Dataset catalog — the TuShare mirror, described as data.

Every dataset maps onto a TuShare interface with the same field names, so the
moment the account can pull from TuShare the tables stay identical and only the
provider changes. BaoStock serves the bars today; TuShare serves everything
else once the token allows it.

``tushare_points`` is the points tier the dataset is designed for. The user
account targets the 2000-point tier; the values below are the 2000-tier
estimate and must be confirmed against the account before a source switch.

Statuses:
- ``ready``    — a provider on this machine can fill it today
- ``pending``  — schema known, waiting for a provider with access
- ``blocked``  — no PIT-equivalent source exists yet (never faked)
"""

from __future__ import annotations

from dataclasses import dataclass, field

READY = "ready"
PENDING = "pending"
BLOCKED = "blocked"


@dataclass(frozen=True)
class Dataset:
    name: str
    tushare_api: str | None
    table: str
    fields: tuple[str, ...]
    primary_key: tuple[str, ...]
    cursor: str
    providers: tuple[str, ...]
    status: str
    tushare_points: int = 2000
    description: str = ""
    note: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_daily(self) -> bool:
        return self.cursor == "trade_date"

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "tushare_api": self.tushare_api,
            "table": self.table,
            "fields": list(self.fields),
            "primary_key": list(self.primary_key),
            "cursor": self.cursor,
            "providers": list(self.providers),
            "status": self.status,
            "tushare_points": self.tushare_points,
            "description": self.description,
            "note": self.note,
            "tags": list(self.tags),
        }


DAILY_FIELDS = (
    "ts_code",
    "trade_date",
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "change",
    "pct_chg",
    "vol",
    "amount",
)

DAILY_BASIC_FIELDS = (
    "ts_code",
    "trade_date",
    "close",
    "turnover_rate",
    "turnover_rate_f",
    "volume_ratio",
    "pe",
    "pe_ttm",
    "pb",
    "ps",
    "ps_ttm",
    "dv_ratio",
    "dv_ttm",
    "total_share",
    "float_share",
    "free_share",
    "total_mv",
    "circ_mv",
)

STOCK_BASIC_FIELDS = (
    "ts_code",
    "symbol",
    "name",
    "area",
    "industry",
    "market",
    "exchange",
    "curr_type",
    "list_status",
    "list_date",
    "delist_date",
    "is_hs",
)

NAME_CHANGE_FIELDS = ("ts_code", "name", "start_date", "end_date", "ann_date", "change_reason")

TRADE_CAL_FIELDS = ("exchange", "cal_date", "pretrade_date", "is_open")

INDEX_DAILY_FIELDS = (
    "ts_code",
    "trade_date",
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "change",
    "pct_chg",
    "vol",
    "amount",
)

QUARTERLY_FINANCIAL_FIELDS = (
    "ts_code",
    "stat_date",
    "pub_date",
    "roa",
    "roe_avg",
    "np_margin",
    "gp_margin",
    "net_profit",
    "eps_ttm",
    "total_revenue",
    "yoy_equity",
    "yoy_asset",
    "yoy_ni",
    "nr_turn_ratio",
    "nr_turn_days",
    "inv_turn_ratio",
    "inv_turn_days",
    "ca_turn_ratio",
    "asset_turn_ratio",
    "current_ratio",
    "quick_ratio",
    "cash_ratio",
    "yoy_liability",
    "liability_to_asset",
    "asset_to_equity",
    "ca_to_asset",
    "ncat_to_asset",
    "tangible_asset_to_asset",
    "ebit_to_interest",
    "cfo_to_or",
    "cfo_to_np",
    "cfo_to_gr",
)

CATALOG: tuple[Dataset, ...] = (
    Dataset(
        name="daily",
        tushare_api="daily",
        table="daily",
        fields=DAILY_FIELDS,
        primary_key=("ts_code", "trade_date"),
        cursor="trade_date",
        providers=("baostock", "tushare"),
        status=READY,
        description="Unadjusted daily bars — the base of every adjusted series",
        tags=("bars", "core"),
    ),
    Dataset(
        name="adj_factor",
        tushare_api="adj_factor",
        table="adj_factor",
        fields=("ts_code", "trade_date", "adj_factor"),
        primary_key=("ts_code", "trade_date"),
        cursor="trade_date",
        providers=("derived",),
        status=READY,
        description="Back-adjustment factors derived by the factor chain",
        note="Derived from daily + reference tables; not fetched from an interface",
        tags=("bars", "core"),
    ),
    Dataset(
        name="daily_basic",
        tushare_api="daily_basic",
        table="daily_basic",
        fields=DAILY_BASIC_FIELDS,
        primary_key=("ts_code", "trade_date"),
        cursor="trade_date",
        providers=("baostock",),
        status=READY,
        description="Daily valuation/turnover snapshot",
        note="BaoStock only supplies turnover_rate; the rest stays null until TuShare access",
        tags=("bars", "core"),
    ),
    Dataset(
        name="trade_cal",
        tushare_api="trade_cal",
        table="trade_cal",
        fields=TRADE_CAL_FIELDS,
        primary_key=("exchange", "cal_date"),
        cursor="cal_date",
        providers=("baostock", "tushare"),
        status=READY,
        description="Trading calendar",
        tags=("reference", "core"),
    ),
    Dataset(
        name="stock_basic",
        tushare_api="stock_basic",
        table="stock_basic",
        fields=STOCK_BASIC_FIELDS,
        primary_key=("ts_code",),
        cursor="list_date",
        providers=("baostock", "tushare"),
        status=READY,
        description="Listing reference: listing/delisting dates, share counts",
        tags=("reference", "core"),
    ),
    Dataset(
        name="namechange",
        tushare_api="namechange",
        table="namechange",
        fields=NAME_CHANGE_FIELDS,
        primary_key=("ts_code", "name", "start_date"),
        cursor="start_date",
        providers=("tushare",),
        status=READY,
        description="Name changes — the source of ST intervals",
        tags=("reference", "core"),
    ),
    Dataset(
        name="index_daily",
        tushare_api="index_daily",
        table="index_daily",
        fields=INDEX_DAILY_FIELDS,
        primary_key=("ts_code", "trade_date"),
        cursor="trade_date",
        providers=("baostock", "tushare"),
        status=READY,
        description="Index daily bars (CSI300 is the research benchmark)",
        tags=("bars", "core"),
    ),
    Dataset(
        name="quarterly_financial",
        tushare_api=None,
        table="quarterly_financial",
        fields=QUARTERLY_FINANCIAL_FIELDS,
        primary_key=("ts_code", "stat_date"),
        cursor="stat_date",
        providers=("baostock",),
        status=READY,
        description="Quarterly fundamentals, point-in-time by pub_date",
        note=(
            "BaoStock's five quarterly interfaces merged into one row; replaced by "
            "income/balancesheet/cashflow/fina_indicator when TuShare access lands"
        ),
        tags=("financials", "core"),
    ),
    Dataset(
        name="index_weight",
        tushare_api="index_weight",
        table="index_weight",
        fields=("index_code", "con_code", "trade_date", "weight"),
        primary_key=("index_code", "con_code", "trade_date"),
        cursor="trade_date",
        providers=("tushare",),
        status=BLOCKED,
        description="Point-in-time index membership",
        note="No PIT source on this machine; the static csi300 basket is not used as a substitute",
        tags=("reference",),
    ),
    Dataset(
        name="index_member",
        tushare_api="index_member",
        table="index_member",
        fields=("index_code", "con_code", "in_date", "out_date"),
        primary_key=("index_code", "con_code", "in_date"),
        cursor="in_date",
        providers=("tushare",),
        status=PENDING,
        description="Index membership history",
        tags=("reference",),
    ),
    Dataset(
        name="stk_limit",
        tushare_api="stk_limit",
        table="stk_limit",
        fields=("ts_code", "trade_date", "up_limit", "down_limit"),
        primary_key=("ts_code", "trade_date"),
        cursor="trade_date",
        providers=("tushare",),
        status=PENDING,
        description="Daily limit prices",
        tags=("reference",),
    ),
    Dataset(
        name="suspend_d",
        tushare_api="suspend_d",
        table="suspend_d",
        fields=("ts_code", "trade_date", "suspend_timing", "suspend_type"),
        primary_key=("ts_code", "trade_date"),
        cursor="trade_date",
        providers=("tushare",),
        status=PENDING,
        description="Suspension records",
        tags=("reference",),
    ),
    Dataset(
        name="hs_const",
        tushare_api="hs_const",
        table="hs_const",
        fields=("ts_code", "hs_code", "name", "exchange", "list_date", "list_status"),
        primary_key=("ts_code", "hs_code"),
        cursor="list_date",
        providers=("tushare",),
        status=PENDING,
        description="Stock-HK connectivity list",
        tags=("reference",),
    ),
    Dataset(
        name="stock_company",
        tushare_api="stock_company",
        table="stock_company",
        fields=("ts_code", "exchange", "chairman", "manager", "secretary", "reg_capital",
                "setup_date", "province", "city", "website", "email", "employees",
                "introduction", "main_business", "business_scope"),
        primary_key=("ts_code",),
        cursor="setup_date",
        providers=("tushare",),
        status=PENDING,
        description="Company profile",
        tags=("reference",),
    ),
    Dataset(
        name="share_float",
        tushare_api="share_float",
        table="share_float",
        fields=("ts_code", "ann_date", "float_date", "float_share", "float_ratio"),
        primary_key=("ts_code", "float_date"),
        cursor="float_date",
        providers=("tushare",),
        status=PENDING,
        description="Unlocking events (free float shares)",
        tags=("reference",),
    ),
    Dataset(
        name="dividend",
        tushare_api="dividend",
        table="dividend",
        fields=("ts_code", "ann_date", "div_proc", "stk_div", "cash_div_tax", "ex_date",
                "pay_date", "div_listdate", "imp_ann_date", "base_date"),
        primary_key=("ts_code", "ann_date", "div_proc"),
        cursor="ann_date",
        providers=("tushare",),
        status=PENDING,
        description="Dividends and bonus issues",
        tags=("corporate-actions",),
    ),
    Dataset(
        name="forecast",
        tushare_api="forecast",
        table="forecast",
        fields=("ts_code", "ann_date", "end_date", "type", "p_change", "net_profit",
                "last_parent_net", "first_ann_date", "summary", "change_reason"),
        primary_key=("ts_code", "ann_date", "end_date", "type"),
        cursor="ann_date",
        providers=("tushare",),
        status=PENDING,
        description="Earnings forecasts",
        tags=("financials",),
    ),
    Dataset(
        name="express",
        tushare_api="express",
        table="express",
        fields=("ts_code", "ann_date", "end_date", "revenue", "operate_profit", "total_profit",
                "n_income", "total_operate_income", "bps", "diluted_eps", "diluted_roe",
                "yoy_net_profit", "qoq_net_profit"),
        primary_key=("ts_code", "ann_date", "end_date"),
        cursor="ann_date",
        providers=("tushare",),
        status=PENDING,
        description="Earnings express reports",
        tags=("financials",),
    ),
    Dataset(
        name="fina_audit",
        tushare_api="fina_audit",
        table="fina_audit",
        fields=("ts_code", "ann_date", "end_date", "audit_result", "audit_fees",
                "audit_agency", "audit_sign"),
        primary_key=("ts_code", "ann_date", "end_date"),
        cursor="ann_date",
        providers=("tushare",),
        status=PENDING,
        description="Audit opinions",
        tags=("financials",),
    ),
    Dataset(
        name="income",
        tushare_api="income",
        table="income",
        fields=("ts_code", "ann_date", "f_ann_date", "end_date", "report_type", "comp_type",
                "total_revenue", "revenue", "operate_profit", "total_profit", "n_income",
                "n_income_attr_p", "basic_eps", "diluted_eps"),
        primary_key=("ts_code", "ann_date", "end_date", "report_type", "comp_type"),
        cursor="ann_date",
        providers=("tushare",),
        status=PENDING,
        description="Income statement",
        tags=("financials",),
    ),
    Dataset(
        name="balancesheet",
        tushare_api="balancesheet",
        table="balancesheet",
        fields=("ts_code", "ann_date", "f_ann_date", "end_date", "report_type", "comp_type",
                "total_assets", "total_liab", "total_hldr_eqy_exc_min_int",
                "total_hldr_eqy_inc_min_int", "money_cap", "accounts_receiv",
                "inventories", "fixed_assets"),
        primary_key=("ts_code", "ann_date", "end_date", "report_type", "comp_type"),
        cursor="ann_date",
        providers=("tushare",),
        status=PENDING,
        description="Balance sheet",
        tags=("financials",),
    ),
    Dataset(
        name="cashflow",
        tushare_api="cashflow",
        table="cashflow",
        fields=("ts_code", "ann_date", "f_ann_date", "end_date", "report_type", "comp_type",
                "n_cashflow_act", "n_cashflow_inv_act", "n_cash_flows_fnc_act",
                "c_fr_sale_sg", "c_paid_goods_s", "n_incr_cash_cash_equ"),
        primary_key=("ts_code", "ann_date", "end_date", "report_type", "comp_type"),
        cursor="ann_date",
        providers=("tushare",),
        status=PENDING,
        description="Cash flow statement",
        tags=("financials",),
    ),
    Dataset(
        name="fina_indicator",
        tushare_api="fina_indicator",
        table="fina_indicator",
        fields=("ts_code", "ann_date", "end_date", "eps", "dt_eps", "roe", "roe_dt", "roa",
                "roa_dt", "grossprofit_margin", "netprofit_margin", "debt_to_assets",
                "current_ratio", "quick_ratio", "inventory_turnover", "total_share",
                "float_share"),
        primary_key=("ts_code", "ann_date", "end_date"),
        cursor="ann_date",
        providers=("tushare",),
        status=PENDING,
        description="Financial indicators",
        tags=("financials",),
    ),
    Dataset(
        name="weekly",
        tushare_api="weekly",
        table="weekly",
        fields=("ts_code", "trade_date", "open", "high", "low", "close", "vol", "amount"),
        primary_key=("ts_code", "trade_date"),
        cursor="trade_date",
        providers=("tushare",),
        status=PENDING,
        description="Weekly bars",
        tags=("bars",),
    ),
    Dataset(
        name="monthly",
        tushare_api="monthly",
        table="monthly",
        fields=("ts_code", "trade_date", "open", "high", "low", "close", "vol", "amount"),
        primary_key=("ts_code", "trade_date"),
        cursor="trade_date",
        providers=("tushare",),
        status=PENDING,
        description="Monthly bars",
        tags=("bars",),
    ),
)

BY_NAME = {d.name: d for d in CATALOG}


def get(name: str) -> Dataset | None:
    return BY_NAME.get(name)


def names() -> list[str]:
    return [d.name for d in CATALOG]


def as_dicts() -> list[dict]:
    return [d.as_dict() for d in CATALOG]


__all__ = ["BLOCKED", "BY_NAME", "CATALOG", "Dataset", "PENDING", "READY", "as_dicts", "get", "names"]
