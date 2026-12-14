import api from './client'

export interface AgentModel {
  model_key: string
  label: string
  provider: string
  model: string
  base_url: string
  credential_env: string
  max_tokens: number
  context_window?: number
  price_in?: number
  price_out?: number
  reasoning_effort?: string
  enabled: boolean
  configured?: boolean
  requires_key?: boolean
  updated_at?: string | null
}

export interface GlobalSettings {
  default_model_key: string
  max_steps: number
  turn_timeout: number
  monthly_token_budget?: number
}

export interface ProviderInfo {
  key: string
  label: string
  protocol: string
  base_url: string
  credential_env: string
  default_model: string
}

export interface DiscoveredModel {
  id: string
  label: string
}

/** One entry of the unified model list: a profile plus a concrete model id. */
export interface CatalogModel {
  value: string
  model_key: string
  model: string
  label: string
  short_label: string
  provider: string
  provider_label: string
  profile_label: string
  context_window: number
  price_in: number
  price_out: number
  configured: boolean
}

export interface CatalogProvider {
  provider: string
  label: string
  models: CatalogModel[]
}

export interface ModelCatalog {
  models: CatalogModel[]
  providers: CatalogProvider[]
  errors: Array<{ provider: string; provider_label: string; error: string }>
}

export interface AgentSettingsState {
  settings: GlobalSettings
  models: AgentModel[]
  effective?: Record<string, any>
  providers: string[]
  provider_catalog?: ProviderInfo[]
  defaults: {
    models: Record<string, string>
    base_urls: Record<string, string>
    credential_envs: Record<string, string>
  }
}

export interface AgentSession {
  thread_id: string
  scope: string
  title: string
  created_at: string
  updated_at: string
  running?: number
  steps?: number
}

export interface AgentTool {
  name: string
  label: string
  description: string
  scope_kind: 'strategy' | 'chart' | 'draft' | 'any'
  group: 'read' | 'write' | 'data' | 'memory' | string
}

export interface AgentDefinition {
  agent_key: string
  name: string
  scope_kind: string
  description: string
  system_prompt: string
  soul: string
  skills: string[]
  tools: string[]
  model: string
  model_key: string
  max_steps: number
  temperature: number | null
  memory_enabled: boolean
  memory_limit: number
  approval_mode?: 'auto' | 'writes' | 'read_only' | string
  max_writes?: number
  enabled: boolean
  updated_at?: string | null
  default?: boolean
}

export type MemoryLayer = 'session' | 'project' | 'module'

export interface AgentSkill {
  skill_key: string
  name: string
  description: string
  scope_kind: string
  content: string
  enabled: boolean
  updated_at?: string | null
  default?: boolean
}

export interface AgentMemory {
  id: number
  layer: MemoryLayer | string
  scope: string
  project: string
  content: string
  source: string
  pinned: boolean
  expires_at?: string | null
  created_at: string
  updated_at: string
}

export interface AgentDefinitionVersion {
  id: number
  agent_key: string
  version: number
  snapshot?: Partial<AgentDefinition>
  note: string
  origin: string
  actor: string
  created_at: string
}

export interface AgentUsageRow {
  agent_key: string
  model: string
  turns: number
  failed: number
  input_tokens: number
  output_tokens: number
  total_tokens: number
  cost_usd: number
  avg_latency_ms: number
}

export interface AgentUsage {
  project: string
  days: number
  totals: Partial<AgentUsageRow> & { turns?: number; failed?: number }
  by_model: AgentUsageRow[]
  by_day: Array<{ day: string; turns: number; total_tokens: number; cost_usd: number }>
}

export interface AgentDocument {
  id: number
  project: string
  scope: string
  title: string
  source: string
  chars?: number
  created_at: string
}

export interface AgentTrigger {
  trigger_id: string
  project: string
  scope: string
  prompt: string
  every_minutes: number
  model_key: string
  interval?: string
  enabled: boolean
  thread_id: string
  last_run_at: string | null
  next_run_at: string
  created_at: string
}

export interface AgentEmbeddingStatus {
  vector: boolean
  enabled: boolean
  provider: string
  model: string
  base_url: string
  dimensions: number
  counts: Record<string, { chunks: number; sources: number }>
  by_model?: Record<string, Record<string, { chunks: number; sources: number }>>
}

