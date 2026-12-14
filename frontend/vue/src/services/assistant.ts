import api from './client'

/** A tab is a project: the assistant thread is keyed by what the tab shows. */
export interface AssistantScope {
  kind: 'strategy' | 'chart' | 'draft'
  strategyId?: string
  market?: string
  symbol?: string
  /** A new-strategy session: a conversation that owns no strategy yet. */
  draftId?: string
}

export interface AssistantStep {
  id: number
  turn_id: string
  thread_id: string
  strategy_id: string
  scope?: string
  seq: number
  role: 'user' | 'assistant' | 'tool' | string
  kind:
    | 'message'
    | 'tool_calls'
    | 'tool_call'
    | 'tool_result'
    | 'approval_request'
    | 'error'
    | string
  tool_name: string
  content: string
  payload: Record<string, any>
  latency_ms?: number
  tokens?: number
  created_at: string
}

export interface AssistantTurn {
  turn_id: string
  thread_id: string
  strategy_id: string
  job_id: string
  status:
    | 'queued'
    | 'running'
    | 'awaiting_approval'
    | 'completed'
    | 'failed'
    | 'cancelled'
    | string
  model: string
  error: string
  agent_key?: string
  usage?: { input_tokens?: number; output_tokens?: number; total_tokens?: number }
  cost_usd?: number
  latency_ms?: number
  approval_status?: string
  feedback?: string
  feedback_note?: string
  outcome?: string
  created_at: string
  completed_at: string | null
}

export interface AssistantAgent {
  key: string
  name: string
  model: string
  model_key?: string
  memory_enabled: boolean
  approval_mode?: 'auto' | 'writes' | 'read_only' | string
}

export interface AssistantApproval {
  turn_id?: string
  tool_calls?: Array<{ id: string; name: string; arguments: Record<string, any> }>
  write_count?: number
  max_writes?: number
}

export interface AssistantContext {
  used: number
  window: number
  remaining: number
  max_output: number
  model: string
  model_key: string
  turns: number
  session_input_tokens: number
  session_output_tokens: number
  session_tokens: number
  session_cost_usd: number
  last_output_tokens: number
  updated_at: string
}

export interface AssistantState {
  configured: boolean
  provider: string
  model: string
  scope: string
  agent?: AssistantAgent
  thread: { thread_id: string; strategy_id: string; scope?: string } | null
  turns: AssistantTurn[]
  steps: AssistantStep[]
  next_after_id: number
  active_turn?: AssistantTurn | null
  pending_approval?: AssistantApproval | null
  context?: AssistantContext | null
}

function base(scope: AssistantScope): string {
  if (scope.kind === 'strategy') {
    return `/strategy/${encodeURIComponent(String(scope.strategyId || ''))}/assistant`
  }
  if (scope.kind === 'draft') {
    return `/strategy/draft/${encodeURIComponent(String(scope.draftId || ''))}/assistant`
  }
  return `/chart/${encodeURIComponent(String(scope.market || ''))}/${encodeURIComponent(
    String(scope.symbol || ''),
  )}/assistant`
}

export function scopeEmpty(scope: AssistantScope): boolean {
  if (scope.kind === 'strategy') return !scope.strategyId
  if (scope.kind === 'draft') return !scope.draftId
  return !(scope.market && scope.symbol)
}

export const assistantApi = {
  read: (scope: AssistantScope, afterId = 0) =>
    api.get(base(scope), { params: { after_id: afterId } }) as unknown as Promise<AssistantState>,
  send: (scope: AssistantScope, prompt: string, context = '', interval = '') =>
    api.post(`${base(scope)}/turns`, {
      prompt,
      context,
      ...(scope.kind === 'chart' ? { interval: interval || '1d' } : {}),
    }) as Promise<{ turn_id: string; thread_id: string; job_id: string }>,
  cancel: (scope: AssistantScope, turnId: string) =>
    api.post(`${base(scope)}/turns/${encodeURIComponent(turnId)}/cancel`) as Promise<{
      status: string
    }>,
  approve: (turnId: string) =>
    api.post(`/agent/turns/${encodeURIComponent(turnId)}/approve`) as Promise<{
      status: string
      job_id: string
    }>,
  deny: (turnId: string) =>
    api.post(`/agent/turns/${encodeURIComponent(turnId)}/deny`) as Promise<{
      status: string
      job_id: string
    }>,
}
