<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { debounce, onRealtime, realtimeConnected } from '../composables/useRealtime'
import {
  assistantApi,
  scopeEmpty,
  type AssistantApproval,
  type AssistantScope,
  type AssistantState,
  type AssistantStep,
} from '../services/assistant'
import { useDrawerStore } from '../stores/drawer'
import { setAgentFollow } from '../composables/useAgentFollow'
import {
  agentSessionApi,
  agentSettingsApi,
  type AgentSession,
  type CatalogModel,
} from '../services/agentSettings'
import { t } from '../i18n'
import { renderMarkdown } from '../utils/markdown'
import { toolLabel } from '../utils/toolLabels'
import { agentRsiApi, type AgentTask } from '../services/agentRsi'

const props = withDefaults(
  defineProps<{
    scope: AssistantScope
    /** Drawer column title. */
    title?: string
    /** What the tab is showing, sent with every turn. */
    context?: string
    /** Display name for the intro copy (strategy name / symbol). */
    name?: string
    /** Chart tabs pass their interval so the tool defaults match the screen. */
    interval?: string
    /** A strategy that is still the empty stub: the panel offers to write it. */
    seeding?: boolean
    /** Run id → name, so an artifact chip reads as the run, not its id. */
    artifactNames?: Record<string, string>
  }>(),
  { title: 'Research assistant', context: '', name: '', interval: '1d', seeding: false },
)
const emit = defineEmits<{
  (event: 'open-run', runId: string): void
  (event: 'open-artifact', artifact: { kind: 'run' | 'sweep'; id: string; label: string }): void
  /** A new-strategy session created its strategy; the shell takes it over. */
  (event: 'created', payload: { id: string; name: string }): void
  (event: 'chart-action', action: Record<string, any>): void
}>()

const drawer = useDrawerStore()
const state = ref<AssistantState | null>(null)
// chart_action is a client-side instruction: the server returns the action and
// the open chart applies it once, when the tool result first appears.
const appliedChartActions = new Set<number>()
watch(
  () => state.value?.steps || [],
  (steps) => {
    for (const step of steps) {
      if (step.kind !== 'tool_result' || appliedChartActions.has(step.id)) continue
      let parsed: any = null
      try {
        parsed = JSON.parse(step.content || '{}')
      } catch {
        continue
      }
      const action = parsed?.chart_action
      if (!action || typeof action !== 'object') continue
      appliedChartActions.add(step.id)
      emit('chart-action', action)
    }
  },
  { deep: true },
)
// A new-strategy session ends when the assistant's create_strategy call lands:
// the shell swaps the session for the strategy the tool created.
const createdStrategyIds = new Set<number>()
watch(
  () => state.value?.steps || [],
  (steps) => {
    if (props.scope.kind !== 'draft') return
    for (const step of steps) {
      if (step.kind !== 'tool_result' || createdStrategyIds.has(step.id)) continue
      if (step.tool_name !== 'create_strategy') continue
      let parsed: any = null
      try {
        parsed = JSON.parse(step.content || '{}')
      } catch {
        continue
      }
      const id = String(parsed?.strategy_id || '')
      if (!id) continue
      createdStrategyIds.add(step.id)
      emit('created', { id, name: String(parsed?.name || '') })
    }
  },
  { deep: true },
)

// A project can run several sessions at once: one chat per task.
const sessions = ref<AgentSession[]>([])
const activeSessionId = ref('')
// One list of every model the configured providers serve, keyed
// "profile::model". The composer picks a model, not a provider.
const catalog = ref<CatalogModel[]>([])
const modelValue = ref('')
// low / medium / high; '' follows the model profile's own default.
const effort = ref('')
const effortMenuOpen = ref(false)
const EFFORTS = computed(() => [
  { value: '', label: t('Auto') },
  { value: 'low', label: t('Low') },
  { value: 'medium', label: t('Medium') },
  { value: 'high', label: t('High') },
])
const effortLabel = computed(
  () => EFFORTS.value.find((item) => item.value === effort.value)?.label || t('Auto'),
)
const modelMenuOpen = ref(false)
// A model the user picked is kept even when the agent's own profile differs.
const modelPinned = ref(false)
const loading = ref(false)
const error = ref('')
const prompt = ref('')
const sending = ref(false)
const approving = ref(false)
const streamingText = ref('')
const streamingTurnId = ref('')
const toolLabels = ref<Record<string, string>>({})
const inputBox = ref<HTMLTextAreaElement | null>(null)
// A message typed while a turn is running waits here and is sent when that
// turn settles, the way every other chat harness queues input.
type QueuedMessage = { id: number; text: string }
const queue = ref<QueuedMessage[]>([])
let queuedId = 0
const flushing = ref(false)
// A queued message can interrupt the running turn and run immediately.
const interrupting = ref(false)
// The server tags streamed deltas with the model step they belong to; a new
// step starts a new bubble instead of appending to the previous thought.
const streamingSeq = ref(-1)
// Follow the bottom only while the user is already at the bottom.
const stickToBottom = ref(true)
// Name of the slash command currently running ('' when idle).
const runningCommand = ref('')
// The active long task for this session (one at a time).
const task = ref<AgentTask | null>(null)
const tasks = ref<AgentTask[]>([])
const taskGuidance = ref('')
const taskBusy = ref(false)

const threadId = computed(() => activeSessionId.value)
const interactive = computed(() => !scopeEmpty(props.scope))
const selectedModel = computed(
  () => catalog.value.find((item) => item.value === modelValue.value) || null,
)
const catalogGroups = computed(() => {
  const groups: Array<{ provider: string; label: string; models: CatalogModel[] }> = []
  for (const item of catalog.value) {
    let group = groups.find((entry) => entry.provider === item.provider)
    if (!group) {
      group = {
        provider: item.provider,
        label: item.provider_label || item.provider,
        models: [],
      }
      groups.push(group)
    }
    group.models.push(item)
  }
  return groups
})
const configured = computed(() => {
  if (!interactive.value) return false
  if (selectedModel.value) return selectedModel.value.configured !== false
  return state.value?.configured !== false
})
const agentLabel = computed(() => state.value?.agent?.name || t('Research assistant'))
const active = computed(() => state.value?.active_turn || null)
const pendingApproval = computed<AssistantApproval | null>(
  () => state.value?.pending_approval || null,
)
const busy = computed(() => sending.value || Boolean(active.value))
const lastId = computed(() => state.value?.next_after_id || 0)
const taskTerminal = computed(() =>
  ['completed', 'failed', 'cancelled'].includes(String(task.value?.status || '')),
)
function taskStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    planning: 'Planning',
    running: 'Running',
    paused: 'Paused',
    awaiting_approval: 'Awaiting approval',
    completed: 'Completed',
    failed: 'Failed',
    cancelled: 'Cancelled',
  }
  return t(labels[status] || status)
}

// The drawer header is the tab's title. It carries the agent identity instead
// of a generic "Research assistant" label, so the panel does not need a second
// title row of its own.
const drawerTitle = computed(() => agentLabel.value || props.title)
watch(
  [drawerTitle, () => props.name],
  ([title, name]) => {
    drawer.setChat(title, name || '')
  },
  { immediate: true },
)

const contextOpen = ref(false)
const context = computed(() => state.value?.context || null)
const RING_RADIUS = 9
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS
const contextWindow = computed(() =>
  Number(selectedModel.value?.context_window || context.value?.window || 0),
)
const contextPercent = computed(() => {
  const info = context.value
  if (!contextWindow.value) return 0
  return Math.min(
    100,
    Math.max(0, Math.round((Number(info?.used || 0) / contextWindow.value) * 100)),
  )
})
const ringOffset = computed(
  () => RING_CIRCUMFERENCE * (1 - contextPercent.value / 100),
)
const ringColor = computed(() =>
  contextPercent.value >= 90
    ? '#d9534f'
    : contextPercent.value >= 70
      ? '#d68910'
      : 'var(--primary)',
)
function compactTokens(value?: number): string {
  const number = Number(value || 0)
  if (number >= 1_000_000) return `${(number / 1_000_000).toFixed(1)}M`
  if (number >= 1_000) return `${(number / 1_000).toFixed(1)}k`
  return String(Math.round(number))
}
const contextUsedLabel = computed(() => compactTokens(context.value?.used))
const contextWindowLabel = computed(() => compactTokens(contextWindow.value))
const contextRemaining = computed(() =>
  Math.max(0, contextWindow.value - Number(context.value?.used || 0)),
)
const activeModelLabel = computed(
  () =>
    (selectedModel.value
      ? selectedModel.value.label || selectedModel.value.model
      : context.value?.model) || '—',
)
const activeMaxOutput = computed(() =>
  Number(context.value?.max_output || 0),
)

type ToolItem = {
  id: number
  name: string
  args: string
  result: string
  ok: boolean
}

type ArtifactRef = { kind: 'run' | 'sweep'; id: string; label: string }

