"""Verify backend/factors/evaluation.py end to end (must be a real file, see spike_market_data.py)."""
import importlib.util, os, sys
from pathlib import Path

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# 包导入链会撞上尚未改完的 core/db.py，先按文件加载两个模块并注入依赖
def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m); return m

md = load("md", "backend/factors/market_data.py")
ev = load("ev", "backend/factors/evaluation.py")
ev.market_data = md   # evaluation 里是 from ... import market_data

SYMS = ["000001.SZ","000002.SZ","600000.SH","600004.SH","600009.SH","600016.SH","600028.SH","600030.SH"]
EXPR = "$close/Ref($close,20)-1"

def main():
    rep = ev.factor_report(EXPR, symbols=SYMS, start_date="2024-03-01", end_date="2024-05-31")
    print("factor_report empty:", rep["empty"])
    print("  summary:", rep["summary"])
    print("  ic 点数:", len(rep["ic"]), "| long_short 点数:", len(rep["long_short"]))
    print("  risk:", rep["risk"])
    print("  首条 ic:", rep["ic"][0] if rep["ic"] else None)

    dec = ev.ic_by_period(EXPR, periods=(1,5,10), symbols=SYMS, start_date="2024-03-01", end_date="2024-05-31")
    print("\nic_by_period:", dec)

    bt = ev.portfolio_backtest(EXPR, market="csi300", start_date="2024-10-01", end_date="2024-12-31", topk=20, n_drop=2)
    print("\nportfolio_backtest empty:", bt["empty"], "| 净值点数:", len(bt["report"]))
    print("  risk:", bt["risk"])
    if bt["report"]:
        last = bt["report"][-1]
        print("  末条:", {k: last[k] for k in ("date","account","return","bench")})

if __name__ == "__main__":
    main()
