import api from './client'
import type { AxiosRequestConfig } from 'axios'

/** The Accounts page renders its own translated error toast. */
export const QUIET_CONFIG: AxiosRequestConfig = { skipGlobalErrorToast: true }

export interface BrokerRow {
  broker_id: string
  name: string
  broker: string
  broker_label: string
  market: string
  mode: string
  credential_env: string
  endpoint: string
  status: string
  note: string
  credentials_present: boolean
  credentials_hint: string
  created_at: string | null
  updated_at: string | null
}

export interface BrokerOption {
  value: string
  label: string
}

export interface BrokerBody {
  name: string
  broker: string
  market: string
  mode: string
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
}