type Item =
  | { type: 'user'; id: number; text: string }
  | { type: 'assistant'; id: number; text: string; artifacts?: ArtifactRef[] }
  | { type: 'error'; id: number; text: string }
  | { type: 'compaction'; id: number; text: string; messages: number }
  | { type: 'run'; id: number; thoughts: string[]; tools: ToolItem[]; failed: number }

function resultOf(step: AssistantStep | undefined): Record<string, any> | null {
  if (!step) return null
  try {
    const parsed = JSON.parse(step.content || '{}')
    return typeof parsed === 'object' && parsed ? parsed : null
  } catch {
    return null
  }
}

function nextKind(steps: AssistantStep[], index: number): string {
  for (let cursor = index + 1; cursor < steps.length; cursor += 1) {
    const step = steps[cursor]
    if (step.kind === 'tool_result' || step.kind === 'approval_request') continue
    return step.kind
  }
  return ''
}

const items = computed<Item[]>(() => {
  const steps = state.value?.steps || []
  const results = new Map<string, AssistantStep>()
  for (const step of steps) {
    if (step.kind === 'tool_result' && step.payload?.tool_call_id) {
      results.set(String(step.payload.tool_call_id), step)
    }
  }
  const out: Item[] = []
  let run: Extract<Item, { type: 'run' }> | null = null
  // What this turn produced, so the reply can carry it as a chip instead of an
  // id the reader has to hunt for in the run list.
  let pendingArtifacts: ArtifactRef[] = []
  const noteArtifact = (artifact: ArtifactRef) => {
    if (pendingArtifacts.some(item => item.kind === artifact.kind && item.id === artifact.id)) return
    pendingArtifacts.push(artifact)
  }

  const startRun = (id: number) => {
    if (!run) run = { type: 'run', id, thoughts: [], tools: [], failed: 0 }
    return run
  }
  const flush = () => {
    if (run) {
      out.push(run)
      run = null
    }
  }
  const pushTool = (id: number, name: string, args: string, resultStep?: AssistantStep) => {
    const result = resultOf(resultStep)
    const ok = !result || (!('error' in result) && !('denied' in result))
    const current = startRun(id)
    current.tools.push({
      id,
      name,
      args,
      result: resultStep?.content || '',
      ok,
    })
    if (!ok) current.failed += 1
  }

  for (let index = 0; index < steps.length; index += 1) {
    const step = steps[index]
    if (step.role === 'user') {
      flush()
      pendingArtifacts = []
      out.push({ type: 'user', id: step.id, text: step.content })
      continue
    }
    if (step.kind === 'tool_result' && ['run_backtest', 'run_sweep', 'deploy_run'].includes(String(step.tool_name))) {
      const payload = resultOf(step) || {}
      const runId = String(payload.run_id || '')
      const batchId = String(payload.batch_id || '')
      if (runId) {
        noteArtifact({ kind: 'run', id: runId, label: props.artifactNames?.[runId] || runId })
      }
      if (batchId) {
        noteArtifact({ kind: 'sweep', id: batchId, label: String(payload.label || batchId) })
      }
      continue
    }
    if (step.kind === 'tool_calls') {
      const calls = (step.payload?.tool_calls || []) as Array<{
        id: string
        name: string
        arguments?: Record<string, any>
      }>
      calls.forEach((call, callIndex) => {
        pushTool(
          step.id * 100 + callIndex,
          call.name,
          JSON.stringify(call.arguments || {}, null, 2),
          results.get(String(call.id)),
        )
      })
      continue
    }
    if (step.kind === 'tool_call') {
      pushTool(
        step.id,
        step.tool_name,
        step.content,
        results.get(String(step.payload?.tool_call_id || '')),
      )
      continue
    }
    if (step.kind === 'tool_result' || step.kind === 'approval_request') continue
    if (step.kind === 'compaction') {
      flush()
      out.push({
        type: 'compaction',
        id: step.id,
        text: step.content,
        messages: Number(step.payload?.messages || 0),
      })
      continue
    }
    if (step.kind === 'error') {
      flush()
      out.push({ type: 'error', id: step.id, text: step.content })
      continue
    }
    if (step.role === 'assistant' && step.content) {
      if (nextKind(steps, index) === 'tool_calls' || nextKind(steps, index) === 'tool_call') {
        startRun(step.id).thoughts.push(step.content)
      } else {
        flush()
        out.push({
          type: 'assistant',
          id: step.id,
          text: step.content,
          artifacts: pendingArtifacts.length ? [...pendingArtifacts] : undefined,
        })
        pendingArtifacts = []
      }
    }
  }
  flush()
  return out
})

function stepCount(count: number) {
  return count === 1 ? t('{n} step', { n: count }) : t('{n} steps', { n: count })
}

function labelForTool(name: string) {
  return toolLabel(name, toolLabels.value[name] || '')
}

async function loadToolLabels() {
  try {
    const res = await agentSettingsApi.definitions()
    toolLabels.value = Object.fromEntries(
      (res.tools || []).map((tool) => [tool.name, tool.label]),
    )
  } catch {
    toolLabels.value = {}
  }
}

function approvalArgs(call: { arguments?: Record<string, any> }) {
  try {
    return JSON.stringify(call.arguments || {}, null, 2)
  } catch {
    return ''
  }
}

async function decideApproval(approve: boolean) {
  const turn = active.value
  if (!turn || approving.value) return
  approving.value = true
  error.value = ''
  try {
    if (approve) await assistantApi.approve(turn.turn_id)
    else await assistantApi.deny(turn.turn_id)
    streamingText.value = ''
    await loadSessions()
    await refresh()
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not resolve the approval')
  } finally {
    approving.value = false
  }
}

function toolSummary(item: ToolItem): string {
  const result = resultOf({
    content: item.result,
  } as AssistantStep)
  if (!result) return ''
  if (result.error) return String(result.error).slice(0, 80)
  if (result.version) return `v${result.version}`
  if (result.run_id) return String(result.run_id)
  if (Array.isArray(result.versions)) return `${result.versions.length} ${t('versions')}`
  if (Array.isArray(result.runs)) return `${result.runs.length} ${t('runs')}`
  if (result.batch_id) return String(result.batch_id)
  if (result.status) return String(result.status)
  return ''
}

function runIdOf(item: ToolItem): string {
  const result = resultOf({ content: item.result } as AssistantStep)
  return result && typeof result.run_id === 'string' ? result.run_id : ''
}

function pretty(text: string): string {
  try {
    return JSON.stringify(JSON.parse(text || '{}'), null, 2)
  } catch {
    return text
  }
}

const scrollBox = ref<HTMLElement | null>(null)
// The transcript scrollbar stays out of the way: it is thin and only shows
// while the user is actually scrolling, then fades back to transparent.
const bodyScrolling = ref(false)
const scrollable = ref(false)
const thumbStyle = ref<{ height: string; transform: string }>({
  height: '0px',
  transform: 'translateY(0)',
})
let scrollIdleTimer: number | undefined
let bodyResize: ResizeObserver | undefined

// macOS overlay scrollbars ignore `::-webkit-scrollbar` width, so the native
// bar is hidden and this 2px thumb is drawn from the scroll position instead.
function syncScrollbar() {
  const box = scrollBox.value
  if (!box) {
    scrollable.value = false
    return
  }
  const view = box.clientHeight
  const total = box.scrollHeight
  const canScroll = total > view + 1
  scrollable.value = canScroll
  if (!canScroll) {
    thumbStyle.value = { height: '0px', transform: 'translateY(0)' }
    return
  }
  const height = Math.max(20, Math.round((view / total) * view))
  const maxTop = Math.max(0, view - height)
  const top = (box.scrollTop / Math.max(1, total - view)) * maxTop
  thumbStyle.value = { height: `${height}px`, transform: `translateY(${top}px)` }
}

function onBodyScroll() {
  const box = scrollBox.value
  if (box) {
    stickToBottom.value =
      box.scrollHeight - box.scrollTop - box.clientHeight < 48
  }
  syncScrollbar()
  bodyScrolling.value = true
  if (scrollIdleTimer) window.clearTimeout(scrollIdleTimer)
  scrollIdleTimer = window.setTimeout(() => {
    bodyScrolling.value = false
    scrollIdleTimer = undefined
  }, 700)
}

async function scrollToEnd() {
  await nextTick()
  const box = scrollBox.value
  if (box) box.scrollTop = box.scrollHeight
  stickToBottom.value = true
  syncScrollbar()
}

async function loadSessions() {
  if (!interactive.value) return
  try {
    const res = await agentSessionApi.list(scopeId.value)
    sessions.value = res.threads || []
    if (!sessions.value.length) {
      await newSession()
      return
    }
    const active = activeSessionId.value
    if (!active || !sessions.value.some((s) => s.thread_id === active)) {
      const stored = storedActive()
      const target = sessions.value.find((s) => s.thread_id === stored) || sessions.value[0]
      await selectSession(target.thread_id)
      return
    }
    persistActive()
  } catch {
    sessions.value = []
  }
}

function persistActive() {
  try {
    localStorage.setItem(`af.sessions.${scopeId.value}`, activeSessionId.value)
  } catch {
    // Storage unavailable; the choice lasts for this session.
  }
}

