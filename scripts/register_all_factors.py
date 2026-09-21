"""Register ALL factors (Alpha101 + technical + fundamental + price_volume) via HTTP API.

Works with the new SQLite-based server. Idempotent — skips already-registered factors.

Usage:
    cd /Users/lx/dev/AlphaForge
    python3 scripts/register_all_factors.py --server http://162.14.115.79:8201
"""

import argparse
import http.client
import json
import sys
import time
from urllib.parse import quote, urlparse


def get_server_info(server_url: str) -> dict:
    """Check server health."""
    url = f"{server_url}/health"
    parsed = urlparse(url)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=10)
    try:
        conn.request("GET", parsed.path)
        resp = conn.getresponse()
        body = json.loads(resp.read().decode())
        return {"ok": resp.status == 200, "data": body}
    except Exception as e:
        return {"ok": False, "error": str(e)}
    finally:
        conn.close()


def list_factors(server_url: str) -> set:
    """List existing factor names."""
    url = f"{server_url}/api/factor/"
    parsed = urlparse(url)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=10)
    try:
        conn.request("GET", parsed.path)
        resp = conn.getresponse()
        if resp.status != 200:
            return set()
        body = json.loads(resp.read().decode())
        return {f["factor"] for f in body.get("factors", [])}
    except Exception:
        return set()
    finally:
        conn.close()


def register_factor(server_url: str, name: str, category: str, description: str = "") -> bool:
    """Register a single factor via API."""
    encoded_name = quote(name, safe="")
    encoded_cat = quote(category, safe="")
    encoded_desc = quote(description, safe="")
    path = f"/api/factor/?factor_name={encoded_name}&category={encoded_cat}&description={encoded_desc}&source=script"
    parsed = urlparse(server_url)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=10)
    try:
        conn.request("POST", path)
        resp = conn.getresponse()
        resp.read()
        return resp.status in (200, 201)
    except Exception:
        return False
    finally:
        conn.close()


# ── Factor Definitions ──────────────────────────────────────────────────

def alpha101_factors():
    """Alpha101: WorldQuant 101 Formulaic Alphas (Kakushadze 2016)."""
    return [(f"alpha_{i:03d}", "alpha101", f"WorldQuant Alpha#{i} factor (Kakushadze 2016)") for i in range(1, 102)]


def technical_factors():
    """Technical indicators: MA, MACD, RSI, BB, KDJ."""
    return [
        # Moving Averages
        ("ma_5_ratio", "technical", "Price / MA5 ratio"),
        ("ma_10_ratio", "technical", "Price / MA10 ratio"),
        ("ma_20_ratio", "technical", "Price / MA20 ratio"),
        ("ma_30_ratio", "technical", "Price / MA30 ratio"),
        ("ma_60_ratio", "technical", "Price / MA60 ratio"),
        ("ma_slope_5", "technical", "MA5 slope (momentum of trend)"),
        ("ma_slope_20", "technical", "MA20 slope"),
        ("ma_bullish", "technical", "Price above MA20 (bullish signal)"),
        ("ma_bearish", "technical", "Price below MA20 (bearish signal)"),
        # MACD
        ("macd_dif", "technical", "MACD DIF line (fast - slow EMA)"),
        ("macd_dea", "technical", "MACD DEA line (signal line)"),
        ("macd_hist", "technical", "MACD histogram (DIF - DEA)"),
        ("macd_cross", "technical", "MACD golden/death cross signal"),
        # RSI
        ("rsi_6", "technical", "RSI 6-day"),
        ("rsi_12", "technical", "RSI 12-day"),
        ("rsi_24", "technical", "RSI 24-day"),
        # Bollinger Bands
        ("bb_pct_b", "technical", "Bollinger Band %B indicator"),
        ("bb_width", "technical", "Bollinger Band width (volatility)"),
        ("bb_squeeze", "technical", "BB squeeze signal (low volatility)"),
        # KDJ
        ("kdj_k", "technical", "KDJ K line"),
        ("kdj_d", "technical", "KDJ D line"),
        ("kdj_j", "technical", "KDJ J line (K*3 - D*2)"),
    ]


def fundamental_factors():
    """Fundamental factors: valuation, size, quality, growth, leverage."""
    return [
        # Valuation
        ("pe_ratio", "fundamental", "Price-to-Earnings ratio"),
        ("pb_ratio", "fundamental", "Price-to-Book ratio"),
        ("ps_ratio", "fundamental", "Price-to-Sales ratio"),
        ("dividend_yield", "fundamental", "Dividend yield"),
        ("inverse_pe", "fundamental", "1 / PE (earnings yield)"),
        # Size
        ("market_cap", "fundamental", "Total market capitalization"),
        ("ln_market_cap", "fundamental", "Log of market cap"),
        ("market_cap_rank", "fundamental", "Market cap rank (cross-sectional)"),
        # Quality
        ("roe", "fundamental", "Return on Equity"),
        ("roa", "fundamental", "Return on Assets"),
        ("gross_margin", "fundamental", "Gross profit margin"),
        ("net_margin", "fundamental", "Net profit margin"),
        ("asset_turnover", "fundamental", "Asset turnover ratio"),
        # Growth
        ("revenue_growth", "fundamental", "Revenue growth rate YoY"),
        ("net_profit_growth", "fundamental", "Net profit growth rate YoY"),
        ("roe_change", "fundamental", "ROE change (quarter over quarter)"),
        # Leverage
        ("debt_to_asset", "fundamental", "Debt-to-asset ratio"),
        ("current_ratio", "fundamental", "Current ratio (liquidity)"),
        ("quick_ratio", "fundamental", "Quick ratio (acid test)"),
    ]


