/** Default instrument shown when a market is opened without a symbol. */
export const DEFAULT_SYMBOLS: Record<string, string> = {
  cn_a: '600000.SH',
  us: 'AAPL',
  hk: '00700.HK',
  crypto: 'BTC/USDT',
  forex: 'EURUSD',
  futures: 'GC00Y',
}

export function defaultSymbol(market: string): string {
  return DEFAULT_SYMBOLS[market] || ''
}