function storedActive(): string {
  try {
    return localStorage.getItem(`af.sessions.${scopeId.value}`) || ''
  } catch {
    return ''
  }
}

async function selectSession(id: string) {
  if (activeSessionId.value === id && state.value) return
  activeSessionId.value = id
  persistActive()
  state.value = null
  streamingText.value = ''
  streamingTurnId.value = ''
  streamingSeq.value = -1
  stickToBottom.value = true
  // The queue belongs to the session that was showing; it does not follow.
  queue.value = []
  task.value = null
  tasks.value = []
  await load()
}

async function onSessionChange(event: Event) {
  const value = (event.target as HTMLSelectElement).value
  if (value) await selectSession(value)
}

async function removeActiveSession() {
  if (!activeSessionId.value) return
  if (!window.confirm(t('Delete this session? The transcript cannot be recovered.'))) return
  try {
    await agentSessionApi.remove(activeSessionId.value)
    activeSessionId.value = ''
    state.value = null
    await loadSessions()
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not delete the session')
  }
}

async function newSession(): Promise<string> {
  const res = await agentSessionApi.create(
    scopeId.value,
    '',
    props.scope.kind === 'strategy' ? String(props.scope.strategyId || '') : '',
  )
  const session = res.session
  sessions.value = [session, ...sessions.value]
  await selectSession(session.thread_id)
  return session.thread_id
}

async function loadTask() {
  if (!activeSessionId.value) {
    tasks.value = []
    task.value = null
    return
  }
  try {
    const res = await agentRsiApi.tasks(activeSessionId.value)
    tasks.value = res.tasks || []
    const live = ['planning', 'running', 'paused', 'awaiting_approval']
    task.value = tasks.value.find((row) => live.includes(row.status)) || tasks.value[0] || null
  } catch {
    tasks.value = []
    task.value = null
  }
}

async function startTask(goal: string): Promise<void> {
  const id = activeSessionId.value || (await newSession())
  const picked = selectedModel.value
  const res = await agentRsiApi.createTask(id, {
    goal,
    model_key: picked?.model_key || '',
    model: picked?.model || '',
  })
  task.value = res.task
  await loadTask()
}

async function taskAction(action: 'pause' | 'resume' | 'cancel') {
  if (!task.value || taskBusy.value) return
  taskBusy.value = true
  error.value = ''
  try {
    await agentRsiApi.action(task.value.task_id, action)
    await loadTask()
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not update the task')
  } finally {
    taskBusy.value = false
  }
}

async function sendTaskGuidance() {
  const text = taskGuidance.value.trim()
  if (!task.value || !text || taskBusy.value) return
  taskBusy.value = true
  try {
    await agentRsiApi.guidance(task.value.task_id, text)
    taskGuidance.value = ''
    await loadTask()
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not send guidance')
  } finally {
    taskBusy.value = false
  }
}


async function loadCatalog() {
  try {
    const res = await agentSettingsApi.modelCatalog()
    catalog.value = res.models || []
  } catch {
    catalog.value = []
  }
  effort.value = localStorage.getItem(`af.effort.${scopeId.value}`) || ''
  const stored = localStorage.getItem(`af.model.${scopeId.value}`) || ''
  if (catalog.value.some((item) => item.value === stored)) {
    modelValue.value = stored
    modelPinned.value = true
  }
  ensureModelSelection()
}

// The agent's own profile decides the fallback: its model list entry, or the
// first model of the provider it points at. Only a choice the user made in
// the composer pins the selection.
function ensureModelSelection() {
  if (!catalog.value.length) {
    modelValue.value = ''
    return
  }
  if (modelPinned.value && catalog.value.some((item) => item.value === modelValue.value)) {
    return
  }
  const agentKey = state.value?.agent?.model_key || ''
  const agentModel = state.value?.agent?.model || ''
  const fallback =
    catalog.value.find(
      (item) => item.model_key === agentKey && item.model === agentModel,
    ) ||
    catalog.value.find((item) => item.model_key === agentKey) ||
    catalog.value[0]
  modelValue.value = fallback.value
}

watch(effort, (value) => {
  try {
    localStorage.setItem(`af.effort.${scopeId.value}`, value)
  } catch {
    // Storage unavailable; the choice lasts for this session.
  }
})

function pickEffort(level: string) {
  effort.value = level
  effortMenuOpen.value = false
}

function onModelPicked() {
  if (!modelValue.value) return
  modelPinned.value = true
  try {
    localStorage.setItem(`af.model.${scopeId.value}`, modelValue.value)
  } catch {
    // Storage unavailable; the choice lasts for this session.
  }
}

function pickModel(model: CatalogModel) {
  modelValue.value = model.value
  modelMenuOpen.value = false
  onModelPicked()
}

async function load(afterId = 0) {
  if (!interactive.value || !activeSessionId.value) {
    loading.value = false
    return
  }
  loading.value = true
  try {
    const res = await agentSessionApi.read(activeSessionId.value, afterId)
    const merged =
      afterId > 0 && state.value
        ? (() => {
            const known = new Set(state.value!.steps.map((step) => step.id))
            return {
              ...res,
              steps: [
                ...state.value!.steps,
                ...res.steps.filter((step) => !known.has(step.id)),
              ],
            }
          })()
        : res
    state.value = merged
    ensureModelSelection()
    const last = merged.steps[merged.steps.length - 1]
    const settled = Boolean(
      last && last.role === 'assistant' && last.kind === 'message' && last.content,
    )
    if (settled || !merged.active_turn || merged.pending_approval) {
      streamingText.value = ''
      streamingTurnId.value = ''
      streamingSeq.value = -1
    }
    error.value = ''
    await loadTask()
    if (stickToBottom.value) await scrollToEnd()
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not load the assistant')
  } finally {
    loading.value = false
  }
}

async function refresh() {
  if (!state.value?.thread) {
    await load()
    return
  }
  await load(lastId.value)
}

async function sendText(text: string): Promise<boolean> {
  if (!text || !configured.value) return false
  // Asking this tab's assistant to work means the canvas should follow what
  // it runs, even if a manual pick had paused the follow earlier.
  if (props.scope.kind === 'strategy') setAgentFollow(true)
  sending.value = true
  error.value = ''
  streamingText.value = ''
  streamingTurnId.value = ''
  streamingSeq.value = -1
  stickToBottom.value = true
  try {
    const id = activeSessionId.value || (await newSession())
    const picked = selectedModel.value
    await agentSessionApi.send(
      id,
      text,
      props.context,
      picked?.model_key || '',
      props.scope.kind === 'chart' ? props.interval : '',
      picked?.model || '',
      effort.value,
    )
    await loadSessions()
    await load()
    return true
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not start the assistant')
    return false
  } finally {
    sending.value = false
  }
}

/** Enter always accepts text: while a turn runs it queues behind it. */
function submit() {
  const text = prompt.value.trim()
  if (!text) return
  // Slash commands are handled here, not sent to the model.
  if (text.startsWith('/')) {
    prompt.value = ''
    void nextTick(resizeInput)
    void runCommand(text)
    return
  }
  if (busy.value) {
    queue.value.push({ id: ++queuedId, text })
    prompt.value = ''
    void nextTick(() => {
      resizeInput()
      void scrollToEnd()
    })
    return
  }
  prompt.value = ''
  void nextTick(resizeInput)
  void sendText(text).then((ok) => {
    if (!ok) prompt.value = text
  })
}

function submitTask() {
  const text = prompt.value.trim()
  if (!text || busy.value || runningCommand.value) return
  prompt.value = ''
  void nextTick(resizeInput)
  runningCommand.value = 'task'
  error.value = ''
  void startTask(text)
    .catch((e: any) => {
      error.value = e?.response?.data?.detail || t('Could not start the task')
    })
    .finally(() => {
      runningCommand.value = ''
    })
}

const COMMANDS = [
  { name: 'learn', hint: 'Distill this session into a reusable skill' },
  { name: 'task', hint: 'Start a long task with a plan' },
  { name: 'compact', hint: 'Fold the session into a summary' },
  { name: 'clear', hint: 'Delete the transcript and start over' },
]

