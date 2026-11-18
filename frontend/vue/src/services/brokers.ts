import api from './client'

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
  list: () => api.get('/trading/brokers'),
  create: (body: BrokerBody) => api.post('/trading/brokers', body),
  update: (id: string, body: Partial<BrokerBody> & { status?: string }) =>
    api.patch(`/trading/brokers/${encodeURIComponent(id)}`, body),
  remove: (id: string) => api.delete(`/trading/brokers/${encodeURIComponent(id)}`),
  check: (id: string) => api.post(`/trading/brokers/${encodeURIComponent(id)}/check`, null),
}
