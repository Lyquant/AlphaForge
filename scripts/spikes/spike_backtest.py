"""Phase 1 spike (part 2): the portfolio backtest path that replaces the broken
`long_short_backtest`.

`qlib.contrib.evaluate.long_short_backtest` is broken in pyqlib 0.9.7 (it passes
`pred=` to `get_exchange`, which rejects it), so the backtest entry point is
`backtest_daily` + a strategy.

Run:  /Users/lx/quant/Qlib/.venv/bin/python scripts/spike_backtest.py
"""

import os

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

PROVIDER = os.environ.get("QLIB_PROVIDER_URI", "/Users/lx/quant/Qlib/data/qlib_cn")
START, END = "2024-10-01", "2025-03-31"   # SH000300 数据自 2024-09-18 起


def main():
    import qlib
    from qlib.data import D

    qlib.init(provider_uri=PROVIDER, region="cn")

    print("=== benchmark 可用性（qlib 用大写 SH000300，数据目录是 sh000300）===")
    for bench in ["SH000300", "sh000300"]:
        try:
            df = D.features([bench], ["$close"], start_time="2024-10-08", end_time="2024-10-15", freq="day")
            print(f"  {bench:10} -> {df.shape}")
        except Exception as e:
            print(f"  {bench:10} -> FAIL {type(e).__name__}: {str(e)[:100]}")

    print("\n=== backtest_daily + TopkDropoutStrategy ===")
    from qlib.contrib.strategy import TopkDropoutStrategy
    from qlib.contrib.evaluate import backtest_daily

    # 用表达式作为信号：以 csi300 为票池，取动量最高的 20 只
    signals = D.features(
        D.list_instruments(D.instruments("csi300"), start_time=START, end_time=END, as_list=True),
        ["$close/Ref($close,20)-1"],
        start_time=START,
        end_time=END,
        freq="day",
    ).iloc[:, 0]
    print(f"  信号 shape={signals.shape} 索引={signals.index.names}")

    try:
        strategy = TopkDropoutStrategy(signal=signals, topk=20, n_drop=2)
        report, positions = backtest_daily(
            start_time=START, end_time=END, strategy=strategy,
            account=1_000_000, benchmark="SH000300",
        )
        print(f"  [OK] 回测完成  report shape={report.shape}")
        print(report.round(4).tail(5).to_string())
        print(f"  持仓记录 shape={positions.shape}")
    except Exception as e:
        import traceback
        print(f"  [FAIL] {type(e).__name__}: {str(e)[:300]}")
        traceback.print_exc(limit=4)


if __name__ == "__main__":
    main()