async function runCommand(text: string) {
  const match = text.match(/^\/([a-z]+)\s*([\s\S]*)$/i)
  const command = (match?.[1] || '').toLowerCase()
  const argument = (match?.[2] || '').trim()
  if (!COMMANDS.some((item) => item.name === command)) {
    error.value = t('Unknown command: {name}', { name: `/${command}` })
    return
  }
  if (busy.value || runningCommand.value) {
    error.value = t('Stop the running turn first')
    return
  }
  if (!activeSessionId.value) {
    error.value = t('Send a message first')
    return
  }
  if (command === 'learn') {
    const focus = argument || 'the workflow we just went through in this session'
    const learnPrompt =
      '[/learn] Distil a reusable skill from this session. Call propose_skill with a ' +
      'lowercase-hyphen skill_key, a name, a one-sentence description, scope_kind, and ' +
      'a compact markdown body. Capture only procedures actually verified here; do not ' +
      'invent commands or paths. It is a proposal for an operator. Focus: ' + focus
    runningCommand.value = 'learn'
    error.value = ''
    try {
      const ok = await sendText(learnPrompt)
      if (!ok) error.value = t('Could not start the learning turn')
    } finally {
      runningCommand.value = ''
    }
    return
  }
  if (command === 'task') {
    if (!argument) {
      error.value = t('Describe the task after /task')
      return
    }
    runningCommand.value = 'task'
    error.value = ''
    try {
      await startTask(argument)
    } catch (e: any) {
      error.value = e?.response?.data?.detail || t('Could not start the task')
    } finally {
      runningCommand.value = ''
    }
    return
  }
  if (command === 'clear') {
    if (!window.confirm(t('Clear this session? The transcript cannot be recovered.'))) return
    runningCommand.value = 'clear'
    error.value = ''
    try {
      await agentSessionApi.clear(activeSessionId.value)
      queue.value = []
      streamingText.value = ''
      streamingTurnId.value = ''
      state.value = null
      await loadSessions()
      await load()
    } catch (e: any) {
      error.value = e?.response?.data?.detail || t('Could not clear the session')
    } finally {
      runningCommand.value = ''
    }
    return
  }
  runningCommand.value = 'compact'
  error.value = ''
  try {
    const res = await agentSessionApi.compact(activeSessionId.value)
    if (!res.compacted) error.value = res.reason || t('Nothing to compact')
    await load()
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not compact the session')
  } finally {
    runningCommand.value = ''
  }
}

// While the draft is a bare "/word", offer the commands that match.
const commandHints = computed(() => {
  const match = prompt.value.match(/^\/([a-z]*)$/i)
  if (!match) return []
  const prefix = match[1].toLowerCase()
  return COMMANDS.filter((item) => item.name.startsWith(prefix))
})

function useCommand(name: string) {
  prompt.value = `/${name}`
  void nextTick(() => {
    resizeInput()
    inputBox.value?.focus()
  })
}

function unqueue(id: number) {
  queue.value = queue.value.filter((item) => item.id !== id)
}

/** Interrupt the running turn and send this queued message right now. */
async function runQueuedNow(item: QueuedMessage) {
  if (interrupting.value || sending.value) return
  const index = queue.value.findIndex((entry) => entry.id === item.id)
  if (index < 0) return
  queue.value.splice(index, 1)
  interrupting.value = true
  // Block the automatic queue flush while the interrupt request is in flight.
  sending.value = true
  error.value = ''
  try {
    if (active.value) {
      try {
        await agentSessionApi.cancel(activeSessionId.value)
      } catch {
        // The turn may have finished between the render and the click.
      }
      streamingText.value = ''
      streamingTurnId.value = ''
      streamingSeq.value = -1
    }
    const ok = await sendText(item.text)
    if (!ok) queue.value.unshift(item)
  } catch (e: any) {
    queue.value.unshift(item)
    error.value = e?.response?.data?.detail || t('Could not run the queued message')
  } finally {
    interrupting.value = false
    sending.value = false
  }
}

// The queue drains when the running turn settles, whatever its outcome.
async function flushQueue() {
  if (flushing.value || sending.value || interrupting.value || active.value || !queue.value.length) return
  flushing.value = true
  try {
    while (queue.value.length && !sending.value && !active.value) {
      const next = queue.value.shift()!
      const ok = await sendText(next.text)
      if (!ok) {
        // Hand the text back rather than dropping it, and stop draining so a
        // failing request cannot spin.
        prompt.value = prompt.value ? `${next.text}\n${prompt.value}` : next.text
        void nextTick(resizeInput)
        break
      }
    }
  } finally {
    flushing.value = false
  }
}

async function cancel() {
  const turn = active.value
  if (!turn) return
  try {
    await agentSessionApi.cancel(activeSessionId.value)
    streamingText.value = ''
    streamingTurnId.value = ''
    await refresh()
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not cancel the assistant')
  }
}

function onKeydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.shiftKey) return
  event.preventDefault()
  submit()
}

const placeholder = computed(() => {
  if (props.scope.kind === 'draft' || props.seeding) return t('Describe the strategy you want…')
  return props.scope.kind === 'chart' ? t('Ask about this chart…') : t('Ask about this strategy…')
})

const intro = computed(() => {
  if (props.scope.kind === 'draft') {
    return t(
      'No strategy exists yet. Describe the idea — I will ask for what is missing (market, universe, interval, type, name) and create it once the definition is complete.',
    )
  }
  if (props.seeding) {
    return t(
      '{name} is still empty. Describe the idea and I will write the code, name the strategy and save the first version.',
      { name: props.name || t('This strategy') },
    )
  }
  return props.scope.kind === 'chart'
    ? t('This assistant only sees {name}. It can read bars, indicators and quotes for this chart.', {
        name: props.name || props.scope.symbol || '',
      })
    : t('This assistant only sees {name}. It can read versions, save a new one, run backtests and sweeps.', {
        name: props.name || props.scope.strategyId || '',
      })
})

const EXAMPLES = computed(() =>
  props.seeding || props.scope.kind === 'draft'
    ? [
        t('Build a 60-day momentum strategy, rebalance monthly and hold the strongest 5.'),
        t('Write a dual moving-average trend strategy and show me the code first.'),
        t('Give me a low-drawdown timing strategy and explain how it makes money.'),
      ]
    : props.scope.kind === 'chart'
    ? [
        t('What is the structure here? Where are the key support and resistance levels?'),
        t('What are MACD and the moving averages saying right now?'),
        t('What stands out about volatility and volume over the last 20 bars?'),
      ]
    : [
        t('How did the latest backtest do, and how does it compare with the previous version?'),
        t('Change the rebalance to monthly, then run a backtest.'),
        t('When does this strategy stop working? Give me the evidence.'),
      ],
)

function useExample(text: string) {
  prompt.value = text
  void nextTick(resizeInput)
}

const MAX_INPUT_HEIGHT = 180

function resizeInput() {
  const box = inputBox.value
  if (!box) return
  box.style.height = 'auto'
  box.style.height = `${Math.min(box.scrollHeight, MAX_INPUT_HEIGHT)}px`
}

watch(prompt, () => {
  void nextTick(resizeInput)
})

let unsubscribe: Array<() => void> = []
let timer: number | undefined

function scopeKey(scope: AssistantScope): string {
  if (scope.kind === 'strategy') return `strategy:${scope.strategyId || ''}`
  if (scope.kind === 'draft') return `draft:${scope.draftId || ''}`
  return `chart:${scope.market || ''}:${scope.symbol || ''}`
}

const scopeId = computed(() => scopeKey(props.scope))

const refreshSoon = debounce(() => {
  void loadSessions()
  void refresh()
  void loadTask()
}, 500)

// A chart tab can change instrument without remounting; the thread follows.
watch(scopeId, async () => {
  state.value = null
  error.value = ''
  prompt.value = ''
  streamingText.value = ''
  streamingTurnId.value = ''
  sessions.value = []
  activeSessionId.value = ''
  queue.value = []
  task.value = null
  tasks.value = []
  // Each project remembers its own model; the previous tab's choice is not
  // carried over when this one has no stored preference.
  modelValue.value = ''
  modelPinned.value = false
  await loadCatalog()
  await loadSessions()
  if (activeSessionId.value) await load()
})

watch(items, () => {
  void nextTick(syncScrollbar)
})

onMounted(async () => {
  // The drawer belongs to the tab: this component puts it there and takes it
  // away, so the shell does not have to know about assistants at all.
  await Promise.all([loadCatalog(), loadToolLabels()])
  const stored = storedActive()
  if (stored) activeSessionId.value = stored
  await loadSessions()
  if (activeSessionId.value) await load()
  bodyResize = new ResizeObserver(() => syncScrollbar())
  if (scrollBox.value) bodyResize.observe(scrollBox.value)
  // A brand-new strategy: put the cursor in the composer so the user can
  // describe the idea without hunting for the panel.
  if (props.seeding && !state.value?.steps?.length) {
    void nextTick(() => {
      resizeInput()
      inputBox.value?.focus()
    })
  }
  void nextTick(syncScrollbar)
  unsubscribe = [
    onRealtime('assistant', (event: any) => {
      if (String(event.scope || '') !== scopeId.value) return
      if (event.delta) {
        if (event.thread_id && event.thread_id !== threadId.value) return
        if (
          streamingTurnId.value &&
          event.turn_id &&
          String(event.turn_id) !== streamingTurnId.value
        ) {
          streamingText.value = ''
          streamingSeq.value = -1
        }
        streamingTurnId.value = String(event.turn_id || streamingTurnId.value || '')
        const seq = Number(event.seq ?? 0)
        if (seq !== streamingSeq.value) {
          streamingText.value = ''
          streamingSeq.value = seq
        }
        streamingText.value += String(event.delta)
        if (stickToBottom.value) void scrollToEnd()
        return
      }
      refreshSoon()
    }),
    onRealtime(
      'job',
      debounce((event: any) => {
        if (event.job_type !== 'agent_turn') return
        if (String(event.scope || '') !== scopeId.value) return
        void loadSessions()
        void refresh()
      }, 600),
    ),
  ]
})

