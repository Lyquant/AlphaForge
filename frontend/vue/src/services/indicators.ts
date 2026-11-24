import api from './client'

export interface IndicatorParam {
  name: string
  label: string
  default: number | boolean | string
  minimum?: number | null
  maximum?: number | null
  step?: number | null
  kind?: string
  options?: string[]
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
  defaults: Record<string, number | boolean | string>
  custom?: boolean
  source?: string
}

export interface SymbolRow {
  market: string
  symbol: string
  name: string
  industry: string
}

export type Series = (number | null)[]

export interface PlotMeta {
  name: string
  panel: string
  color?: string | null
  style?: string
  width?: number
}

export interface AlertRow {
  index: number
  date?: string
  message: string
}

export interface Drawing {
  kind: string
  id: string
  panel?: string
  [key: string]: any
}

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
  plots?: PlotMeta[]
  alerts?: AlertRow[]
  drawings?: Drawing[]
  logs?: string[]
  truncated?: boolean
  resolved_params: Record<string, number | boolean | string>
}

export interface TradingViewScriptMeta {
  key: string
  name: string
  title: string
  short_name: string
  author: string
  likes: number
  kind: string
  is_strategy: boolean
  catalog_kind: string
  access: number | string | null
  script_id: string
  version: string
  image_id: string
  url: string
  lists: string[]
  ranks: Record<string, number>
  has_source: boolean
  port_key: string | null
  computable: boolean
}

export interface TradingViewScript extends TradingViewScriptMeta {
  pine_source: string
}

export interface TradingViewList {
  key: string
  label: string
  count: number
  scripts: TradingViewScriptMeta[]
}

export interface TradingViewCatalog {
  source: string
  captured_at: string
  total: number
  lists: TradingViewList[]
}

export interface ScriptRow {
  script_key: string
  kind: string
  name: string
  status: string
  version: number
  author: string
  error: string
  inputs_schema: IndicatorParam[]
  outputs_schema: string[]
  last_run_status?: string | null
  last_run_at?: string | null
  last_run_ms?: number | null
  created_at?: string
  updated_at?: string
}

export interface ScriptDetail extends ScriptRow {
  source: string
  meta?: Record<string, unknown>
}

export const scriptsApi = {
  list: (kind = 'indicator') =>
    api.get('/indicator/scripts', { params: { kind }, timeout: 30000 }),
  get: (key: string) =>
    api.get(`/indicator/scripts/${encodeURIComponent(key)}`, { timeout: 30000 }),
  create: (body: { key: string; source: string; name?: string; author?: string; note?: string }) =>
    api.post('/indicator/scripts', body, { timeout: 60000 }),
  update: (key: string, body: { source: string; note?: string; author?: string }) =>
    api.put(`/indicator/scripts/${encodeURIComponent(key)}`, body, { timeout: 60000 }),
  remove: (key: string) =>
    api.delete(`/indicator/scripts/${encodeURIComponent(key)}`, { timeout: 30000 }),
  validate: (key: string) =>
    api.post(`/indicator/scripts/${encodeURIComponent(key)}/validate`, {}, { timeout: 60000 }),
  activate: (key: string) =>
    api.post(`/indicator/scripts/${encodeURIComponent(key)}/activate`, {}, { timeout: 30000 }),
  disable: (key: string) =>
    api.post(`/indicator/scripts/${encodeURIComponent(key)}/disable`, {}, { timeout: 30000 }),
  versions: (key: string) =>
    api.get(`/indicator/scripts/${encodeURIComponent(key)}/versions`, { timeout: 30000 }),
  rollback: (key: string, version: number) =>
    api.post(
      `/indicator/scripts/${encodeURIComponent(key)}/rollback/${version}`,
      {},
      { timeout: 30000 },
    ),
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
  tradingview: () => api.get('/indicator/tradingview', { timeout: 60000 }),
  tradingviewScript: (key: string) =>
    api.get(`/indicator/tradingview/${encodeURIComponent(key)}`, { timeout: 60000 }),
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
    params?: Record<string, number | boolean | string>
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
