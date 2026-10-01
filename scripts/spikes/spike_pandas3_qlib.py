"""Phase 1 spike: does pyqlib 0.9.7 work under pandas 3?

Exercises every qlib API the new architecture depends on, so that a pandas-3
incompatibility surfaces here instead of halfway through the rewrite.

Run:  /Users/lx/quant/Qlib/.venv/bin/python scripts/spike_pandas3_qlib.py
"""

import os
import traceback

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

PROVIDER = os.environ.get("QLIB_PROVIDER_URI", "/Users/lx/quant/Qlib/data/qlib_cn")
SYMS = ["000001.SZ", "000002.SZ", "600000.SH", "600004.SH", "000006.SZ", "600009.SH"]
START, END = "2024-03-01", "2024-04-15"

FACTOR_EXPR = "$close/Ref($close,20)-1"
LABEL_EXPR = "Ref($close,-1)/$close-1"

results = []


def step(name, fn):
    try:
        out = fn()
        results.append((name, "OK", ""))
        print(f"  [OK]   {name}" + (f"  -> {out}" if out is not None else ""), flush=True)
    except Exception as e:
        results.append((name, "FAIL", f"{type(e).__name__}: {e}"))
        print(f"  [FAIL] {name}: {type(e).__name__}: {str(e)[:200]}", flush=True)
        traceback.print_exc(limit=3)


def main():
    import numpy as np
    import pandas as pd

    print("=== 版本 ===")
    print(f"  pandas {pd.__version__}  numpy {np.__version__}")
    import qlib
    print(f"  qlib {qlib.__version__}")

    qlib.init(provider_uri=PROVIDER, region="cn")

    from qlib.data import D

    print("\n=== 数据与表达式 ===")
    step("D.features 因子表达式", lambda: D.features(SYMS, [FACTOR_EXPR], START, END, freq="day").shape)
    step("D.features 未来收益 label", lambda: D.features(SYMS, [LABEL_EXPR], START, END, freq="day").shape)
    step("D.calendar", lambda: len(D.calendar(start_time=START, end_time=END, freq="day")))

    pred = D.features(SYMS, [FACTOR_EXPR], START, END, freq="day").iloc[:, 0]
    label = D.features(SYMS, [LABEL_EXPR], START, END, freq="day").iloc[:, 0]
    pred.name, label.name = "score", "label"
    print(f"  pred 索引: {pred.index.names}  label 索引: {label.index.names}")
    print(f"  label 末值样例: {label.dropna().head(3).round(4).to_dict()}")

    print("\n=== qlib.contrib.eva（因子评估）===")
    from qlib.contrib.eva.alpha import calc_ic, calc_long_short_return, calc_long_short_prec

    ic, ric = calc_ic(pred, label)
    step("calc_ic", lambda: f"IC 均值 {ic.mean():.4f}  RankIC 均值 {ric.mean():.4f}  ({len(ic)} 日)")

    def _ls():
        r = calc_long_short_return(pred, label)
        return f"多空收益均值 {np.asarray(r[0]).mean():.4f}"
    step("calc_long_short_return", _ls)
    step("calc_long_short_prec", lambda: f"{np.asarray(calc_long_short_prec(pred, label)[0]).mean():.4f}")

    print("\n=== qlib.contrib.evaluate（风险指标 / 回测）===")
    from qlib.contrib.evaluate import risk_analysis, long_short_backtest

    step("risk_analysis", lambda: risk_analysis(ic).round(4).to_dict())
    step("long_short_backtest", lambda: {k: v for k, v in long_short_backtest(pred).items()} if isinstance(long_short_backtest(pred), dict) else type(long_short_backtest(pred)).__name__)

    print("\n=== qlib processor（截面处理）===")
    from qlib.data.dataset.processor import CSZScoreNorm, CSRankNorm

    def handler_shaped():
        """qlib processor 要求：索引含 datetime 层级 + 列是 MultiIndex（第一层为组名）。"""
        df = pred.to_frame("$my_factor")
        df.columns = pd.MultiIndex.from_tuples([("feature", "$my_factor")])
        return df

    def _csnorm():
        df = handler_shaped()
        out = CSZScoreNorm(fields_group="feature")(df)
        return f"截面 zscore 后 每日均值≈0: {abs(out.groupby('datetime').mean().mean().iloc[0]) < 1e-9}"
    step("CSZScoreNorm", _csnorm)

    def _csrank():
        df = handler_shaped()
        out = CSRankNorm(fields_group="feature")(df)
        return f"截面 rank 后 值域 {out.iloc[:, 0].min():.2f}~{out.iloc[:, 0].max():.2f}"
    step("CSRankNorm", _csrank)

    print("\n=== 汇总 ===")
    ok = sum(1 for _, s, _ in results if s == "OK")
    print(f"  通过 {ok}/{len(results)}")
    for n, s, err in results:
        if s == "FAIL":
            print(f"    - {n}: {err[:150]}")
    print("\n结论：", "pandas 3 下全部可用" if ok == len(results) else "存在不兼容项，需评估替代方案")


if __name__ == "__main__":
    main()
