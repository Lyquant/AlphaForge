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
}

export interface SymbolRow {
  ts_code: string
  name: string
  industry: string
}

export type Series = (number | null)[]

export interface IndicatorValues {
  indicator: IndicatorDef
  ts_code: string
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

export const indicatorsApi = {
  catalog: () => api.get('/indicator/catalog', { timeout: 60000 }),
  symbols: (q = '', limit = 50) => api.get('/indicator/symbols', { params: { q, limit } }),
  values: (args: {
    indicator: string
    ts_code: string
    start?: string
    end?: string
    params?: Record<string, number>
  }) =>
    api.get('/indicator/values', {
      params: {
        indicator: args.indicator,
        ts_code: args.ts_code,
        start: args.start || undefined,
        end: args.end || undefined,
        params: args.params && Object.keys(args.params).length
          ? JSON.stringify(args.params)
          : undefined,
      },
      timeout: 120000,
    }),
}
