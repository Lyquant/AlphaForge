import sys
sys.path.insert(0, 'C:/AlphaForge')
from trading.config import TRADING_API_TOKEN
print(f"TRADING_API_TOKEN={TRADING_API_TOKEN}")
print(f"Length={len(TRADING_API_TOKEN)}")
print(f"Empty={not TRADING_API_TOKEN}")
