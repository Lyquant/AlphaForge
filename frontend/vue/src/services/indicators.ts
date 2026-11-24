import api from './client'

export interface IndicatorParam {
  name: string
  label: string
  default: number
  minimum: number
  maximum: number
  step: number
}

export interface IndicatorDef {
  key: string
  label: string
  category: string
  description: string
  params: IndicatorParam[]
  outputs: string[]
  panel: string
  formula: string
  defaults: Record<string, number>
  custom?: boolean
}

export interface SymbolRow {
  market: string
  symbol: string
  name: string
  industry: string
}

export type Series = (number | null)[]

export interface IndicatorValues {
  indicator: IndicatorDef
  market: string
  interval?: string
  symbol: string
  name: string
  dates: string[]
  bars: {
    open: Series
    high: Series
    low: Series
    close: Series
    volume: Series
  }
  series: Record<string, Series>
  resolved_params: Record<string, number>
}

export interface CustomIndicatorBody {
  name: string
  formula: string
  panel?: string
  description?: string
}

export interface AlertCondition {
  output?: string
  operator?: 'above' | 'below'
  threshold?: number
}

export interface AlertRule extends AlertCondition {
  logic?: 'and' | 'or'
  conditions?: AlertCondition[]
}

export interface AlertBody {
  indicator_key: string
  symbol: string
  market?: string
  universe?: string
  params?: Record<string, number>
  rule?: AlertRule
  channels?: string[]
  interval_seconds?: number
  indicator_version?: number
}

export const indicatorsApi = {
  catalog: () => api.get('/indicator/catalog', { timeout: 60000 }),
  symbols: (market: string, q = '', limit = 50) =>
    api.get('/indicator/symbols', { params: { market, q, limit } }),
  custom: (limit = 50, offset = 0, q = '') =>
    api.get('/indicator/custom', { params: { limit, offset, q } }),
  createCustom: (body: CustomIndicatorBody) => api.post('/indicator/custom', body),
  updateCustom: (key: string, body: { formula: string; note?: string }) =>
    api.put(`/indicator/custom/${encodeURIComponent(key)}`, body),
  customVersions: (key: string) =>
    api.get(`/indicator/custom/${encodeURIComponent(key)}/versions`),
  restoreCustomVersion: (key: string, version: number) =>
    api.post(`/indicator/custom/${encodeURIComponent(key)}/versions/${version}/restore`),
  deleteCustom: (key: string) => api.delete(`/indicator/custom/${encodeURIComponent(key)}`),
  values: (args: {
    indicator: string
    market: string
    symbol: string
    start?: string
    end?: string
    params?: Record<string, number>
    points?: number
  }) =>
    api.get('/indicator/values', {
      params: {
        indicator: args.indicator,
        market: args.market,
        symbol: args.symbol,
        start: args.start || undefined,
        end: args.end || undefined,
        points: args.points || 600,
        params: args.params && Object.keys(args.params).length
          ? JSON.stringify(args.params)
          : undefined,
      },
      timeout: 120000,
    }),
  valuesBatch: (args: {
    market: string
    symbol: string
    interval?: string
    start?: string
    end?: string
    points?: number
    indicators: Array<{ id: string; key: string; params?: Record<string, number> }>
  }) =>
    api.post(
      '/indicator/values/batch',
      {
        market: args.market,
        symbol: args.symbol,
        interval: args.interval || '1d',
        start: args.start || undefined,
        end: args.end || undefined,
        points: args.points || 800,
        indicators: args.indicators,
      },
      { timeout: 120000 },
    ),
  alerts: (status = '', limit = 200, offset = 0) =>
    api.get('/indicator/alerts', { params: { status, limit, offset } }),
  alertEvents: (alert_id = '', limit = 100, offset = 0) =>
    api.get('/indicator/alerts/events', { params: { alert_id, limit, offset } }),
  createAlert: (body: AlertBody) => api.post('/indicator/alerts', body),
  runAlert: (id: string) => api.post(`/indicator/alerts/${encodeURIComponent(id)}/run`),
  runAllAlerts: () => api.post('/indicator/alerts/run'),
  deleteAlert: (id: string) => api.delete(`/indicator/alerts/${encodeURIComponent(id)}`),
}