watch(active, (turn) => {
  if (!turn) {
    streamingText.value = ''
    streamingTurnId.value = ''
    void flushQueue()
  }
  if (timer) {
    window.clearInterval(timer)
    timer = undefined
  }
  if (!turn) return
  timer = window.setInterval(() => {
    if (!realtimeConnected.value) void refresh()
  }, 4000)
})

onUnmounted(() => {
  for (const off of unsubscribe) off()
  unsubscribe = []
  if (timer) window.clearInterval(timer)
  if (scrollIdleTimer) window.clearTimeout(scrollIdleTimer)
  bodyResize?.disconnect()
  if (drawer.chatTitle === drawerTitle.value) drawer.clearChat()
})

defineExpose({ refresh })
</script>

<template>
  <Teleport to="#af-drawer-chat">
  <aside class="assistant-panel">
    <div v-if="!interactive" class="ap-empty">
      <p class="sub">{{ t('Open a tab first — the assistant lives in the tab.') }}</p>
    </div>

    <div v-else-if="!configured" class="ap-empty">
      <h4>{{ t('This model has no API key') }}</h4>
      <p class="sub">
        {{ t('Pick another model in the composer, or set the credential variable it names in Settings → Assistant.') }}
      </p>
      <select
        v-if="catalog.length"
        v-model="modelValue"
        class="ap-model-select"
        @change="onModelPicked"
      >
        <optgroup v-for="group in catalogGroups" :key="group.provider" :label="group.label">
          <option v-for="model in group.models" :key="model.value" :value="model.value">
            {{ model.short_label || model.label }}
          </option>
        </optgroup>
      </select>
    </div>

    <template v-else>
    <div class="ap-sessions">
      <select
        class="ap-session-select"
        :value="activeSessionId"
        :aria-label="t('Sessions')"
        @change="onSessionChange"
      >
        <option v-for="session in sessions" :key="session.thread_id" :value="session.thread_id">
          {{ session.title || t('New session') }}
        </option>
      </select>
      <button class="ap-session-btn" :title="t('New session')" :aria-label="t('New session')" @click="newSession()">+</button>
      <button
        class="ap-session-btn"
        :title="t('Delete session')"
        :aria-label="t('Delete session')"
        @click="removeActiveSession"
      >×</button>
    </div>
    <div v-if="task" class="ap-task">
      <div class="ap-task-head">
        <span class="ap-task-title">{{ task.title || task.goal }}</span>
        <span class="ap-task-status">
          {{ taskStatusLabel(task.status) }} · {{ task.step_index }}/{{ task.plan?.length || 0 }}
        </span>
        <span class="ap-spacer"></span>
        <button
          v-if="task.status === 'running' || task.status === 'planning'"
          class="ap-task-btn"
          :disabled="taskBusy"
          @click="taskAction('pause')"
        >{{ t('Pause') }}</button>
        <button
          v-if="task.status === 'paused' || task.status === 'failed'"
          class="ap-task-btn"
          :disabled="taskBusy"
          @click="taskAction('resume')"
        >{{ t('Resume') }}</button>
        <button
          v-if="!taskTerminal"
          class="ap-task-btn"
          :disabled="taskBusy"
          @click="taskAction('cancel')"
        >{{ t('Cancel') }}</button>
      </div>
      <details class="ap-task-plan">
        <summary>{{ t('Plan') }} · {{ task.steps.length }} {{ t('steps') }}</summary>
        <div
          v-for="step in task.steps"
          :key="step.id"
          class="ap-task-step"
          :class="step.status"
        >
          <span class="ap-task-dot" aria-hidden="true"></span>
          <span class="ap-task-step-title">{{ step.step_index + 1 }}. {{ step.title }}</span>
          <span class="ap-task-step-status">{{ step.status }}</span>
        </div>
      </details>
      <div v-if="task.last_error" class="ap-task-error">{{ task.last_error }}</div>
      <div
        v-if="task.status === 'running' || task.status === 'planning' || task.status === 'awaiting_approval'"
        class="ap-task-guidance"
      >
        <input
          v-model="taskGuidance"
          class="ap-task-input"
          :placeholder="t('Guidance for the next step…')"
          @keydown.enter="sendTaskGuidance"
        />
      </div>
    </div>
    <div class="ap-body-wrap">
      <div
        ref="scrollBox"
        class="ap-body"
        @scroll.passive="onBodyScroll"
      >
      <div class="ap-flow">
      <div v-if="!items.length && !loading" class="ap-intro">
        <p class="sub">
          {{ intro }}
        </p>
        <button v-for="example in EXAMPLES" :key="example" class="ap-example" @click="useExample(example)">
          {{ example }}
        </button>
      </div>

      <template v-for="item in items" :key="item.id">
        <div v-if="item.type === 'user'" class="ap-msg user">{{ item.text }}</div>
        <div
          v-else-if="item.type === 'assistant'"
          class="ap-msg assistant md"
          v-html="renderMarkdown(item.text)"
        ></div>
        <div v-else-if="item.type === 'error'" class="ap-msg error">{{ item.text }}</div>
        <details v-else-if="item.type === 'compaction'" class="ap-compaction">
          <summary>
            <span class="ap-compaction-ico" aria-hidden="true">⤓</span>
            <span class="ap-run-label">{{ t('Context compacted') }}</span>
            <span class="ap-run-meta">
              {{ t('{n} messages → summary', { n: item.messages }) }}
            </span>
            <span class="ap-run-chevron" aria-hidden="true">›</span>
          </summary>
          <div class="ap-compaction-body">{{ item.text }}</div>
        </details>
        <details v-else class="ap-run" :class="{ failed: item.failed > 0 }">
          <summary>
            <span class="ap-run-dot" aria-hidden="true"></span>
            <span class="ap-run-label">{{ t('Execution') }}</span>
            <span class="ap-run-meta">{{ stepCount(item.tools.length) }}</span>
            <span class="ap-run-names">
              {{ item.tools.map((tool) => labelForTool(tool.name)).join(' · ') }}
            </span>
            <span v-if="item.failed" class="ap-run-fail">
              {{ t('{n} failed', { n: item.failed }) }}
            </span>
            <span class="ap-run-chevron" aria-hidden="true">›</span>
          </summary>
          <div class="ap-run-body">
            <div v-for="(thought, thoughtIndex) in item.thoughts" :key="thoughtIndex" class="ap-thought">
              {{ thought }}
            </div>
            <details
              v-for="tool in item.tools"
              :key="tool.id"
              class="ap-tool"
              :class="{ failed: !tool.ok }"
            >
              <summary>
                <span class="ap-tool-dot" aria-hidden="true"></span>
                <span class="ap-tool-name">{{ labelForTool(tool.name) }}</span>
                <span v-if="toolSummary(tool)" class="ap-tool-sum">{{ toolSummary(tool) }}</span>
                <button
                  v-if="runIdOf(tool)"
                  class="ap-link"
                  @click.prevent.stop="emit('open-run', runIdOf(tool))"
                >{{ t('Open') }}</button>
              </summary>
              <div class="ap-tool-body">
                <div class="ap-tool-label">{{ t('Arguments') }}</div>
                <pre>{{ pretty(tool.args) }}</pre>
                <div class="ap-tool-label">{{ t('Result') }}</div>
                <pre>{{ pretty(tool.result) }}</pre>
              </div>
            </details>
          </div>
        </details>
        <div v-if="item.type === 'assistant' && item.artifacts?.length" class="ap-artifacts">
          <button
            v-for="artifact in item.artifacts"
            :key="artifact.kind + artifact.id"
            class="ap-artifact"
            :title="artifact.id"
            @click="emit('open-artifact', artifact)"
          >
            <span class="ap-artifact-kind">{{ artifact.kind === 'run' ? t('Backtest') : t('Sweeps') }}</span>
            <span class="ap-artifact-label">{{ artifact.label }}</span>
            <span class="ap-artifact-go">›</span>
          </button>
        </div>
      </template>

      <div
        v-if="streamingText"
        class="ap-msg assistant md"
        v-html="renderMarkdown(streamingText)"
      ></div>

      <div v-if="pendingApproval" class="ap-approval">
        <div class="ap-approval-head">{{ t('Approval required') }}</div>
        <p class="sub">{{ t('This agent wants to run write actions. Review them before continuing.') }}</p>
        <div
          v-for="call in pendingApproval.tool_calls || []"
          :key="call.id"
          class="ap-approval-call"
        >
          <span class="ap-approval-name">{{ labelForTool(call.name) }}</span>
          <pre>{{ approvalArgs(call) }}</pre>
        </div>
        <div class="ap-approval-actions">
          <button class="btn btn-xs" :disabled="approving" @click="decideApproval(false)">
            {{ t('Deny') }}
          </button>
          <button
            class="btn btn-xs btn-primary"
            :disabled="approving"
            @click="decideApproval(true)"
          >
            {{ t('Approve') }}
          </button>
        </div>
      </div>

      <div v-if="busy && !pendingApproval" class="ap-thinking">
        <span class="ap-pulse" aria-hidden="true"></span>
        {{ active ? t('Working…') : t('Sending…') }}
      </div>

      <div v-if="runningCommand" class="ap-thinking">
        <span class="ap-pulse" aria-hidden="true"></span>
        {{ runningCommand === 'clear' ? t('Clearing…') : t('Compacting…') }}
      </div>

      <div v-if="interrupting" class="ap-thinking">
        <span class="ap-pulse" aria-hidden="true"></span>
        {{ t('Interrupting…') }}
      </div>

      <!-- Typed while a turn runs: sits in the transcript where it will land. -->
      <div v-for="item in queue" :key="item.id" class="ap-queued">
        <span class="ap-queued-badge">{{ t('Queued') }}</span>
        <span class="ap-queued-text">{{ item.text }}</span>
        <button
          class="ap-queued-run"
          :disabled="interrupting || sending"
          :title="t('Run now')"
          @click="runQueuedNow(item)"
        >{{ t('Run now') }}</button>
        <button
          class="ap-queued-x"
          :title="t('Remove')"
          :aria-label="t('Remove')"
          @click="unqueue(item.id)"
        >×</button>
      </div>
      </div>
      </div>
      <div
        v-show="scrollable"
        class="ap-scroll"
        :class="{ visible: bodyScrolling }"
        aria-hidden="true"
      >
        <div class="ap-scroll-thumb" :style="thumbStyle"></div>
      </div>
    </div>
    </template>

    <div v-if="configured" class="ap-composer">
      <div v-if="commandHints.length" class="ap-commands">
        <button
          v-for="item in commandHints"
          :key="item.name"
          class="ap-command"
          @mousedown.prevent="useCommand(item.name)"
        >
          <code>/{{ item.name }}</code>
          <span>{{ t(item.hint) }}</span>
        </button>
      </div>
      <textarea
        ref="inputBox"
        v-model="prompt"
        class="ap-input"
        rows="1"
        :placeholder="placeholder"
        @input="resizeInput"
        @keydown="onKeydown"
      ></textarea>
      <div class="ap-actions">
        <span v-if="error" class="ap-error" :title="error">{{ error }}</span>
        <div v-if="state" class="ap-context">
          <button
            class="ap-context-trigger"
            :title="t('Context usage')"
            @click="contextOpen = !contextOpen"
          >
            <span class="ap-context-size">
              {{ contextUsedLabel }} / {{ contextWindowLabel }}
            </span>
            <svg class="ap-ring" viewBox="0 0 24 24" aria-hidden="true">
              <circle class="ap-ring-track" cx="12" cy="12" :r="RING_RADIUS" />
              <circle
                class="ap-ring-value"
                cx="12"
                cy="12"
                :r="RING_RADIUS"
                :stroke="ringColor"
                :stroke-dasharray="RING_CIRCUMFERENCE"
                :stroke-dashoffset="ringOffset"
              />
            </svg>
          </button>
          <div v-if="contextOpen" class="ap-context-pop">
            <div class="ap-context-pop-head">
              <strong>{{ t('Context') }}</strong>
              <button class="ap-link" :aria-label="t('Close')" @click="contextOpen = false">
                ×
              </button>
            </div>
            <div class="ap-context-grid">
              <span>{{ t('Model') }}</span>
              <span>{{ activeModelLabel }}</span>
              <span>{{ t('Context window') }}</span>
              <span>{{ contextWindowLabel }}</span>
              <span>{{ t('Used') }}</span>
              <span>{{ contextUsedLabel }} ({{ contextPercent }}%)</span>
              <span>{{ t('Remaining') }}</span>
              <span>{{ compactTokens(contextRemaining) }}</span>
              <span>{{ t('Max output') }}</span>
              <span>{{ compactTokens(activeMaxOutput) }}</span>
              <span>{{ t('Session tokens') }}</span>
              <span>{{ compactTokens(context?.session_tokens) }}</span>
              <span>{{ t('Session cost') }}</span>
              <span>${{ Number(context?.session_cost_usd || 0).toFixed(4) }}</span>
              <span>{{ t('Turns') }}</span>
              <span>{{ context?.turns || 0 }}</span>
            </div>
          </div>
        </div>
        <span class="ap-spacer"></span>
        <div v-if="catalog.length" class="ap-model-picker">
          <button
            type="button"
            class="ap-model-trigger"
            :title="selectedModel?.model || t('Model')"
            :aria-expanded="modelMenuOpen"
            @click="modelMenuOpen = !modelMenuOpen"
            @keydown.esc="modelMenuOpen = false"
          >
            <span class="ap-model-trigger-name">
              {{ selectedModel?.short_label || selectedModel?.model || t('Model') }}
            </span>
            <svg class="ap-model-caret" viewBox="0 0 10 6" aria-hidden="true">
              <path d="M1 1.2 5 5l4-3.8" />
            </svg>
          </button>
          <div v-if="modelMenuOpen" class="ap-model-backdrop" @click="modelMenuOpen = false"></div>
          <div v-if="modelMenuOpen" class="ap-model-menu" role="listbox">
            <div v-for="group in catalogGroups" :key="group.provider" class="ap-model-group">
              <div class="ap-model-group-label">{{ group.label }}</div>
              <button
                v-for="model in group.models"
                :key="model.value"
                type="button"
                role="option"
                class="ap-model-option"
                :class="{ active: model.value === modelValue }"
                :aria-selected="model.value === modelValue"
                @click="pickModel(model)"
              >
                <span class="ap-model-option-name">{{ model.short_label || model.label }}</span>
                <span class="ap-model-option-provider">{{ group.label }}</span>
              </button>
            </div>
          </div>
        </div>
        <div class="ap-effort-picker">
          <button
            type="button"
            class="ap-effort-trigger"
            :class="{ set: Boolean(effort) }"
            :title="t('Reasoning effort')"
            :aria-expanded="effortMenuOpen"
            @click="effortMenuOpen = !effortMenuOpen"
            @keydown.esc="effortMenuOpen = false"
          >
            {{ effortLabel }}
          </button>
          <div v-if="effortMenuOpen" class="ap-model-backdrop" @click="effortMenuOpen = false"></div>
          <div v-if="effortMenuOpen" class="ap-effort-menu" role="listbox">
            <button
              v-for="option in EFFORTS"
              :key="option.value || 'auto'"
              type="button"
              role="option"
              class="ap-model-option"
              :class="{ active: option.value === effort }"
              :aria-selected="option.value === effort"
              @click="pickEffort(option.value)"
            >
              <span class="ap-model-option-name">{{ option.label }}</span>
            </button>
          </div>
        </div>
        <button
          v-if="!busy && prompt.trim() && !runningCommand"
          class="ap-task-start"
          :title="t('Run this as a long task')"
          @click="submitTask"
        >{{ t('Task') }}</button>
        <button
          v-if="active"
          class="ap-icon-btn ap-stop"
          :title="t('Stop')"
          :aria-label="t('Stop')"
          @click="cancel"
        >
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <rect x="4.5" y="4.5" width="7" height="7" rx="1.2" />
          </svg>
        </button>
        <button
          v-else
          class="ap-icon-btn ap-send"
          :disabled="!prompt.trim() || Boolean(runningCommand)"
          :title="t('Send')"
          :aria-label="t('Send')"
          @click="submit"
        >
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M8 2.4 13.2 12.2a.5.5 0 0 1-.6.7L8 11.2l-4.6 1.7a.5.5 0 0 1-.6-.7z" />
          </svg>
        </button>
      </div>
    </div>
  </aside>
  </Teleport>
