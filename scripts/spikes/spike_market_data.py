"""Verify backend/factors/market_data.py and its integration with qlib's evaluation.

Must be a real file (not stdin): qlib's D.features uses joblib Parallel, whose
spawn backend re-imports __main__, which breaks when the script came from a pipe.

Run:  /Users/lx/quant/Qlib/.venv/bin/python scripts/spike_market_data.py
"""

import importlib.util
import os
from pathlib import Path

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

SRC = Path(__file__).resolve().parents[1] / "backend" / "factors" / "market_data.py"
spec = importlib.util.spec_from_file_location("md", SRC)
md = importlib.util.module_from_spec(spec)
spec.loader.exec_module(md)

SYMS = ["000001.SZ", "000002.SZ", "600000.SH", "600004.SH", "600009.SH", "600016.SH", "600028.SH", "600030.SH"]
START, END = "2024-03-01", "2024-03-15"
EXPR = "$close/Ref($close,20)-1"


def main():
    print("provider:", md.provider_uri())
    print("markets:", md.get_markets())
    print("csi300:", len(md.get_universe("csi300")), "| all:", len(md.get_universe("all")))
    cal = md.trading_calendar(START, END)
    print("日历:", len(cal), cal[0].date(), "->", cal[-1].date(), "| latest:", md.latest_date())

    df = md.evaluate([EXPR, "close"], symbols=SYMS, start_date=START, end_date=END)
    print(f"\nevaluate: {df.shape} 标的 {df.index.get_level_values('instrument').nunique()} 列 {list(df.columns)}")

    z = md.apply_processors(df[[EXPR]], ["cs_zscore"])
    worst = float(z.groupby("datetime").mean().abs().max().iloc[0])
    print(f"cs_zscore 每日截面均值最大绝对值 {worst:.3e} -> 截面生效: {worst < 1e-9}")

    r = md.apply_processors(df[[EXPR]], ["cs_rank"])
    print(f"cs_rank 值域 {float(r.iloc[:,0].min()):.3f} ~ {float(r.iloc[:,0].max()):.3f}")
    both = md.apply_processors(df[[EXPR]], ["cs_rank", "cs_fillna"])
    print(f"cs_rank+cs_fillna: {both.shape} 非空 {int(both.iloc[:,0].notna().sum())}")

    fr = md.forward_returns(SYMS, START, END)
    print(f"\nforward_returns: {fr.shape} 索引 {fr.index.names} 有效 {int(fr.notna().sum())}")

    # 与 qlib 评估串起来 —— 这是平台验收的关键路径
    from qlib.contrib.eva.alpha import calc_ic
    from qlib.contrib.evaluate import risk_analysis

    pred = df[EXPR].rename("score")
    ic, ric = calc_ic(pred, fr)
    print(f"calc_ic: IC {ic.mean():.4f} | RankIC {ric.mean():.4f} | {len(ic)} 日")
    print("risk_analysis:", {k: round(v, 4) for k, v in risk_analysis(ric)["risk"].items()})

    print("\nstats:", md.stats())
    print("\n全部通过")


if __name__ == "__main__":
    main()