def price_volume_factors():
    """Price-volume factors: momentum, reversal, volatility, turnover, volume-price."""
    return [
        # Momentum
        ("roc_5", "price_volume", "Rate of change 5-day"),
        ("roc_10", "price_volume", "Rate of change 10-day"),
        ("roc_20", "price_volume", "Rate of change 20-day"),
        ("roc_30", "price_volume", "Rate of change 30-day"),
        ("roc_60", "price_volume", "Rate of change 60-day"),
        # Reversal
        ("reversal_5", "price_volume", "5-day reversal (mean reversion)"),
        ("upper_shadow", "price_volume", "Upper shadow ratio"),
        ("lower_shadow", "price_volume", "Lower shadow ratio"),
        # Volatility
        ("volatility_5", "price_volume", "5-day return volatility"),
        ("volatility_10", "price_volume", "10-day return volatility"),
        ("volatility_20", "price_volume", "20-day return volatility"),
        ("volatility_60", "price_volume", "60-day return volatility"),
        ("atr_5", "price_volume", "Average True Range 5-day"),
        ("atr_10", "price_volume", "Average True Range 10-day"),
        ("atr_20", "price_volume", "Average True Range 20-day"),
        # Turnover / Volume
        ("vol_ma_ratio_5", "price_volume", "Volume / MA(volume, 5)"),
        ("vol_ma_ratio_10", "price_volume", "Volume / MA(volume, 10)"),
        ("vol_ma_ratio_20", "price_volume", "Volume / MA(volume, 20)"),
        ("vol_trend_20", "price_volume", "Volume trend over 20 days"),
        ("avg_price_ratio", "price_volume", "Close / average price (20d)"),
        # Volume-Price correlation
        ("vol_ret_corr_10", "price_volume", "Volume-return correlation 10d"),
        ("vol_ret_corr_20", "price_volume", "Volume-return correlation 20d"),
        ("vol_ret_corr_60", "price_volume", "Volume-return correlation 60d"),
        ("obv_slope_20", "price_volume", "OBV slope over 20 days"),
        ("vwap_deviation", "price_volume", "Close deviation from VWAP"),
    ]


def all_factors():
    """All factors combined."""
    return alpha101_factors() + technical_factors() + fundamental_factors() + price_volume_factors()


# ── Main ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Register all factors via HTTP API")
    parser.add_argument("--server", default="http://162.14.115.79:8201", help="Server URL")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be registered")
    args = parser.parse_args()

    server = args.server.rstrip("/")

    print("=" * 60)
    print("Factor Registration — All Factors")
    print("=" * 60)

    # Check server
    print(f"\nChecking server: {server}")
    health = get_server_info(server)
    if not health["ok"]:
        print(f"  ✗ Server unreachable: {health.get('error', 'unknown')}")
        sys.exit(1)
    print(f"  ✓ Server OK")
    if "checks" in health.get("data", {}):
        xt = health["data"]["checks"].get("xt_data", {})
        print(f"  ✓ xt_data: {'connected' if xt.get('connected') else 'disconnected'} ({xt.get('stocks', 0)} stocks)")

    # Get existing factors
    print("\nScanning existing factors...")
    existing = list_factors(server)
    print(f"  Found {len(existing)} existing factors")

    # Prepare factor list
    factors = all_factors()
    print(f"\nTotal factors to register: {len(factors)}")
    print(f"  Alpha101:        {len(alpha101_factors())}")
    print(f"  Technical:       {len(technical_factors())}")
    print(f"  Fundamental:     {len(fundamental_factors())}")
    print(f"  Price-Volume:    {len(price_volume_factors())}")

    to_register = [(n, c, d) for n, c, d in factors if n not in existing]
    print(f"\nTo register: {len(to_register)}")
    print(f"Already exist: {len(factors) - len(to_register)}")

    if args.dry_run:
        print("\n-- Dry Run --")
        for name, cat, desc in to_register:
            print(f"  {name:20s}  {cat:15s}  {desc}")
        return

    # Register
    if not to_register:
        print("\nAll factors already registered. Nothing to do.")
        return

    print(f"\nRegistering {len(to_register)} factors...")
    success = 0
    failed = 0
    for name, cat, desc in to_register:
        ok = register_factor(server, name, cat, desc)
        if ok:
            success += 1
            if success % 20 == 0:
                print(f"  ... {success}/{len(to_register)} registered")
        else:
            failed += 1
            print(f"  ✗ Failed: {name}")
        time.sleep(0.05)  # rate limit

    print(f"\n{'=' * 60}")
    print(f"  Registered: {success}")
    print(f"  Failed:     {failed}")
    print(f"{'=' * 60}")

    # Verify
    print("\nVerifying...")
    final = list_factors(server)
    total_registered = len(final.intersection({n for n, _, _ in factors}))
    print(f"  Total factors in DB: {len(final)}")
    print(f"  Our factors present: {total_registered}/{len(factors)}")


if __name__ == "__main__":
    main()