</template>

<style scoped>
/* It lives in the shell's drawer: fill it, and cancel the body's padding so
   the transcript scrolls edge to edge. */
.assistant-panel {
  display: flex;
  flex-direction: column;
  width: calc(100% + 20px);
  height: calc(100% + 20px);
  margin: -10px;
  background: var(--card);
  overflow: hidden;
}
.ap-model {
  font-size: 10.5px;
  color: var(--text2);
  background: var(--hover);
  border-radius: 4px;
  padding: 1px 5px;
  max-width: 130px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ap-spacer { flex: 1 1 0; min-width: 0; }
.ap-task-start {
  flex: none;
  border: 1px solid var(--border);
  border-radius: 5px;
  background: transparent;
  color: var(--text2);
  font-size: 10px;
  padding: 3px 6px;
  cursor: pointer;
}
.ap-task-start:hover { background: var(--hover); color: var(--text); }
.ap-icon-btn {
  flex: none;
  width: 26px;
  height: 26px;
  display: grid;
  place-items: center;
  padding: 0;
  border: 1px solid var(--primary);
  border-radius: 50%;
  background: var(--primary);
  color: #fff;
  cursor: pointer;
}
.ap-icon-btn svg { width: 14px; height: 14px; fill: currentColor; }
.ap-icon-btn:hover { filter: brightness(1.06); }
.ap-icon-btn:disabled {
  border-color: var(--border);
  background: var(--hover);
  color: var(--text2);
  cursor: default;
  filter: none;
}
.ap-stop { border-color: var(--text); background: var(--text); }
/* A message typed while a turn runs. Small grey text on a grey chip: it is
   a note about what comes next, not a message in the conversation yet. */
.ap-queued {
  align-self: flex-end;
  max-width: 90%;
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 4px 8px;
  border: none;
  border-radius: 6px;
  background: var(--bg);
  color: var(--text2);
  font-size: 11px;
  line-height: 1.45;
}
.ap-queued-badge {
  flex: none;
  margin-top: 1px;
  padding: 0;
  background: transparent;
  color: var(--text2);
  opacity: 0.7;
  font-size: 9px;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}
.ap-queued-text {
  min-width: 0;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.ap-queued-run {
  flex: none;
  border: 1px solid var(--border);
  border-radius: 5px;
  background: var(--card);
  color: var(--text);
  font-size: 10px;
  line-height: 1;
  padding: 3px 6px;
  cursor: pointer;
}
.ap-queued-run:hover { background: var(--hover); }
.ap-queued-run:disabled { opacity: 0.5; cursor: default; }
.ap-task {
  border-bottom: 1px solid var(--border);
  background: var(--card);
  padding: 6px 10px;
  font-size: 11px;
}
.ap-task-head { display: flex; align-items: center; gap: 6px; min-width: 0; }
.ap-task-title {
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 45%;
}
.ap-task-status { color: var(--text2); white-space: nowrap; }
.ap-task-btn {
  flex: none;
  border: 1px solid var(--border);
  border-radius: 5px;
  background: transparent;
  color: var(--text2);
  font-size: 10px;
  padding: 2px 6px;
  cursor: pointer;
}
.ap-task-btn:hover { background: var(--hover); color: var(--text); }
.ap-task-btn:disabled { opacity: 0.5; cursor: default; }
.ap-task-plan { margin-top: 4px; color: var(--text2); }
.ap-task-plan > summary { cursor: pointer; font-size: 10.5px; }
.ap-task-step { display: flex; align-items: center; gap: 5px; padding: 1px 0; font-size: 10.5px; }
.ap-task-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--border); flex: none; }
.ap-task-step.completed .ap-task-dot { background: #2f855a; }
.ap-task-step.running .ap-task-dot { background: var(--primary); }
.ap-task-step.failed .ap-task-dot { background: #b03a37; }
.ap-task-step-title { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ap-task-step-status { margin-left: auto; opacity: 0.7; }
.ap-task-guidance { margin-top: 4px; }
.ap-task-error { margin-top: 3px; color: #b03a37; font-size: 10.5px; }
.ap-task-input {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid var(--border);
  border-radius: 5px;
  background: var(--bg);
  color: var(--text);
  font: inherit;
  font-size: 10.5px;
  padding: 3px 6px;
}
.ap-sessions {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px 10px;
  border-bottom: 1px solid var(--border);
  background: var(--card);
}
.ap-session-select {
  flex: 1 1 auto;
  min-width: 0;
  border: none;
  background: transparent;
  color: var(--text2);
  font: inherit;
  font-size: 11px;
  padding: 2px 4px;
  cursor: pointer;
}
.ap-session-select:focus { outline: none; color: var(--text); }
.ap-session-btn {
  flex: none;
  width: 22px;
  height: 22px;
  display: grid;
  place-items: center;
  padding: 0;
  border: 1px solid var(--border);
  border-radius: 5px;
  background: transparent;
  color: var(--text2);
  font-size: 13px;
  line-height: 1;
  cursor: pointer;
}
.ap-session-btn:hover { background: var(--hover); color: var(--text); }
.ap-queued-x {
  flex: none;
  border: none;
  background: transparent;
  color: var(--text2);
  font-size: 11px;
  line-height: 1;
  padding: 0 2px;
  cursor: pointer;
}
.ap-queued-x:hover { color: #b03a37; }
.ap-model-select {
  max-width: 140px;
  border: 1px solid var(--border);
  border-radius: 5px;
  background: var(--bg);
  color: var(--text2);
  font-size: 10.5px;
  padding: 1px 3px;
}
.ap-body-wrap {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
}
.ap-body {
  flex: 1;
  overflow-y: auto;
  overflow-x: hidden;
  padding: 20px 24px 24px;
  min-height: 0;
  scrollbar-width: none;
}
.ap-body::-webkit-scrollbar {
  display: none;
}
.ap-scroll {
  position: absolute;
  top: 2px;
  right: 2px;
  bottom: 2px;
  width: 2px;
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.16s ease;
}
.ap-scroll.visible {
  opacity: 1;
}
.ap-scroll-thumb {
  width: 2px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text2) 32%, transparent);
}
/* The transcript is a flex column; without this every bubble is allowed to
   shrink when the list is long and collapsed tool groups collapse to a line. */
.ap-flow {
  width: 100%;
  max-width: 768px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
/* The column is a flex stack; without this every bubble is allowed to shrink
   when the list is long and collapsed tool groups collapse to a line. */
.ap-flow > * { flex: none; min-width: 0; max-width: 100%; }
.ap-intro { display: flex; flex-direction: column; gap: 6px; }
.ap-example {
  text-align: left;
  border: none;
  background: var(--hover);
  color: var(--text);
  font-size: 11.5px;
  line-height: 1.45;
  padding: 7px 10px;
  border-radius: 10px;
  cursor: pointer;
}
.ap-example:hover { background: color-mix(in srgb, var(--hover) 55%, var(--border)); }
.ap-msg {
  font-size: 12.5px;
  line-height: 1.62;
  padding: 0;
  border-radius: 0;
  white-space: pre-wrap;
  word-break: break-word;
}
/* The user speaks in a bubble; the assistant answers on the page itself. */
.ap-msg.user {
  background: var(--hover);
  align-self: flex-end;
  max-width: 85%;
  padding: 7px 11px;
  border-radius: 14px;
}
.ap-msg.assistant { background: transparent; max-width: 100%; }
.ap-msg.error {
  background: color-mix(in srgb, #d9534f 10%, transparent);
  color: #b03a37;
  padding: 7px 11px;
  border-radius: 10px;
}
.ap-msg.md { white-space: normal; }
/* The markdown is injected with v-html, so its elements carry no scope
   attribute and every rule below has to reach through :deep(). */
.ap-msg.md :deep(p) { margin: 0 0 6px; }
.ap-msg.md :deep(p:last-child) { margin-bottom: 0; }
.ap-msg.md :deep(h3),
.ap-msg.md :deep(h4),
.ap-msg.md :deep(h5),
.ap-msg.md :deep(h6) {
  margin: 9px 0 4px;
  font-size: 12.5px;
  line-height: 1.35;
}
.ap-msg.md :deep(ul), .ap-msg.md :deep(ol) { margin: 4px 0 6px; padding-left: 18px; }
.ap-msg.md :deep(li) { margin: 2px 0; }
.ap-msg.md :deep(blockquote) {
  margin: 5px 0;
  padding: 2px 8px;
  border-left: 2px solid var(--border);
  color: var(--text2);
}
.ap-msg.md :deep(code) {
  font-family: var(--mono);
  font-size: 10.5px;
  background: rgba(0, 0, 0, 0.06);
  padding: 1px 4px;
  border-radius: 4px;
}
.ap-msg.md :deep(pre) {
  margin: 6px 0;
  padding: 8px 10px;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow-x: auto;
  max-width: 100%;
}
.ap-msg.md :deep(pre code) {
  background: none;
  padding: 0;
  font-size: 10.5px;
  white-space: pre;
}
.ap-msg.md :deep(a) { color: var(--primary); }
.ap-msg.md :deep(hr) { border: none; border-top: 1px solid var(--border); margin: 8px 0; }

.ap-context {
  position: relative;
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 0 1 auto;
  min-width: 0;
  color: var(--text2);
  font-size: 10px;
}
.ap-context-trigger {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: inherit;
  font: inherit;
  padding: 2px 4px;
  min-width: 0;
  flex: 0 1 auto;
  cursor: pointer;
}
.ap-context-trigger:hover { background: var(--hover); color: var(--text); }
.ap-ring { width: 15px; height: 15px; transform: rotate(-90deg); flex: none; }
.ap-ring-track { fill: none; stroke: var(--border); stroke-width: 2.5; }
.ap-ring-value {
  fill: none;
  stroke-width: 2.5;
  stroke-linecap: round;
  transition: stroke-dashoffset 0.25s ease;
}
.ap-context-size {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ap-context-usage {
  white-space: nowrap;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ap-context-pop {
  position: absolute;
  left: 0;
  bottom: calc(100% + 6px);
  width: 270px;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 8px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.14);
  padding: 9px 10px;
  z-index: 20;
}
.ap-context-pop-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
  font-size: 11.5px;
  color: var(--text);
}
.ap-context-grid {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 3px 10px;
  font-size: 10.5px;
}
.ap-context-grid span:nth-child(odd) { color: var(--text2); }
.ap-context-grid span:nth-child(even) {
  color: var(--text);
  text-align: right;
  overflow-wrap: anywhere;
}
.ap-approval {
  border: 1px solid #f59e0b;
  background: #fffbeb;
  border-radius: 8px;
  padding: 10px;
  font-size: 11.5px;
}
.ap-approval-head { font-weight: 600; color: #92400e; }
.ap-approval-call { margin-top: 7px; }
.ap-approval-name { font-weight: 600; color: var(--text); }
.ap-approval-call pre {
  margin: 2px 0 0;
  max-height: 140px;
  overflow: auto;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 4px;
  padding: 5px 7px;
  font-family: var(--mono);
  font-size: 10px;
  white-space: pre-wrap;
}
.ap-approval-actions { display: flex; justify-content: flex-end; gap: 6px; margin-top: 9px; }
.ap-run {
  border: none;
  background: transparent;
  font-size: 11.5px;
  overflow: visible;
}
/* A `/compact` happened here: the steps above stay on screen but are no
   longer replayed to the model. */
.ap-compaction {
  border: 1px dashed var(--border);
  border-radius: 7px;
  background: transparent;
  font-size: 11px;
  overflow: hidden;
}
.ap-compaction > summary {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 8px;
  cursor: pointer;
  list-style: none;
  color: var(--text2);
  min-width: 0;
}
.ap-compaction > summary::-webkit-details-marker { display: none; }
.ap-compaction-ico { color: var(--primary); flex: none; }
.ap-compaction .ap-run-meta {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ap-compaction[open] .ap-run-chevron { transform: rotate(90deg); }
.ap-compaction-body {
  padding: 0 8px 8px;
  max-height: 220px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  line-height: 1.45;
  color: var(--text2);
  border-top: 1px dashed var(--border);
  padding-top: 6px;
  margin-top: 2px;
}.ap-run > summary {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 2px 0;
  cursor: pointer;
  list-style: none;
  color: var(--text2);
  min-width: 0;
}
.ap-run > summary::-webkit-details-marker { display: none; }
.ap-run-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--text2); flex: none; }
.ap-run.failed .ap-run-dot { background: #d9534f; }
.ap-run.failed .ap-run-label { color: #b03a37; }
.ap-run-label { color: var(--text2); font-weight: 500; }
.ap-run-meta { color: var(--text2); white-space: nowrap; }
.ap-run-names {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text2);
}
.ap-run-fail { color: #b03a37; white-space: nowrap; flex: none; }
.ap-run-chevron { color: var(--text2); transition: transform 0.15s; }
.ap-run[open] .ap-run-chevron { transform: rotate(90deg); }
.ap-run-body {
  margin: 4px 0 2px 2px;
  padding-left: 10px;
  border-left: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.ap-thought {
  font-size: 10.5px;
  line-height: 1.45;
  color: var(--text2);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 140px;
  overflow: auto;
  border-left: 2px solid var(--border);
  padding-left: 7px;
}
.ap-run-body .ap-tool { background: transparent; }
.ap-tool {
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 11.5px;
  background: var(--bg);
}
.ap-tool summary {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 7px;
  cursor: pointer;
  list-style: none;
  color: var(--text2);
  min-width: 0;
}
.ap-tool summary::-webkit-details-marker { display: none; }
.ap-tool-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--primary); flex: none; }
.ap-tool.failed .ap-tool-dot { background: #d9534f; }
.ap-tool-name { color: var(--text); font-weight: 600; flex: none; }
.ap-tool-sum {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text2);
}
.ap-link {
  border: none;
  background: transparent;
  color: var(--primary);
  font-size: 11px;
  cursor: pointer;
  padding: 0 2px;
}
.ap-tool-body { padding: 0 7px 7px; }
.ap-tool-label { color: var(--text2); font-size: 10.5px; margin: 4px 0 2px; }
.ap-tool-body pre {
  margin: 0;
  max-height: 180px;
  overflow: auto;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 5px;
  padding: 6px;
  font-size: 10.5px;
  line-height: 1.45;
  white-space: pre-wrap;
  word-break: break-word;
}
.ap-thinking { display: flex; align-items: center; gap: 6px; color: var(--text2); font-size: 11.5px; }
.ap-pulse {
  width: 6px; height: 6px; border-radius: 50%; background: var(--primary);
  animation: ap-blink 1s ease-in-out infinite;
}
@keyframes ap-blink { 0%, 100% { opacity: 0.25; } 50% { opacity: 1; } }
.ap-empty { padding: 16px; display: flex; flex-direction: column; gap: 6px; }
.ap-empty h4 { margin: 0; font-size: 13px; color: var(--text); }
/* The textarea and the action row are one block: the input has no fill or
   border of its own, so the model picker and Send sit on the same background
   the user types on. */
.ap-composer {
  width: calc(100% - 48px);
  max-width: 768px;
  margin: 0 auto 12px;
  padding: 6px 8px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
  display: flex;
  flex-direction: column;
  gap: 2px;
  transition: border-color 0.15s;
}
.ap-composer:focus-within { border-color: color-mix(in srgb, var(--primary) 45%, var(--border)); }
.ap-input {
  width: 100%;
  min-height: 34px;
  max-height: 180px;
  resize: none;
  overflow-y: auto;
  line-height: 1.45;
  border: none;
  border-radius: 0;
  background: transparent;
  color: var(--text);
  font: inherit;
  font-size: 12px;
  padding: 4px 2px;
  box-sizing: border-box;
}
.ap-input:focus { outline: none; }
.ap-input::placeholder { color: var(--text2); }
/* Slash-command suggestions, shown only while the draft is a bare "/word". */
.ap-commands {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: 2px 0 4px;
}
.ap-command {
  display: flex;
  align-items: baseline;
  gap: 8px;
  width: 100%;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--text2);
  font: inherit;
  font-size: 11px;
  text-align: left;
  padding: 3px 4px;
  cursor: pointer;
}
.ap-command:hover { background: var(--hover); color: var(--text); }
.ap-command code {
  font-family: var(--mono);
  font-size: 10.5px;
  color: var(--text);
}
.ap-command span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* One row: context on the left, model and Send pinned right. It never wraps —
   a narrow drawer ellipsizes the usage text instead of stacking the row. */
.ap-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: nowrap;
  min-width: 0;
}
/* In the composer the model is plain text with a dropdown arrow: the row is
   already one white block, a boxed control would cut it up again. Closed it
   shows only the model id; the open list groups by provider. */
.ap-effort-picker { position: relative; flex: none; }
.ap-effort-trigger {
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--text2);
  font: inherit;
  font-size: 10.5px;
  padding: 2px 4px;
  cursor: pointer;
}
.ap-effort-trigger:hover { background: var(--hover); color: var(--text); }
.ap-effort-trigger.set { background: var(--hover); color: var(--text); }
.ap-effort-menu {
  position: absolute;
  right: 0;
  bottom: calc(100% + 6px);
  z-index: 41;
  min-width: 96px;
  padding: 4px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.18);
}
.ap-model-picker {
  position: relative;
  flex: 0 1 auto;
  min-width: 0;
  max-width: 46%;
}
.ap-model-trigger {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 100%;
  min-width: 0;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--text);
  font: inherit;
  font-size: 10.5px;
  padding: 2px 2px 2px 4px;
  cursor: pointer;
}
.ap-model-trigger:hover { background: var(--hover); }
.ap-model-trigger-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ap-model-caret {
  width: 8px;
  height: 5px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.4;
  stroke-linecap: round;
  stroke-linejoin: round;
  opacity: 0.6;
}
.ap-model-backdrop {
  position: fixed;
  inset: 0;
  z-index: 40;
}
.ap-model-menu {
  position: absolute;
  right: 0;
  bottom: calc(100% + 6px);
  z-index: 41;
  width: min(280px, 82vw);
  max-height: 320px;
  overflow-y: auto;
  padding: 4px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.18);
}
.ap-model-group + .ap-model-group { margin-top: 4px; }
.ap-model-group-label {
  padding: 3px 6px;
  color: var(--text2);
  font-size: 9.5px;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}
.ap-model-option {
  display: flex;
  align-items: baseline;
  gap: 8px;
  width: 100%;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--text);
  font: inherit;
  font-size: 11px;
  text-align: left;
  padding: 4px 6px;
  cursor: pointer;
}
.ap-model-option:hover { background: var(--hover); }
.ap-model-option.active { background: var(--hover); }
.ap-model-option-name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ap-model-option-provider {
  flex: none;
  color: var(--text2);
  font-size: 9.5px;
  opacity: 0.85;
}
.ap-error {
  color: #b03a37;
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
  flex: 0 1 auto;
  max-width: 220px;
}
.ap-artifacts { display: flex; flex-wrap: wrap; gap: 6px; margin: 2px 0 8px; }
.ap-artifact {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 3px 9px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--card);
  color: var(--text);
  font-size: 11px;
  cursor: pointer;
}
.ap-artifact:hover { border-color: var(--primary); }
.ap-artifact-kind { color: var(--text2); font-size: 10px; }
.ap-artifact-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ap-artifact-go { color: var(--text2); }
</style>