export const agentSettingsApi = {
  read: () => api.get('/agent/settings') as unknown as Promise<AgentSettingsState>,
  save: (body: Partial<GlobalSettings>) =>
    api.put('/agent/settings', body) as unknown as Promise<{ settings: GlobalSettings }>,
  saveModel: (key: string, body: Partial<AgentModel> & { make_default?: boolean }) =>
    api.put(`/agent/models/${encodeURIComponent(key)}`, body) as unknown as Promise<{
      model: AgentModel
      default_model_key: string
    }>,
  discoverModels: (body: { provider: string; base_url?: string; credential_env?: string }) =>
    api.post('/agent/models/discover', body, { timeout: 30000 }) as unknown as Promise<{
      provider: string
      url: string
      models: DiscoveredModel[]
      count: number
      has_key: boolean
    }>,
  deleteModel: (key: string) =>
    api.delete(`/agent/models/${encodeURIComponent(key)}`) as unknown as Promise<{
      deleted: boolean
      default_model_key: string
    }>,
  testModel: (key: string) =>
    api.post(`/agent/models/${encodeURIComponent(key)}/test`, {}, { timeout: 60000 }) as unknown as Promise<{
      ok: boolean
      key: string
      model: string
      provider?: string
      reply?: string
      error?: string
    }>,
  modelCatalog: () => api.get('/agent/model-catalog') as unknown as Promise<ModelCatalog>,
  definitions: () =>    api.get('/agent/definitions') as unknown as Promise<{
      agents: AgentDefinition[]
      tools: AgentTool[]
      skills: AgentSkill[]
      memory_layers: string[]
    }>,
  saveSkill: (key: string, body: Partial<AgentSkill>) =>
    api.put(`/agent/skills/${encodeURIComponent(key)}`, body) as unknown as Promise<{
      skill: AgentSkill
    }>,
  deleteSkill: (key: string) =>
    api.delete(`/agent/skills/${encodeURIComponent(key)}`) as unknown as Promise<{
      deleted: boolean
    }>,
  saveDefinition: (key: string, body: Partial<AgentDefinition>) =>
    api.put(`/agent/definitions/${encodeURIComponent(key)}`, body) as unknown as Promise<{
      agent: AgentDefinition
    }>,
  createDefinition: (body: Partial<AgentDefinition> & { agent_key: string }) =>
    api.post('/agent/definitions', body) as unknown as Promise<{ agent: AgentDefinition }>,
  duplicateDefinition: (key: string, agentKey: string, name = '') =>
    api.post(`/agent/definitions/${encodeURIComponent(key)}/duplicate`, {
      agent_key: agentKey,
      name,
    }) as unknown as Promise<{ agent: AgentDefinition }>,
  activateDefinition: (key: string) =>
    api.post(`/agent/definitions/${encodeURIComponent(key)}/activate`) as unknown as Promise<{
      agent: AgentDefinition
    }>,
  deleteDefinition: (key: string) =>
    api.delete(`/agent/definitions/${encodeURIComponent(key)}`) as unknown as Promise<{
      deleted: boolean
      agent_key: string
    }>,
  definitionVersions: (key: string, limit = 50) =>
    api.get(`/agent/definitions/${encodeURIComponent(key)}/versions`, {
      params: { limit },
    }) as unknown as Promise<{ versions: AgentDefinitionVersion[] }>,
  restoreDefinition: (key: string, version: number) =>
    api.post(
      `/agent/definitions/${encodeURIComponent(key)}/versions/${version}/restore`,
    ) as unknown as Promise<{ agent: AgentDefinition }>,
  usage: (days = 30) =>
    api.get('/agent/usage', { params: { days } }) as unknown as Promise<AgentUsage>,
}

