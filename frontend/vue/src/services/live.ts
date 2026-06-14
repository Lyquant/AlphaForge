import api from './client'
import type { AccountsListResponse } from '../types'

export const liveApi = {
  accounts: (): Promise<AccountsListResponse> => api.get('/live/trading/accounts'),
  account: (accountId: string) => api.get('/live/account', { params: { account_id: accountId } }),
  orders: (accountId?: string) => api.get('/live/orders', { params: accountId ? { account_id: accountId } : undefined }),
  placeOrder: (data: object) => api.post('/live/order', data),
  positions: (accountId?: string) => api.get('/live/positions', { params: accountId ? { account_id: accountId } : undefined }),
  pnl: (accountId?: string) => api.get('/live/pnl', { params: accountId ? { account_id: accountId } : undefined }),
  strategies: (accountId: string) => api.get('/live/strategies', { params: { account_id: accountId } }),
  connection: () => api.get('/live/connection'),
}
