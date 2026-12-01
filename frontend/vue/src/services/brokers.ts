import api from './client'
import type { AxiosRequestConfig } from 'axios'

/** The Accounts page renders its own translated error toast. */
export const QUIET_CONFIG: AxiosRequestConfig = { skipGlobalErrorToast: true }

export interface BrokerRow {
  broker_id: string
  name: string
  broker: string
  broker_label: string
  provider_status: string
  markets: string[]
  use_for_data: boolean
  data_priority: number
  is_default: boolean
  data_capabilities: { quotes: boolean; bars: boolean; bar_intervals: string[] }
  credential_fields: { name: string; label: string; required: boolean; secret: boolean }[]
  market: string
  environment: string
  environment_label: string
  adapter_key: string
  adapter_installed: boolean
  external_account_ref: string
  credential_env: string
  endpoint: string
  status: string
  note: string
  mode: string
  live: boolean
  data_ok: boolean
  trading_ok: boolean
  verified: boolean
  account_count: number
  credentials_present: boolean
  credentials_hint: string
  created_at: string | null
  updated_at: string | null
}

export interface BrokerOption {
  value: string
  label: string
  markets: string[]
  status: string
  environments: string[]
}

export interface BrokerBody {
  name: string
  broker: string
  market: string
  environment: string
  adapter_key?: string
  external_account_ref?: string
  use_for_data?: boolean
  data_priority?: number
  credential_env?: string
  endpoint?: string
  note?: string
}

export const brokersApi = {
  list: () => api.get('/trading/brokers', QUIET_CONFIG),
  create: (body: BrokerBody, config?: AxiosRequestConfig) =>
    api.post('/trading/brokers', body, { ...QUIET_CONFIG, ...config }),
  update: (id: string, body: Partial<BrokerBody> & { status?: string }, config?: AxiosRequestConfig) =>
    api.patch(`/trading/brokers/${encodeURIComponent(id)}`, body, { ...QUIET_CONFIG, ...config }),
  remove: (id: string, config?: AxiosRequestConfig) =>
    api.delete(`/trading/brokers/${encodeURIComponent(id)}`, { ...QUIET_CONFIG, ...config }),
  check: (id: string) =>
    api.post(`/trading/brokers/${encodeURIComponent(id)}/check`, null, QUIET_CONFIG),
  restoreDefault: () => api.post('/trading/brokers/default-data', null, QUIET_CONFIG),
}
