import api from './client'

export interface AgentLesson {
  id: number
  project: string
  scope: string
  layer: string
  kind: string
  content: string
  confidence: number
  evidence: Record<string, any>
  status: 'active' | 'proposed' | 'applied' | 'rejected' | string
  source: string
  uses: number
  last_used_at?: string | null
  created_at: string
  updated_at: string
}

export interface AgentEpisode {
  episode_id: string
  turn_id: string
  task_id: string
  project: string
  scope: string
  strategy_id: string
  thread_id: string
  agent_key: string
  goal: string
  status: string
  outcome: string
  feedback: string
  feedback_note: string
  signals: Record<string, any>
  summary: string
  reflection: Record<string, any>
  created_at: string
  updated_at: string
}

export interface AgentLearning {
  lessons: AgentLesson[]
  counts: Record<string, Record<string, number>>
  outcomes: Array<{ outcome: string; n: number }>
  feedback: Array<{ feedback: string; n: number }>
  episodes: AgentEpisode[]
  skills: Array<{
    skill_key: string
    name: string
    description: string
    scope_kind: string
    enabled: boolean
    created_at?: string | null
  }>
  auto_apply: boolean
  auto_apply_confidence: number
}

export interface AgentTaskStep {
  id: number
  task_id: string
  step_index: number
  title: string
  prompt: string
  status: string
  turn_id: string
  summary: string
  error: string
  created_at: string
  updated_at: string
}

export interface AgentTask {
  task_id: string
  thread_id: string
  project: string
  scope: string
  strategy_id: string
  goal: string
  title: string
  plan: Array<{ title: string; prompt: string }>
  status: string
  step_index: number
  max_steps: number
  max_tokens: number
  used_tokens: number
  model_key: string
  model: string
  guidance: string
  last_turn_id: string
  last_error: string
  next_run_at: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
  steps: AgentTaskStep[]
}

export const agentRsiApi = {
  learning: () => api.get('/agent/learning') as unknown as Promise<AgentLearning>,
  addLesson: (body: {
    content: string
    kind?: string
    scope?: string
    layer?: string
    confidence?: number
  }) => api.post('/agent/learning/lessons', body) as Promise<{ lesson: AgentLesson }>,
  decideLesson: (lessonId: number, approve: boolean) =>
    api.post(
      `/agent/learning/lessons/${lessonId}/${approve ? 'approve' : 'reject'}`,
    ) as Promise<{ lesson: AgentLesson }>,
  tasks: (threadId: string) =>
    api.get(`/agent/threads/${encodeURIComponent(threadId)}/tasks`) as unknown as Promise<{
      tasks: AgentTask[]
    }>,
  createTask: (
    threadId: string,
    body: {
      goal: string
      title?: string
      max_steps?: number
      max_tokens?: number
      model_key?: string
      model?: string
    },
  ) =>
    api.post(`/agent/threads/${encodeURIComponent(threadId)}/tasks`, body) as Promise<{
      task: AgentTask
    }>,
  task: (taskId: string) =>
    api.get(`/agent/tasks/${encodeURIComponent(taskId)}`) as unknown as Promise<{
      task: AgentTask
    }>,
  action: (taskId: string, action: 'pause' | 'resume' | 'cancel') =>
    api.post(`/agent/tasks/${encodeURIComponent(taskId)}/${action}`) as Promise<{
      task: AgentTask
    }>,
  guidance: (taskId: string, text: string) =>
    api.post(`/agent/tasks/${encodeURIComponent(taskId)}/guidance`, { text }) as Promise<{
      task: AgentTask
    }>,
  tick: (taskId: string) =>
    api.post(`/agent/tasks/${encodeURIComponent(taskId)}/tick`) as Promise<{
      status: string
    }>,
}
