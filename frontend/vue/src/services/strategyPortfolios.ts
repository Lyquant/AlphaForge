import api from './client'

export interface PortfolioMember {
  run_id: string
  weight: number
}

export interface StrategyPortfolio {
  portfolio_id: string
  name: string
  description: string
  member_count?: number
  members?: Array<PortfolioMember & { name?: string; strategy_id?: string; market?: string }>
  created_at?: string
  updated_at?: string
}

export interface PortfolioEvaluation {
  portfolio: StrategyPortfolio
  members: Array<{
    run_id: string
    name: string
    strategy_id: string
    weight: number
    total_return: number
    sharpe: number | null
    start: string
    end: string
  }>
  metrics: Record<string, number>
  equity: Array<{ date: string; equity: number; benchmark: number | null }>
  start: string
  end: string
}

export const portfolioApi = {
  list: () => api.get('/strategy/portfolios'),
  get: (id: string) => api.get(`/strategy/portfolios/${encodeURIComponent(id)}`),
  create: (body: { name: string; description?: string; members: PortfolioMember[] }) =>
    api.post('/strategy/portfolios', body),
  update: (id: string, body: { name: string; description?: string; members: PortfolioMember[] }) =>
    api.put(`/strategy/portfolios/${encodeURIComponent(id)}`, body),
  remove: (id: string) => api.delete(`/strategy/portfolios/${encodeURIComponent(id)}`),
  evaluate: (id: string) =>
    api.get(`/strategy/portfolios/${encodeURIComponent(id)}/evaluate`, { timeout: 120000 }),
}
