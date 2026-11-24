import api from './client'

export interface SearchItem {
  type: string
  label: string
  detail: string
  path: string
}

export interface SearchGroup {
  type: string
  label: string
  items: SearchItem[]
}

export const searchApi = {
  query: (q: string, limit = 8) =>
    api.get('/search', { params: { q, limit }, timeout: 15000 }) as unknown as Promise<{
      groups: SearchGroup[]
      total: number
    }>,
}