export const agentKnowledgeApi = {
  list: (scope = '', limit = 50) =>
    api.get('/agent/documents', { params: { scope, limit } }) as unknown as Promise<{
      documents: AgentDocument[]
    }>,
  add: (body: { scope?: string; title: string; content: string; source?: string }) =>
    api.post('/agent/documents', body) as unknown as Promise<{ document: AgentDocument }>,
  remove: (id: number) =>
    api.delete(`/agent/documents/${id}`) as unknown as Promise<{ deleted: boolean }>,
  embeddingStatus: () =>
    api.get('/agent/embeddings') as unknown as Promise<AgentEmbeddingStatus>,
  reindex: () =>
    api.post('/agent/embeddings/reindex') as unknown as Promise<{
      status: string
      job_id: string
      ready: boolean
      embedding: AgentEmbeddingStatus
    }>,
}

export const agentTriggerApi = {
  list: () => api.get('/agent/triggers') as unknown as Promise<{ triggers: AgentTrigger[] }>,
  save: (body: Partial<AgentTrigger> & { scope: string; prompt: string }) =>
    api.post('/agent/triggers', body) as unknown as Promise<{ trigger: AgentTrigger }>,
  remove: (id: string) =>
    api.delete(`/agent/triggers/${encodeURIComponent(id)}`) as unknown as Promise<{
      deleted: boolean
    }>,
  run: (id: string) =>
    api.post(`/agent/triggers/${encodeURIComponent(id)}/run`) as unknown as Promise<{
      status: string
      turn_id: string
      job_id: string
    }>,
}

export const agentSessionApi = {
  list: (scope: string) =>
    api.get('/agent/threads', { params: { scope } }) as unknown as Promise<{
      scope: string
      threads: AgentSession[]
    }>,
  create: (scope: string, title = '', strategyId = '') =>
    api.post('/agent/threads', { scope, title, strategy_id: strategyId }) as unknown as Promise<{
      session: AgentSession
    }>,
  read: (threadId: string, afterId = 0) =>
    api.get(`/agent/threads/${encodeURIComponent(threadId)}`, {
      params: { after_id: afterId },
    }) as unknown as Promise<any>,
  rename: (threadId: string, title: string) =>
    api.patch(`/agent/threads/${encodeURIComponent(threadId)}`, { title }) as unknown as Promise<{
      session: AgentSession
    }>,
  remove: (threadId: string) =>
    api.delete(`/agent/threads/${encodeURIComponent(threadId)}`) as unknown as Promise<{
      deleted: boolean
    }>,
  send: (
    threadId: string,
    prompt: string,
    context = '',
    modelKey = '',
    interval = '',
    model = '',
    reasoning = '',
  ) =>
    api.post(`/agent/threads/${encodeURIComponent(threadId)}/turns`, {
      prompt,
      context,
      model_key: modelKey,
      model,
      reasoning,
      interval: interval || '1d',
    }) as unknown as Promise<{ turn_id: string; thread_id: string; job_id: string }>,
  cancel: (threadId: string) =>
    api.post(`/agent/threads/${encodeURIComponent(threadId)}/cancel`) as unknown as Promise<{
      status: string
    }>,
  compact: (threadId: string) =>
    api.post(`/agent/threads/${encodeURIComponent(threadId)}/compact`) as unknown as Promise<{
      compacted: boolean
      reason?: string
      messages?: number
      tokens_before?: number
      tokens_summary?: number
      through_id?: number
      summary?: string
      step_id?: number
    }>,
  clear: (threadId: string) =>
    api.post(`/agent/threads/${encodeURIComponent(threadId)}/clear`) as unknown as Promise<{
      cleared: boolean
      steps: number
      turns: number
    }>,
}

export const agentMemoryApi = {
  list: (scope: string, layer = '', query = '', limit = 50) =>
    api.get('/agent/memory', { params: { scope, layer, query, limit } }) as unknown as Promise<{
      scope: string
      layer: string
      memories: AgentMemory[]
      total: number
    }>,
  add: (scope: string, content: string, layer: MemoryLayer = 'project', pinned = false) =>
    api.post('/agent/memory', { scope, content, layer, pinned }) as unknown as Promise<{
      memory: AgentMemory
    }>,
  update: (id: number, body: { content?: string; pinned?: boolean }) =>
    api.patch(`/agent/memory/${id}`, body) as unknown as Promise<{ memory: AgentMemory }>,
  remove: (id: number) =>
    api.delete(`/agent/memory/${id}`) as unknown as Promise<{ deleted: boolean }>,
}
