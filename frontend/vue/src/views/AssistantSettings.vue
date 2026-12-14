<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  agentKnowledgeApi,
  agentMemoryApi,
  agentSettingsApi,
  agentTriggerApi,
  type AgentDefinition,
  type AgentDefinitionVersion,
  type AgentDocument,
  type AgentEmbeddingStatus,
  type AgentMemory,
  type AgentModel,
  type AgentSettingsState,
  type AgentSkill,
  type AgentTool,
  type AgentTrigger,
  type AgentUsage,
  type GlobalSettings,
} from '../services/agentSettings'
import { agentRsiApi, type AgentEpisode, type AgentLearning, type AgentLesson } from '../services/agentRsi'
import { useToast } from '../stores/toast'
import { toolLabel } from '../utils/toolLabels'
import { t } from '../i18n'
import AfModal from '../components/AfModal.vue'

const { addToast } = useToast()
const route = useRoute()
const router = useRouter()

const VIEW_KEYS = [
  'agents',
  'models',
  'skills',
  'knowledge',
  'memory',
  'learning',
  'schedules',
  'usage',
  'general',
] as const
type ViewKey = (typeof VIEW_KEYS)[number]

const AGENT_TABS = [
  { key: 'basics', label: 'Basics' },
  { key: 'prompt', label: 'Prompt' },
  { key: 'tools', label: 'Tools' },
  { key: 'skills', label: 'Skills' },
] as const
type AgentTab = (typeof AGENT_TABS)[number]['key']

const state = ref<AgentSettingsState | null>(null)
const globalSettings = ref<GlobalSettings>({
  default_model_key: '',
  max_steps: 16,
  turn_timeout: 600,
  monthly_token_budget: 0,
})
const models = ref<AgentModel[]>([])
const modelEditor = ref<AgentModel | null>(null)
const modelIsNew = ref(false)
const savingModel = ref(false)
const testingModel = ref('')
const modelTest = ref<{ key: string; ok: boolean; text: string } | null>(null)
const savingGlobal = ref(false)
const discovered = ref<Array<{ id: string; label: string }>>([])
const discovering = ref(false)
const discoverError = ref('')

const agents = ref<AgentDefinition[]>([])
const tools = ref<AgentTool[]>([])
const allSkills = ref<AgentSkill[]>([])
const skillEditor = ref<AgentSkill | null>(null)
const skillIsNew = ref(false)
const savingSkill = ref(false)
const activeKey = ref('')
const editor = ref<AgentDefinition | null>(null)
const agentIsNew = ref(false)
const savingAgent = ref(false)
const agentTab = ref<AgentTab>('basics')
const toolSearch = ref('')
const agentVersionOpen = ref(false)
const agentVersions = ref<AgentDefinitionVersion[]>([])
const restoringVersion = ref(0)

const usage = ref<AgentUsage | null>(null)
const usageDays = ref(30)
const usageLoading = ref(false)

const documents = ref<AgentDocument[]>([])
const embedding = ref<AgentEmbeddingStatus | null>(null)
const reindexing = ref(false)
const docScope = ref('')
const docTitle = ref('')
const docContent = ref('')
const savingDocument = ref(false)

const learning = ref<AgentLearning | null>(null)
const lessonDraft = ref({
  content: '',
  kind: 'lesson',
  scope: '',
  layer: 'project',
  confidence: 0.6,
})
const savingLesson = ref(false)
const decidingLesson = ref(0)
const lessonModalOpen = ref(false)
const journeyFilter = ref<'all' | 'lessons' | 'preferences' | 'proposals' | 'episodes'>('all')
const journeyStatus = ref('')
const selectedJourneyId = ref('')

const memories = ref<AgentMemory[]>([])
const memoryScope = ref('')
const memoryLayer = ref('')
const memoryQuery = ref('')
const memoryContent = ref('')
const memoryPinned = ref(false)
const savingMemory = ref(false)

const triggers = ref<AgentTrigger[]>([])
const triggerEditor = ref<{
  trigger_id: string
  scope: string
  prompt: string
  every_minutes: number
  model_key: string
  interval: string
  enabled: boolean
} | null>(null)
const savingTrigger = ref(false)

const agentSnapshot = ref('')
const modelSnapshot = ref('')
const skillSnapshot = ref('')

const providerOptions = computed(
  () =>
    state.value?.provider_catalog ||
    (state.value?.providers || []).map((key) => ({
      key,
      label: key,
      protocol: '',
      base_url: '',
      credential_env: '',
      default_model: '',
    })),
)

const defaultModelLabel = computed(() => {
  const model = models.value.find(
    (item) => item.model_key === globalSettings.value.default_model_key,
  )
  return model ? model.label || model.model : '—'
})

const views = computed<Array<{ key: ViewKey; label: string; count: number | null }>>(() => [
  { key: 'agents', label: 'Agents', count: agents.value.length },
  { key: 'models', label: 'Model providers', count: models.value.length },
  { key: 'skills', label: 'Skills', count: allSkills.value.length },
  { key: 'knowledge', label: 'Knowledge', count: documents.value.length },
  { key: 'memory', label: 'Memory', count: memories.value.length },
  { key: 'learning', label: 'Learning', count: learning.value?.lessons?.length ?? 0 },
  { key: 'schedules', label: 'Schedules', count: triggers.value.length },
  { key: 'usage', label: 'Usage', count: null },
  { key: 'general', label: 'General', count: null },
])

function isViewKey(value: unknown): value is ViewKey {
  return VIEW_KEYS.includes(String(value) as ViewKey)
}

const view = ref<ViewKey>(isViewKey(route.query.view) ? (route.query.view as ViewKey) : 'agents')
watch(
  () => route.query.view,
  (value) => {
    if (isViewKey(value)) view.value = value
    else if (!value) view.value = 'agents'
  },
)

function setView(next: ViewKey) {
  view.value = next
  if (String(route.query.view || '') !== next) {
    void router.replace({ query: { ...route.query, view: next } })
  }
}

const GROUPS: Array<{ key: string; label: string }> = [
  { key: 'read', label: 'Read tools' },
  { key: 'write', label: 'Write tools' },
  { key: 'data', label: 'Data tools' },
  { key: 'memory', label: 'Memory tools' },
  { key: 'skill', label: 'Skill tools' },
  { key: 'code', label: 'Code tools' },
]

const availableTools = computed(() => {
  const kind = editor.value?.scope_kind || 'strategy'
  return tools.value.filter((tool) => tool.scope_kind === kind || tool.scope_kind === 'any')
})

const toolsByGroup = computed(() => {
  const query = toolSearch.value.trim().toLowerCase()
  return GROUPS.map((group) => ({
    ...group,
    items: availableTools.value.filter(
      (tool) =>
        tool.group === group.key &&
        (!query ||
          `${tool.label} ${tool.name} ${tool.description}`.toLowerCase().includes(query)),
    ),
  })).filter((group) => group.items.length)
})

const selectedToolCount = computed(() => {
  const selected = new Set(editor.value?.tools || [])
  return availableTools.value.filter((tool) => selected.has(tool.name)).length
})

const availableSkills = computed(() => {
  const kind = editor.value?.scope_kind || 'strategy'
  return allSkills.value.filter(
    (skill) => skill.scope_kind === kind || skill.scope_kind === 'any' || hasSkill(skill.skill_key),
  )
})

const agentDirty = computed(
  () => Boolean(editor.value) && agentSnapshot.value !== JSON.stringify(agentPayload(editor.value!)),
)
const modelDirty = computed(
  () => Boolean(modelEditor.value) && modelSnapshot.value !== JSON.stringify(modelPayload(modelEditor.value!)),
)
const skillDirty = computed(
  () => Boolean(skillEditor.value) && skillSnapshot.value !== JSON.stringify(skillPayload(skillEditor.value!)),
)

function agentPayload(agent: AgentDefinition) {
  return {
    name: agent.name,
    description: agent.description,
    system_prompt: agent.system_prompt,
    soul: agent.soul,
    skills: [...(agent.skills || [])].sort(),
    tools: [...(agent.tools || [])].sort(),
    model: agent.model,
    model_key: agent.model_key || '',
    max_steps: agent.max_steps,
    temperature: agent.temperature,
    memory_enabled: agent.memory_enabled,
    memory_limit: agent.memory_limit,
    approval_mode: agent.approval_mode || 'auto',
    max_writes: agent.max_writes ?? 5,
    enabled: agent.enabled,
  }
}

function modelPayload(model: AgentModel) {
  return {
    label: model.label,
    provider: model.provider,
    model: model.model,
    base_url: model.base_url,
    credential_env: model.credential_env,
    max_tokens: model.max_tokens,
    context_window: model.context_window || 0,
    price_in: model.price_in || 0,
    price_out: model.price_out || 0,
    reasoning_effort: model.reasoning_effort || '',
    enabled: model.enabled,
  }
}

function skillPayload(skill: AgentSkill) {
  return {
    name: skill.name,
    description: skill.description,
    scope_kind: skill.scope_kind,
    content: skill.content,
    enabled: skill.enabled,
  }
}

function confirmDiscard(): boolean {
  return window.confirm(t('Discard unsaved changes?'))
}

function scopeLabel(kind: string) {
  const labels: Record<string, string> = {
    strategy: 'Strategy',
    chart: 'Chart',
    draft: 'New strategy',
    any: 'Any',
  }
  return t(labels[kind] || kind)
}

function providerLabel(key: string) {
  return providerOptions.value.find((item) => item.key === key)?.label || key
}

function agentModelLabel(agent: AgentDefinition) {
  if (!agent.model_key) return t('Assistant default')
  const model = models.value.find((item) => item.model_key === agent.model_key)
  return model ? model.label || model.model || model.model_key : agent.model_key
}

function agentToolCount(agent: AgentDefinition) {
  const kind = agent.scope_kind || 'strategy'
  const allowed = new Set(
    tools.value
      .filter((tool) => tool.scope_kind === kind || tool.scope_kind === 'any')
      .map((tool) => tool.name),
  )
  return (agent.tools || []).filter((name) => allowed.has(name)).length
}

async function load() {
  try {
    const [settingsRes, defsRes] = await Promise.all([
      agentSettingsApi.read(),
      agentSettingsApi.definitions(),
    ])
    state.value = settingsRes
    models.value = settingsRes.models || []
    globalSettings.value = {
      ...settingsRes.settings,
      monthly_token_budget: settingsRes.settings.monthly_token_budget || 0,
    }
    if (!modelEditor.value && models.value.length) selectModel(models.value[0])
    agents.value = defsRes.agents
    tools.value = defsRes.tools
    allSkills.value = defsRes.skills || []
    if (!skillEditor.value && allSkills.value.length) selectSkill(allSkills.value[0])
    if (!activeKey.value && !agentIsNew.value && agents.value.length) {
      selectAgent(agents.value[0])
    }
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load the assistant settings'), 'error')
  }
}

async function loadUsage() {
  usageLoading.value = true
  try {
    usage.value = await agentSettingsApi.usage(usageDays.value)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load usage'), 'error')
  } finally {
    usageLoading.value = false
  }
}

async function loadDocuments() {
  try {
    const res = await agentKnowledgeApi.list('', 100)
    documents.value = res.documents || []
  } catch {
    documents.value = []
  }
  void loadEmbeddingStatus()
}

async function loadEmbeddingStatus() {
  try {
    embedding.value = await agentKnowledgeApi.embeddingStatus()
  } catch {
    embedding.value = null
  }
}

const embeddingChunks = computed(() => {
  const counts = embedding.value?.counts || {}
  return Object.values(counts).reduce((total, row) => total + Number(row.chunks || 0), 0)
})

async function reindexEmbeddings() {
  reindexing.value = true
  try {
    const res = await agentKnowledgeApi.reindex()
    embedding.value = res.embedding
    if (!res.ready) {
      addToast(t('Vector search is not available'), 'error')
      return
    }
    addToast(t('Reindex queued'), 'success')
    window.setTimeout(() => void loadEmbeddingStatus(), 3000)
    window.setTimeout(() => void loadEmbeddingStatus(), 10000)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not rebuild embeddings'), 'error')
  } finally {
    reindexing.value = false
  }
}

async function loadTriggers() {
  try {
    const res = await agentTriggerApi.list()
    triggers.value = res.triggers || []
  } catch {
    triggers.value = []
  }
}

watch(
  view,
  (value) => {
    if (value === 'usage') void loadUsage()
    if (value === 'knowledge') void loadDocuments()
    if (value === 'memory') void loadMemories()
    if (value === 'learning') void loadLearning()
    if (value === 'schedules') void loadTriggers()
  },
  { immediate: true },
)

watch(usageDays, () => {
  if (view.value === 'usage') void loadUsage()
})

function selectModel(model: AgentModel, force = false) {
  if (!force && !modelIsNew.value && modelEditor.value?.model_key === model.model_key) return
  if (!force && modelDirty.value && !confirmDiscard()) return
  modelIsNew.value = false
  modelEditor.value = { ...model }
  modelSnapshot.value = JSON.stringify(modelPayload(modelEditor.value))
  modelTest.value = null
  discovered.value = []
  discoverError.value = ''
}

/** Fill the profile's blanks from the provider catalog. */
function onProviderChange() {
  const model = modelEditor.value
  if (!model) return
  const provider = providerOptions.value.find((item) => item.key === model.provider)
  if (!provider) return
  if (!model.base_url) model.base_url = provider.base_url
  if (!model.credential_env) model.credential_env = provider.credential_env
  if (!model.model) model.model = provider.default_model
  discovered.value = []
}

async function discoverModels() {
  const model = modelEditor.value
  if (!model) return
  discovering.value = true
  discoverError.value = ''
  discovered.value = []
  try {
    const res = await agentSettingsApi.discoverModels({
      provider: model.provider,
      base_url: model.base_url,
      credential_env: model.credential_env,
    })
    discovered.value = res.models || []
    if (!discovered.value.length) discoverError.value = t('The provider returned no models')
  } catch (e: any) {
    discoverError.value = e?.response?.data?.detail || t('Could not fetch the model list')
  } finally {
    discovering.value = false
  }
}

function applyDiscovered(event: Event) {
  const value = (event.target as HTMLSelectElement).value
  if (value && modelEditor.value) modelEditor.value.model = value
}

function newModel() {
  if (modelDirty.value && !confirmDiscard()) return
  modelIsNew.value = true
  modelEditor.value = {
    model_key: '',
    label: '',
    provider: 'deepseek',
    model: '',
    base_url: '',
    credential_env: 'DEEPSEEK_API_KEY',
    max_tokens: 8192,
    context_window: 0,
    price_in: 0,
    price_out: 0,
    reasoning_effort: '',
    enabled: true,
  }
  modelSnapshot.value = JSON.stringify(modelPayload(modelEditor.value))
  modelTest.value = null
  discovered.value = []
  discoverError.value = ''
}

async function saveModel() {
  const model = modelEditor.value
  if (!model) return
  const key = String(model.model_key || '').trim()
  if (!key) {
    addToast(t('The model key is required'), 'error')
    return
  }
  savingModel.value = true
  try {
    await agentSettingsApi.saveModel(key, {
      label: model.label || key,
      provider: model.provider,
      model: model.model,
      base_url: model.base_url,
      credential_env: model.credential_env,
      max_tokens: model.max_tokens,
      context_window: model.context_window || 0,
      price_in: model.price_in || 0,
      price_out: model.price_out || 0,
      reasoning_effort: model.reasoning_effort || '',
      enabled: model.enabled,
    })
    addToast(t('Model saved'), 'success')
    await load()
    const saved = models.value.find((item) => item.model_key === key)
    if (saved) selectModel(saved, true)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the model'), 'error')
  } finally {
    savingModel.value = false
  }
}

async function removeModel() {
  const model = modelEditor.value
  if (!model || modelIsNew.value) return
  if (!window.confirm(t('Delete the model "{name}"?', { name: model.label || model.model_key }))) return
  try {
    await agentSettingsApi.deleteModel(model.model_key)
    addToast(t('Model deleted'), 'success')
    modelEditor.value = null
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the model'), 'error')
  }
}

async function testModel() {
  const model = modelEditor.value
  if (!model) return
  testingModel.value = model.model_key
  modelTest.value = null
  try {
    const res = await agentSettingsApi.testModel(model.model_key)
    modelTest.value = res.ok
      ? { key: model.model_key, ok: true, text: `${res.model} · ${res.reply || 'OK'}` }
      : { key: model.model_key, ok: false, text: res.error || t('The provider rejected the request') }
  } catch (e: any) {
    modelTest.value = {
      key: model.model_key,
      ok: false,
      text: e?.response?.data?.detail || t('The provider rejected the request'),
    }
  } finally {
    testingModel.value = ''
  }
}

async function setDefaultModel(key: string) {
  try {
    await agentSettingsApi.save({
      ...globalSettings.value,
      default_model_key: key,
    })
    globalSettings.value.default_model_key = key
    addToast(t('Default model updated'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the assistant settings'), 'error')
  }
}

async function saveGlobal() {
  savingGlobal.value = true
  try {
    await agentSettingsApi.save(globalSettings.value)
    addToast(t('Assistant settings saved'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the assistant settings'), 'error')
  } finally {
    savingGlobal.value = false
  }
}

function selectAgent(agent: AgentDefinition, keepTab = false) {
  if (!keepTab && !agentIsNew.value && agent.agent_key === activeKey.value) return
  if (
    editor.value &&
    (agentIsNew.value || agent.agent_key !== activeKey.value) &&
    agentDirty.value &&
    !confirmDiscard()
  ) {
    return
  }
  agentIsNew.value = false
  activeKey.value = agent.agent_key
  editor.value = {
    ...agent,
    tools: [...(agent.tools || [])],
    skills: [...(agent.skills || [])],
  }
  agentSnapshot.value = JSON.stringify(agentPayload(editor.value))
  if (!keepTab) {
    agentTab.value = 'basics'
    toolSearch.value = ''
  }
}

function defaultAgentTools(kind: string) {
  return tools.value
    .filter((tool) => tool.scope_kind === kind || tool.scope_kind === 'any')
    .map((tool) => tool.name)
}

function blankAgent(): AgentDefinition {
  return {
    agent_key: '',
    name: '',
    scope_kind: 'strategy',
    description: '',
    system_prompt: '',
    soul: '',
    skills: [],
    tools: defaultAgentTools('strategy'),
    model: '',
    model_key: '',
    max_steps: 0,
    temperature: null,
    memory_enabled: true,
    memory_limit: 20,
    approval_mode: 'auto',
    max_writes: 5,
    enabled: false,
  }
}

watch(
  () => editor.value?.scope_kind,
  (kind) => {
    if (agentIsNew.value && editor.value && kind) {
      editor.value.tools = defaultAgentTools(kind)
    }
  },
)

function newAgent() {
  if (agentDirty.value && !confirmDiscard()) return
  agentIsNew.value = true
  activeKey.value = ''
  editor.value = blankAgent()
  agentSnapshot.value = JSON.stringify(agentPayload(editor.value))
  agentTab.value = 'basics'
  toolSearch.value = ''
}

async function duplicateAgent() {
  const agent = editor.value
  if (!agent || agentIsNew.value) return
  const key = window.prompt(t('New agent key'), `${agent.agent_key}-copy`)
  if (!key) return
  try {
    const res = await agentSettingsApi.duplicateDefinition(
      agent.agent_key,
      key,
      `${agent.name} copy`,
    )
    agents.value = [...agents.value, res.agent]
    selectAgent(res.agent, true)
    addToast(t('Agent duplicated'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not duplicate the agent'), 'error')
  }
}

async function activateAgent() {
  const agent = editor.value
  if (!agent || agentIsNew.value) return
  try {
    const res = await agentSettingsApi.activateDefinition(agent.agent_key)
    agents.value = agents.value.map((item) =>
      item.scope_kind === res.agent.scope_kind ? { ...item, enabled: false } : item,
    )
    const index = agents.value.findIndex((item) => item.agent_key === res.agent.agent_key)
    if (index >= 0) agents.value[index] = res.agent
    selectAgent(res.agent, true)
    addToast(t('Agent activated'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not activate the agent'), 'error')
  }
}

async function deleteAgent() {
  const agent = editor.value
  if (!agent || agentIsNew.value) return
  if (!window.confirm(t('Delete this agent and its versions?'))) return
  try {
    await agentSettingsApi.deleteDefinition(agent.agent_key)
    agents.value = agents.value.filter((item) => item.agent_key !== agent.agent_key)
    newAgent()
    addToast(t('Agent deleted'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the agent'), 'error')
  }
}

async function openVersions() {
  const agent = editor.value
  if (!agent || agentIsNew.value) return
  agentVersionOpen.value = true
  agentVersions.value = []
  try {
    const res = await agentSettingsApi.definitionVersions(agent.agent_key)
    agentVersions.value = res.versions || []
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load versions'), 'error')
  }
}

async function restoreVersion(version: number) {
  const agent = editor.value
  if (!agent) return
  restoringVersion.value = version
  try {
    const res = await agentSettingsApi.restoreDefinition(agent.agent_key, version)
    const index = agents.value.findIndex((item) => item.agent_key === res.agent.agent_key)
    if (index >= 0) agents.value[index] = res.agent
    selectAgent(res.agent, true)
    await openVersions()
    addToast(t('Version restored'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not restore the version'), 'error')
  } finally {
    restoringVersion.value = 0
  }
}

function hasSkill(key: string) {
  return Boolean(editor.value?.skills?.includes(key))
}

function toggleSkill(key: string) {
  if (!editor.value) return
  const list = editor.value.skills || []
  editor.value.skills = list.includes(key)
    ? list.filter((item) => item !== key)
    : [...list, key]
}

function selectSkill(skill: AgentSkill, force = false) {
  if (!force && !skillIsNew.value && skillEditor.value?.skill_key === skill.skill_key) return
  if (!force && skillDirty.value && !confirmDiscard()) return
  skillIsNew.value = false
  skillEditor.value = { ...skill }
  skillSnapshot.value = JSON.stringify(skillPayload(skillEditor.value))
}

function newSkill() {
  if (skillDirty.value && !confirmDiscard()) return
  skillIsNew.value = true
  skillEditor.value = {
    skill_key: '',
    name: '',
    description: '',
    scope_kind: 'any',
    content: '',
    enabled: true,
  }
  skillSnapshot.value = JSON.stringify(skillPayload(skillEditor.value))
}

async function saveSkill() {
  const skill = skillEditor.value
  if (!skill) return
  const key = String(skill.skill_key || '').trim()
  if (!key) {
    addToast(t('The skill key is required'), 'error')
    return
  }
  savingSkill.value = true
  try {
    const res = await agentSettingsApi.saveSkill(key, {
      name: skill.name || key,
      description: skill.description,
      scope_kind: skill.scope_kind,
      content: skill.content,
      enabled: skill.enabled,
    })
    addToast(t('Skill saved'), 'success')
    const index = allSkills.value.findIndex((item) => item.skill_key === key)
    if (index >= 0) allSkills.value[index] = res.skill
    else allSkills.value = [...allSkills.value, res.skill]
    selectSkill(res.skill, true)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the skill'), 'error')
  } finally {
    savingSkill.value = false
  }
}

async function removeSkill() {
  const skill = skillEditor.value
  if (!skill || skillIsNew.value) return
  if (!window.confirm(t('Delete the skill "{name}"?', { name: skill.name || skill.skill_key }))) return
  try {
    await agentSettingsApi.deleteSkill(skill.skill_key)
    allSkills.value = allSkills.value.filter((item) => item.skill_key !== skill.skill_key)
    if (editor.value) {
      editor.value.skills = (editor.value.skills || []).filter((key) => key !== skill.skill_key)
    }
    skillEditor.value = null
    const next = allSkills.value[0]
    if (next) selectSkill(next, true)
    addToast(t('Skill deleted'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the skill'), 'error')
  }
}

function hasTool(name: string) {
  return Boolean(editor.value?.tools?.includes(name))
}

function toggleTool(name: string) {
  if (!editor.value) return
  const list = editor.value.tools || []
  editor.value.tools = list.includes(name)
    ? list.filter((item) => item !== name)
    : [...list, name]
}

function groupSelected(group: { items: AgentTool[] }) {
  return group.items.filter((tool) => hasTool(tool.name)).length
}

function setGroup(group: { items: AgentTool[] }, on: boolean) {
  if (!editor.value) return
  const names = new Set(editor.value.tools || [])
  for (const tool of group.items) {
    if (on) names.add(tool.name)
    else names.delete(tool.name)
  }
  editor.value.tools = [...names]
}

async function saveAgent() {
  const agent = editor.value
  if (!agent) return
  const key = String(agent.agent_key || '').trim()
  if (!key) {
    addToast(t('The agent key is required'), 'error')
    return
  }
  savingAgent.value = true
  try {
    if (agentIsNew.value) {
      const res = await agentSettingsApi.createDefinition({
        ...agentPayload(agent),
        agent_key: key,
        scope_kind: agent.scope_kind,
      })
      agents.value = [...agents.value, res.agent]
      selectAgent(res.agent, true)
      addToast(t('Agent created'), 'success')
    } else {
      const res = await agentSettingsApi.saveDefinition(key, agentPayload(agent))
      const index = agents.value.findIndex((item) => item.agent_key === key)
      if (index >= 0) agents.value[index] = res.agent
      selectAgent(res.agent, true)
      addToast(t('Agent saved'), 'success')
    }
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the agent'), 'error')
  } finally {
    savingAgent.value = false
  }
}

async function addDocument() {
  const content = docContent.value.trim()
  if (!content) return
  savingDocument.value = true
  try {
    await agentKnowledgeApi.add({
      scope: docScope.value.trim(),
      title: docTitle.value.trim() || t('Untitled note'),
      content,
      source: 'user',
    })
    docTitle.value = ''
    docContent.value = ''
    await loadDocuments()
    addToast(t('Document added'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not add the document'), 'error')
  } finally {
    savingDocument.value = false
  }
}

async function removeDocument(row: AgentDocument) {
  if (!window.confirm(t('Delete the document "{name}"?', { name: row.title }))) return
  try {
    await agentKnowledgeApi.remove(row.id)
    await loadDocuments()
    addToast(t('Document deleted'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the document'), 'error')
  }
}

async function loadMemories() {
  const scope = memoryScope.value.trim()
  if (!scope) {
    memories.value = []
    return
  }
  try {
    const res = await agentMemoryApi.list(
      scope,
      memoryLayer.value,
      memoryQuery.value.trim(),
      100,
    )
    memories.value = res.memories || []
  } catch {
    memories.value = []
  }
}

function saveMemoryScope() {
  try {
    localStorage.setItem('af.memory.scope', memoryScope.value.trim())
  } catch {
    // Storage unavailable; the scope lasts for this page.
  }
  void loadMemories()
}

async function addMemory() {
  const scope = memoryScope.value.trim()
  const content = memoryContent.value.trim()
  if (!scope || !content) return
  savingMemory.value = true
  try {
    await agentMemoryApi.add(scope, content, (memoryLayer.value || 'project') as any, memoryPinned.value)
    memoryContent.value = ''
    memoryPinned.value = false
    await loadMemories()
    addToast(t('Memory saved'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the memory'), 'error')
  } finally {
    savingMemory.value = false
  }
}

async function toggleMemoryPin(row: AgentMemory) {
  try {
    await agentMemoryApi.update(row.id, { pinned: !row.pinned })
    await loadMemories()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not update the memory'), 'error')
  }
}

async function removeMemory(row: AgentMemory) {
  if (!window.confirm(t('Delete this memory?'))) return
  try {
    await agentMemoryApi.remove(row.id)
    await loadMemories()
    addToast(t('Memory deleted'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the memory'), 'error')
  }
}

function rememberScope() {
  memoryScope.value = localStorage.getItem('af.memory.scope') || ''
}

async function loadLearning() {
  try {
    learning.value = await agentRsiApi.learning()
  } catch {
    learning.value = null
  }
}

async function addLesson() {
  const draft = lessonDraft.value
  if (!draft.content.trim()) return
  savingLesson.value = true
  try {
    await agentRsiApi.addLesson({
      content: draft.content.trim(),
      kind: draft.kind,
      scope: draft.scope.trim(),
      layer: draft.layer,
      confidence: draft.confidence,
    })
    draft.content = ''
    lessonModalOpen.value = false
    await loadLearning()
    addToast(t('Lesson saved'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the lesson'), 'error')
  } finally {
    savingLesson.value = false
  }
}

async function decideLesson(row: AgentLesson, approve: boolean) {
  if (decidingLesson.value) return
  decidingLesson.value = row.id
  try {
    await agentRsiApi.decideLesson(row.id, approve)
    await loadLearning()
    addToast(approve ? t('Proposal applied') : t('Proposal rejected'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not update the proposal'), 'error')
  } finally {
    decidingLesson.value = 0
  }
}

type JourneyNodeType = 'lesson' | 'preference' | 'proposal' | 'episode' | 'skill'

type JourneyNode = {
  id: string
  type: JourneyNodeType
  lane: string
  label: string
  detail: string
  created: number
  x: number
  y: number
  color: string
  status: string
  scope: string
  confidence: number
  radius: number
  lesson?: AgentLesson
  episode?: AgentEpisode
  evidence?: Record<string, any>
}

type JourneyEdge = {
  id: string
  from: string
  to: string
  kind: 'evidence' | 'sequence' | 'skill'
}

const JOURNEY_FILTERS = [
  { key: 'all', label: 'All' },
  { key: 'lessons', label: 'Lessons' },
  { key: 'preferences', label: 'Preferences' },
  { key: 'proposals', label: 'Proposals' },
  { key: 'episodes', label: 'Episodes' },
] as const

const JOURNEY_LANES = [
  { key: 'module', label: 'Module' },
  { key: 'project', label: 'Project' },
  { key: 'session', label: 'Session' },
  { key: 'proposal', label: 'Proposals' },
  { key: 'skills', label: 'Skills' },
  { key: 'episode', label: 'Episodes' },
]

function lessonPayload(row: AgentLesson): Record<string, any> {
  if (row.kind !== 'prompt_patch' && row.kind !== 'skill_patch') return {}
  try {
    const value = JSON.parse(row.content || '{}')
    return typeof value === 'object' && value ? value : {}
  } catch {
    return {}
  }
}

function lessonText(row: AgentLesson): string {
  const payload = lessonPayload(row)
  return String(payload.text || row.content || '').trim()
}

function lessonScopeLane(row: AgentLesson): string {
  if (row.kind === 'prompt_patch' || row.kind === 'skill_patch') return 'proposal'
  if (row.layer === 'module') return 'module'
  if (row.layer === 'session') return 'session'
  return 'project'
}

function nodeColor(type: JourneyNodeType, status: string, outcome = ''): string {
  if (type === 'episode') {
    if (outcome === 'success') return '#2f855a'
    if (outcome === 'partial') return '#d68910'
    if (outcome === 'failure') return '#c53030'
    return '#a0aec0'
  }
  if (type === 'skill') {
    if (status === 'disabled') return '#a0aec0'
    if (status === 'proposed') return '#d97706'
    return '#0f766e'
  }
  if (type === 'proposal') {
    if (status === 'applied') return '#2f855a'
    if (status === 'rejected') return '#a0aec0'
    return '#d97706'
  }
  if (type === 'preference') return '#6b46c1'
  return '#2b6cb0'
}

function parseTime(value: string | null | undefined): number {
  const stamp = Date.parse(String(value || ''))
  return Number.isFinite(stamp) ? stamp : 0
}

function shortLabel(value: string, limit = 34): string {
  const text = value.replace(/\s+/g, ' ').trim()
  return text.length > limit ? text.slice(0, limit - 1) + '…' : text
}

const journey = computed(() => {
  const lessons = learning.value?.lessons || []
  const episodes = learning.value?.episodes || []
  const filter = journeyFilter.value
  const status = journeyStatus.value
  const wanted = (type: JourneyNodeType, rowStatus: string): boolean => {
    if (filter === 'lessons' && type !== 'lesson') return false
    if (filter === 'preferences' && type !== 'preference') return false
    if (filter === 'proposals' && type !== 'proposal' && type !== 'skill') return false
    if (filter === 'episodes' && type !== 'episode') return false
    if (status && type !== 'episode' && type !== 'skill' && rowStatus !== status) return false
    return true
  }
  const nodes: JourneyNode[] = []
  const seenSkills = new Set<string>()
  const referencedSkills = new Set<string>()
  for (const row of lessons) {
    const payload = lessonPayload(row)
    const key = String(payload.skill_key || row.evidence?.skill_key || '')
    if (key) referencedSkills.add(key)
  }
  for (const skill of learning.value?.skills || []) {
    if (!referencedSkills.has(skill.skill_key)) continue
    if (!wanted('skill', skill.enabled ? 'active' : 'disabled')) continue
    seenSkills.add(skill.skill_key)
    nodes.push({
      id: `skill:${skill.skill_key}`,
      type: 'skill',
      lane: 'skills',
      label: shortLabel(skill.name || skill.skill_key),
      detail: skill.description || skill.skill_key,
      created: parseTime(skill.created_at),
      x: 0,
      y: 0,
      color: nodeColor('skill', skill.enabled ? 'active' : 'disabled'),
      status: skill.enabled ? 'active' : 'disabled',
      scope: skill.scope_kind || '',
      confidence: 0,
      radius: 8,
      evidence: { skill_key: skill.skill_key },
    })
  }
  for (const row of lessons) {
    const type: JourneyNodeType =
      row.kind === 'preference' ? 'preference' : row.kind === 'prompt_patch' || row.kind === 'skill_patch' ? 'proposal' : 'lesson'
    if (!wanted(type, String(row.status || 'active'))) continue
    const payload = lessonPayload(row)
    const text = lessonText(row)
    nodes.push({
      id: `lesson:${row.id}`,
      type,
      lane: lessonScopeLane(row),
      label: shortLabel(text || row.kind),
      detail: text,
      created: parseTime(row.created_at),
      x: 0,
      y: 0,
      color: nodeColor(type, String(row.status || 'active')),
      status: String(row.status || 'active'),
      scope: String(row.scope || ''),
      confidence: Number(row.confidence || 0),
      radius: type === 'proposal' ? 8 : 7,
      lesson: row,
      evidence: row.evidence || {},
    })
    const skillKey = String(payload.skill_key || row.evidence?.skill_key || '')
    if (skillKey && !seenSkills.has(skillKey) && wanted('skill', String(row.status || 'active'))) {
      seenSkills.add(skillKey)
      nodes.push({
        id: `skill:${skillKey}`,
        type: 'skill',
        lane: 'skills',
        label: shortLabel(skillKey),
        detail: skillKey,
        created: parseTime(row.created_at),
        x: 0,
        y: 0,
        color: nodeColor('skill', String(row.status || 'active')),
        status: String(row.status || 'active'),
        scope: String(row.scope || ''),
        confidence: Number(row.confidence || 0),
        radius: 8,
        evidence: { skill_key: skillKey },
      })
    }
  }
  for (const row of episodes) {
    const type: JourneyNodeType = 'episode'
    if (!wanted(type, '')) continue
    const label = row.goal || row.summary || row.outcome || row.episode_id
    nodes.push({
      id: `episode:${row.episode_id}`,
      type,
      lane: 'episode',
      label: shortLabel(label),
      detail: row.summary || row.feedback_note || label,
      created: parseTime(row.created_at),
      x: 0,
      y: 0,
      color: nodeColor('episode', '', String(row.outcome || '')),
      status: String(row.outcome || 'unknown'),
      scope: String(row.scope || ''),
      confidence: 0,
      radius: 6,
      episode: row,
    })
  }
  nodes.sort((a, b) => a.created - b.created || a.id.localeCompare(b.id))
  const width = Math.max(640, 144 + nodes.length * 34)
  const left = 108
  const right = 36
  const height = JOURNEY_LANES.length * 64 + 42
  const laneIndex = new Map(JOURNEY_LANES.map((lane, index) => [lane.key, index]))
  nodes.forEach((node, index) => {
    const ratio = nodes.length <= 1 ? 0 : index / (nodes.length - 1)
    node.x = left + ratio * (width - left - right)
    node.y = 38 + (laneIndex.get(node.lane) ?? 0) * 64
  })
  const byId = new Map(nodes.map((node) => [node.id, node]))
  const edges: JourneyEdge[] = []
  const seen = new Set<string>()
  const addEdge = (from: string, to: string, kind: JourneyEdge['kind']) => {
    if (!byId.has(from) || !byId.has(to) || from === to) return
    const id = `${from}->${to}:${kind}`
    if (seen.has(id)) return
    seen.add(id)
    edges.push({ id, from, to, kind })
  }
  const episodeByTurn = new Map<string, string>()
  const episodeByTask = new Map<string, string>()
  for (const node of nodes) {
    if (node.type !== 'episode' || !node.episode) continue
    if (node.episode.turn_id) episodeByTurn.set(node.episode.turn_id, node.id)
    if (node.episode.task_id) episodeByTask.set(node.episode.task_id, node.id)
  }
  const sequences = new Map<string, JourneyNode[]>()
  for (const node of nodes) {
    if (node.type === 'episode' || node.type === 'skill') continue
    const key = `${node.scope}|${node.lane}`
    const list = sequences.get(key) || []
    list.push(node)
    sequences.set(key, list)
    const evidence = node.evidence || {}
    const episodeId = String(evidence.episode_id || '')
    if (episodeId) addEdge(`episode:${episodeId}`, node.id, 'evidence')
    const turnId = String(evidence.turn_id || '')
    if (turnId && episodeByTurn.has(turnId)) addEdge(episodeByTurn.get(turnId)!, node.id, 'evidence')
    const taskId = String(evidence.task_id || '')
    if (taskId && episodeByTask.has(taskId)) addEdge(episodeByTask.get(taskId)!, node.id, 'evidence')
    const skillKey = String(node.lesson ? lessonPayload(node.lesson).skill_key || node.evidence?.skill_key || '' : '')
    if (skillKey && byId.has(`skill:${skillKey}`)) addEdge(node.id, `skill:${skillKey}`, 'skill')
  }
  for (const list of sequences.values()) {
    for (let index = 1; index < list.length; index += 1) {
      addEdge(list[index - 1].id, list[index].id, 'sequence')
    }
  }
  return {
    nodes,
    edges,
    width,
    height,
    lanes: JOURNEY_LANES,
    byId,
    selected: selectedJourneyId.value ? byId.get(selectedJourneyId.value) || null : null,
  }
})

function edgePath(edge: JourneyEdge): string {
  const from = journey.value.byId.get(edge.from)
  const to = journey.value.byId.get(edge.to)
  if (!from || !to) return ''
  const mid = (from.x + to.x) / 2
  return `M ${from.x} ${from.y} C ${mid} ${from.y}, ${mid} ${to.y}, ${to.x} ${to.y}`
}

function selectJourney(node: JourneyNode) {
  selectedJourneyId.value = selectedJourneyId.value === node.id ? '' : node.id
}

function journeyDate(node: JourneyNode): string {
  if (!node.created) return ''
  return new Date(node.created).toLocaleDateString()
}

function journeyDateTicks(): Array<{ x: number; label: string }> {
  const nodes = journey.value.nodes
  if (!nodes.length) return []
  const ticks: Array<{ x: number; label: string }> = []
  const step = Math.max(1, Math.ceil(nodes.length / 8))
  for (let index = 0; index < nodes.length; index += step) {
    ticks.push({ x: nodes[index].x, label: journeyDate(nodes[index]) })
  }
  return ticks
}

function isEdgeHot(edge: JourneyEdge): boolean {
  const id = selectedJourneyId.value
  return Boolean(id && (edge.from === id || edge.to === id))
}

function closeLessonModal() {
  lessonModalOpen.value = false
}

function decideSelected(approve: boolean) {
  const row = journey.value.selected?.lesson
  if (row) void decideLesson(row, approve)
}

function outcomeCount(outcome: string): number {
  return Number(learning.value?.outcomes?.find((row) => row.outcome === outcome)?.n || 0)
}

function newTrigger() {
  triggerEditor.value = {
    trigger_id: '',
    scope: '',
    prompt: '',
    every_minutes: 1440,
    model_key: '',
    interval: '1d',
    enabled: true,
  }
}

function editTrigger(row: AgentTrigger) {
  triggerEditor.value = {
    trigger_id: row.trigger_id,
    scope: row.scope,
    prompt: row.prompt,
    every_minutes: row.every_minutes,
    model_key: row.model_key,
    interval: row.interval || '1d',
    enabled: row.enabled,
  }
}

async function saveTrigger() {
  const draft = triggerEditor.value
  if (!draft) return
  savingTrigger.value = true
  try {
    await agentTriggerApi.save(draft)
    triggerEditor.value = null
    await loadTriggers()
    addToast(t('Schedule saved'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the schedule'), 'error')
  } finally {
    savingTrigger.value = false
  }
}

async function removeTrigger(row: AgentTrigger) {
  if (!window.confirm(t('Delete this schedule?'))) return
  try {
    await agentTriggerApi.remove(row.trigger_id)
    await loadTriggers()
    addToast(t('Schedule deleted'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the schedule'), 'error')
  }
}

async function runTrigger(row: AgentTrigger) {
  try {
    await agentTriggerApi.run(row.trigger_id)
    await loadTriggers()
    addToast(t('Scheduled turn started'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not start the schedule'), 'error')
  }
}

onMounted(async () => {
  rememberScope()
  await load()
  await Promise.all([loadDocuments(), loadTriggers()])
  if (view.value === 'memory') void loadMemories()
  if (view.value === 'learning') void loadLearning()
})
</script>

<template>
  <div class="assistant-settings">
    <div class="as-nav">
      <nav class="as-tabs">
        <button
          v-for="tab in views"
          :key="tab.key"
          class="as-tab"
          :class="{ active: view === tab.key }"
          @click="setView(tab.key)"
        >
          {{ t(tab.label) }}
          <span v-if="tab.count !== null" class="as-tab-count">{{ tab.count }}</span>
        </button>
      </nav>
      <div class="as-nav-meta">
        <span>{{ t('Default model') }}</span>
        <strong>{{ defaultModelLabel }}</strong>
      </div>
    </div>

    <div v-if="!state" class="placeholder"><p>{{ t('Loading…') }}</p></div>

    <!-- ── Agents ─────────────────────────────────────────────────── -->
    <div v-else-if="view === 'agents'" class="as-split">
      <aside class="as-pane as-side">
        <div class="as-side-head">
          <h3>{{ t('Agents') }}</h3>
          <div class="as-head-actions">
            <span class="as-count">{{ agents.length }}</span>
            <button class="btn btn-xs" @click="newAgent">+ {{ t('New agent') }}</button>
          </div>
        </div>
        <p class="as-side-note">
          {{ t('One active definition per module; keep alternatives disabled or duplicate one.') }}
        </p>
        <div class="as-list">
          <button
            v-for="agent in agents"
            :key="agent.agent_key"
            class="as-list-item"
            :class="{ active: agent.agent_key === activeKey }"
            @click="selectAgent(agent)"
          >
            <span class="as-status-dot" :class="{ on: agent.enabled }"></span>
            <span class="as-list-copy">
              <span class="as-list-name">{{ agent.name }}</span>
              <span class="as-list-meta">{{ agentModelLabel(agent) }}</span>
              <span class="as-list-meta">
                {{ scopeLabel(agent.scope_kind) }} · {{ t('{n} tools', { n: agentToolCount(agent) }) }}
              </span>
            </span>
          </button>
          <p v-if="!agents.length" class="as-empty">{{ t('No agents available.') }}</p>
        </div>
      </aside>

      <section v-if="editor" class="as-pane as-detail">
        <header class="as-detail-head">
          <div class="as-detail-title">
            <h3>{{ agentIsNew ? t('New agent') : editor.name }}</h3>
            <p>{{ editor.description || t('No description yet.') }}</p>
          </div>
          <div class="as-detail-actions">
            <button
              v-if="!agentIsNew && !editor.enabled"
              class="btn btn-xs"
              @click="activateAgent"
            >{{ t('Activate') }}</button>
            <button v-if="!agentIsNew" class="btn btn-xs" @click="duplicateAgent">
              {{ t('Duplicate') }}
            </button>
            <button v-if="!agentIsNew" class="btn btn-xs" @click="openVersions">
              {{ t('Versions') }}
            </button>
            <button
              v-if="!agentIsNew && !editor.enabled"
              class="btn btn-xs danger"
              @click="deleteAgent"
            >{{ t('Delete') }}</button>
            <label class="as-switch">
              <input v-model="editor.enabled" type="checkbox" />
              <span class="as-switch-track"><span class="as-switch-thumb"></span></span>
              <span>{{ editor.enabled ? t('Enabled') : t('Disabled') }}</span>
            </label>
            <span v-if="agentDirty" class="as-dirty">● {{ t('Unsaved changes') }}</span>
            <button class="btn btn-sm btn-primary" :disabled="savingAgent" @click="saveAgent">
              {{ savingAgent ? t('Saving…') : agentIsNew ? t('Create agent') : t('Save agent') }}
            </button>
          </div>
        </header>

        <nav class="as-subtabs">
          <button
            v-for="tab in AGENT_TABS"
            :key="tab.key"
            class="as-subtab"
            :class="{ active: agentTab === tab.key }"
            @click="agentTab = tab.key"
          >
            {{ t(tab.label) }}
            <span v-if="tab.key === 'tools'" class="as-subtab-count">{{ selectedToolCount }}</span>
            <span v-else-if="tab.key === 'skills'" class="as-subtab-count">{{ editor.skills.length }}</span>
          </button>
        </nav>

        <div v-if="agentTab === 'basics'" class="as-form">
          <div class="as-grid">
            <label v-if="agentIsNew" class="as-field">
              <span>{{ t('Agent key') }}</span>
              <input v-model="editor.agent_key" class="param-input mono" />
            </label>
            <label v-if="agentIsNew" class="as-field">
              <span>{{ t('Scope') }}</span>
              <select v-model="editor.scope_kind" class="select-sm wide">
                <option value="strategy">{{ t('Strategy') }}</option>
                <option value="chart">{{ t('Chart') }}</option>
                <option value="draft">{{ t('New strategy') }}</option>
              </select>
            </label>
            <label class="as-field">
              <span>{{ t('Name') }}</span>
              <input v-model="editor.name" class="param-input" />
            </label>
            <label class="as-field">
              <span>{{ t('Model') }}</span>
              <select v-model="editor.model_key" class="select-sm wide">
                <option value="">{{ t('default') }} · {{ defaultModelLabel }}</option>
                <option v-for="model in models" :key="model.model_key" :value="model.model_key">
                  {{ model.label || model.model_key }}
                </option>
              </select>
            </label>
            <label class="as-field">
              <span>{{ t('Max steps') }}</span>
              <input
                v-model.number="editor.max_steps"
                type="number"
                min="0"
                max="40"
                class="param-input"
                :placeholder="'0 = ' + t('default')"
              />
            </label>
            <label class="as-field">
              <span>{{ t('Temperature') }}</span>
              <input
                v-model.number="editor.temperature"
                type="number"
                min="0"
                max="2"
                step="0.1"
                class="param-input"
                :placeholder="t('provider default')"
              />
            </label>
            <label class="as-field">
              <span>{{ t('Write policy') }}</span>
              <select v-model="editor.approval_mode" class="select-sm wide">
                <option value="auto">{{ t('Run writes automatically') }}</option>
                <option value="writes">{{ t('Ask before writes') }}</option>
                <option value="read_only">{{ t('Read-only') }}</option>
              </select>
            </label>
            <label class="as-field">
              <span>{{ t('Max writes per turn') }}</span>
              <input
                v-model.number="editor.max_writes"
                type="number"
                min="0"
                max="20"
                class="param-input"
              />
            </label>
          </div>

          <label class="as-field">
            <span>{{ t('Description') }}</span>
            <input v-model="editor.description" class="param-input" />
          </label>

          <div class="as-section">
            <div class="as-section-head">
              <h4>{{ t('Memory and context') }}</h4>
            </div>
            <div class="as-inline-row">
              <label class="as-check">
                <input v-model="editor.memory_enabled" type="checkbox" />
                <span>{{ t('Project memory') }}</span>
              </label>
              <label v-if="editor.memory_enabled" class="as-field as-field-inline">
                <span>{{ t('Prompt entries') }}</span>
                <input
                  v-model.number="editor.memory_limit"
                  type="number"
                  min="0"
                  max="100"
                  class="param-input"
                />
              </label>
            </div>
          </div>
        </div>

        <div v-else-if="agentTab === 'prompt'" class="as-form">
          <label class="as-field">
            <span>{{ t('Soul') }}</span>
            <textarea v-model="editor.soul" class="as-textarea" rows="5"></textarea>
            <span class="as-hint">{{ t('Identity and values, prepended to every turn.') }}</span>
          </label>
          <label class="as-field">
            <span>{{ t('System prompt') }}</span>
            <textarea v-model="editor.system_prompt" class="as-textarea" rows="14"></textarea>
          </label>
        </div>

        <div v-else-if="agentTab === 'tools'" class="as-form">
          <div class="as-toolbar">
            <input
              v-model="toolSearch"
              class="param-input as-search"
              :placeholder="t('Search tools…')"
            />
            <span class="as-hint">
              {{ t('Selected {n} of {total}', { n: selectedToolCount, total: availableTools.length }) }}
            </span>
          </div>

          <div v-for="group in toolsByGroup" :key="group.key" class="as-group">
            <div class="as-group-head">
              <span>{{ t(group.label) }}</span>
              <span class="as-group-count">{{ groupSelected(group) }}/{{ group.items.length }}</span>
              <span class="as-group-actions">
                <button class="as-link" @click="setGroup(group, true)">{{ t('All') }}</button>
                <button class="as-link" @click="setGroup(group, false)">{{ t('None') }}</button>
              </span>
            </div>
            <div class="as-options">
              <label
                v-for="tool in group.items"
                :key="tool.name"
                class="as-option"
                :title="tool.description"
              >
                <input type="checkbox" :checked="hasTool(tool.name)" @change="toggleTool(tool.name)" />
                <span class="as-option-copy">
                  <span class="as-option-name">{{ toolLabel(tool.name, tool.label) }}</span>
                  <span class="as-option-code">{{ tool.name }}</span>
                </span>
              </label>
            </div>
          </div>
          <p v-if="!toolsByGroup.length" class="as-empty">{{ t('No tools match.') }}</p>
        </div>

        <div v-else class="as-form">
          <p class="as-hint">
            {{ t('Instructions the agent loads on demand; the prompt only carries the index.') }}
          </p>
          <div class="as-options as-options-wide">
            <label v-for="skill in availableSkills" :key="skill.skill_key" class="as-option as-option-wide">
              <input
                type="checkbox"
                :checked="hasSkill(skill.skill_key)"
                @change="toggleSkill(skill.skill_key)"
              />
              <span class="as-option-copy">
                <span class="as-option-name">{{ skill.name }}</span>
                <span class="as-option-code">{{ skill.skill_key }} · {{ scopeLabel(skill.scope_kind) }}</span>
                <span v-if="skill.description" class="as-option-desc">{{ skill.description }}</span>
              </span>
            </label>
          </div>
          <p v-if="!availableSkills.length" class="as-empty">{{ t('No skills yet — add one below.') }}</p>
          <div>
            <button class="as-link" @click="setView('skills')">{{ t('Manage skills') }}</button>
          </div>
        </div>
      </section>

      <section v-else class="as-pane as-detail">
        <p class="as-empty">{{ t('No agents available.') }}</p>
      </section>
    </div>

    <!-- ── Model providers ────────────────────────────────────────── -->
    <div v-else-if="view === 'models'" class="as-split">
      <aside class="as-pane as-side">
        <div class="as-side-head">
          <h3>{{ t('Model providers') }}</h3>
          <button class="btn btn-xs" @click="newModel">+ {{ t('New model') }}</button>
        </div>
        <p class="as-side-note">
          {{ t('Any number of providers; the chat window lets you pick one per session.') }}
        </p>
        <div class="as-list">
          <button
            v-for="model in models"
            :key="model.model_key"
            class="as-list-item"
            :class="{ active: !modelIsNew && modelEditor?.model_key === model.model_key }"
            @click="selectModel(model)"
          >
            <span class="as-status-dot" :class="{ on: model.enabled }"></span>
            <span class="as-list-copy">
              <span class="as-list-name">
                {{ model.label || model.model_key }}
                <span
                  v-if="model.model_key === globalSettings.default_model_key"
                  class="as-star"
                  :title="t('Default model')"
                >★</span>
              </span>
              <span class="as-list-meta">{{ providerLabel(model.provider) }} · {{ model.model || '—' }}</span>
              <span class="as-badges">
                <span class="badge" :class="model.configured === false ? 'red' : 'green'">
                  {{ model.configured === false ? t('No API key') : t('Configured') }}
                </span>
              </span>
            </span>
          </button>
          <p v-if="!models.length" class="as-empty">{{ t('No models yet — add one.') }}</p>
        </div>
      </aside>

      <section v-if="modelEditor" class="as-pane as-detail">
        <header class="as-detail-head">
          <div class="as-detail-title">
            <h3>{{ modelIsNew ? t('New model') : modelEditor.label || modelEditor.model_key }}</h3>
            <p>
              {{ providerLabel(modelEditor.provider) }}
              <span v-if="!modelIsNew" class="mono"> · {{ modelEditor.model_key }}</span>
            </p>
          </div>
          <div class="as-detail-actions">
            <button
              v-if="!modelIsNew"
              class="btn btn-xs"
              :disabled="testingModel === modelEditor.model_key"
              @click="testModel"
            >
              {{ testingModel === modelEditor.model_key ? t('Testing…') : t('Test connection') }}
            </button>
            <button
              v-if="!modelIsNew && modelEditor.model_key !== globalSettings.default_model_key"
              class="btn btn-xs"
              @click="setDefaultModel(modelEditor.model_key)"
            >{{ t('Make default') }}</button>
            <button v-if="!modelIsNew" class="btn btn-xs danger" @click="removeModel">
              {{ t('Delete') }}
            </button>
            <span v-if="modelDirty" class="as-dirty">● {{ t('Unsaved changes') }}</span>
            <button class="btn btn-sm btn-primary" :disabled="savingModel" @click="saveModel">
              {{ savingModel ? t('Saving…') : t('Save model') }}
            </button>
          </div>
        </header>

        <div
          v-if="modelTest && modelTest.key === modelEditor.model_key"
          class="as-test"
          :class="modelTest.ok ? 'ok' : 'bad'"
        >{{ modelTest.text }}</div>

        <div class="as-form as-form-pad">
          <div class="as-grid">
            <label class="as-field">
              <span>{{ t('Model key') }}</span>
              <input
                v-model="modelEditor.model_key"
                class="param-input mono"
                :disabled="!modelIsNew"
              />
            </label>
            <label class="as-field">
              <span>{{ t('Label') }}</span>
              <input v-model="modelEditor.label" class="param-input" />
            </label>
            <label class="as-field">
              <span>{{ t('Model provider') }}</span>
              <select v-model="modelEditor.provider" class="select-sm wide" @change="onProviderChange">
                <option v-for="item in providerOptions" :key="item.key" :value="item.key">
                  {{ item.label }}
                </option>
              </select>
            </label>
            <label class="as-field">
              <span>{{ t('Model') }}</span>
              <div class="as-input-row">
                <input
                  v-model="modelEditor.model"
                  class="param-input mono"
                  :placeholder="state?.defaults.models[modelEditor.provider] || ''"
                />
                <button class="btn btn-xs" :disabled="discovering" @click="discoverModels">
                  {{ discovering ? t('Fetching…') : t('Fetch models') }}
                </button>
              </div>
            </label>
            <label class="as-field">
              <span>{{ t('Base URL') }}</span>
              <input
                v-model="modelEditor.base_url"
                class="param-input mono"
                :placeholder="state?.defaults.base_urls[modelEditor.provider] || ''"
              />
            </label>
            <label class="as-field">
              <span>{{ t('Credential env var') }}</span>
              <input
                v-model="modelEditor.credential_env"
                class="param-input mono"
                :placeholder="state?.defaults.credential_envs[modelEditor.provider] || 'DEEPSEEK_API_KEY'"
              />
            </label>
            <label class="as-field">
              <span>{{ t('Max tokens') }}</span>
              <input
                v-model.number="modelEditor.max_tokens"
                type="number"
                min="256"
                max="32768"
                class="param-input"
              />
            </label>
            <label class="as-field">
              <span>{{ t('Context window') }}</span>
              <input
                v-model.number="modelEditor.context_window"
                type="number"
                min="0"
                max="2000000"
                class="param-input"
                :placeholder="t('infer from model')"
              />
            </label>
            <label class="as-field">
              <span>{{ t('Price in / 1M tokens') }}</span>
              <input
                v-model.number="modelEditor.price_in"
                type="number"
                min="0"
                step="0.01"
                class="param-input"
              />
            </label>
            <label class="as-field">
              <span>{{ t('Price out / 1M tokens') }}</span>
              <input
                v-model.number="modelEditor.price_out"
                type="number"
                min="0"
                step="0.01"
                class="param-input"
              />
            </label>
            <label class="as-field">
              <span>{{ t('Reasoning effort') }}</span>
              <select v-model="modelEditor.reasoning_effort" class="select-sm wide">
                <option value="">{{ t('Provider default') }}</option>
                <option value="low">{{ t('Low') }}</option>
                <option value="medium">{{ t('Medium') }}</option>
                <option value="high">{{ t('High') }}</option>
              </select>
            </label>
          </div>

          <label v-if="discovered.length" class="as-field">
            <span>{{ t('Discovered models') }}</span>
            <select class="select-sm wide" @change="applyDiscovered">
              <option value="">{{ t('Pick from the provider list…') }}</option>
              <option v-for="item in discovered" :key="item.id" :value="item.id">
                {{ item.label || item.id }}
              </option>
            </select>
          </label>
          <span v-if="discoverError" class="as-hint as-hint-bad">{{ discoverError }}</span>

          <div class="as-inline-row">
            <label class="as-switch">
              <input v-model="modelEditor.enabled" type="checkbox" />
              <span class="as-switch-track"><span class="as-switch-thumb"></span></span>
              <span>{{ t('Available in the chat window') }}</span>
            </label>
          </div>

          <p class="as-hint">
            {{ t('The key itself is never stored — only the name of the environment variable that holds it.') }}
          </p>
        </div>
      </section>

      <section v-else class="as-pane as-detail">
        <p class="as-empty">{{ t('No models yet — add one.') }}</p>
      </section>
    </div>

    <!-- ── Skills ─────────────────────────────────────────────────── -->
    <div v-else-if="view === 'skills'" class="as-split">
      <aside class="as-pane as-side">
        <div class="as-side-head">
          <h3>{{ t('Skill library') }}</h3>
          <button class="btn btn-xs" @click="newSkill">+ {{ t('New skill') }}</button>
        </div>
        <p class="as-side-note">
          {{ t('Instructions the agent loads on demand; the prompt only carries the index.') }}
        </p>
        <div class="as-list">
          <button
            v-for="skill in allSkills"
            :key="skill.skill_key"
            class="as-list-item"
            :class="{ active: !skillIsNew && skillEditor?.skill_key === skill.skill_key }"
            @click="selectSkill(skill)"
          >
            <span class="as-status-dot" :class="{ on: skill.enabled }"></span>
            <span class="as-list-copy">
              <span class="as-list-name">{{ skill.name }}</span>
              <span class="as-list-meta">{{ skill.skill_key }} · {{ scopeLabel(skill.scope_kind) }}</span>
            </span>
          </button>
          <p v-if="!allSkills.length" class="as-empty">{{ t('No skills yet — add one below.') }}</p>
        </div>
      </aside>

      <section v-if="skillEditor" class="as-pane as-detail">
        <header class="as-detail-head">
          <div class="as-detail-title">
            <h3>{{ skillIsNew ? t('New skill') : skillEditor.name || skillEditor.skill_key }}</h3>
            <p>{{ scopeLabel(skillEditor.scope_kind) }}</p>
          </div>
          <div class="as-detail-actions">
            <button v-if="!skillIsNew" class="btn btn-xs danger" @click="removeSkill">
              {{ t('Delete') }}
            </button>
            <span v-if="skillDirty" class="as-dirty">● {{ t('Unsaved changes') }}</span>
            <button class="btn btn-sm btn-primary" :disabled="savingSkill" @click="saveSkill">
              {{ savingSkill ? t('Saving…') : t('Save skill') }}
            </button>
          </div>
        </header>

        <div class="as-form as-form-pad">
          <div class="as-grid">
            <label class="as-field">
              <span>{{ t('Skill key') }}</span>
              <input
                v-model="skillEditor.skill_key"
                class="param-input mono"
                :disabled="!skillIsNew"
              />
            </label>
            <label class="as-field">
              <span>{{ t('Name') }}</span>
              <input v-model="skillEditor.name" class="param-input" />
            </label>
            <label class="as-field">
              <span>{{ t('Applies to') }}</span>
              <select v-model="skillEditor.scope_kind" class="select-sm wide">
                <option value="any">{{ t('Any') }}</option>
                <option value="strategy">{{ t('Strategy') }}</option>
                <option value="chart">{{ t('Chart') }}</option>
                <option value="draft">{{ t('New strategy') }}</option>
              </select>
            </label>
          </div>

          <label class="as-field">
            <span>{{ t('Description') }}</span>
            <input v-model="skillEditor.description" class="param-input" />
            <span class="as-hint">{{ t('One line shown to the model in the skill index.') }}</span>
          </label>

          <label class="as-field">
            <span>{{ t('Skill instructions') }}</span>
            <textarea v-model="skillEditor.content" class="as-textarea" rows="12"></textarea>
          </label>

          <div class="as-inline-row">
            <label class="as-switch">
              <input v-model="skillEditor.enabled" type="checkbox" />
              <span class="as-switch-track"><span class="as-switch-thumb"></span></span>
              <span>{{ t('Skill enabled') }}</span>
            </label>
          </div>
        </div>
      </section>

      <section v-else class="as-pane as-detail">
        <p class="as-empty">{{ t('No skills yet — add one below.') }}</p>
      </section>
    </div>

    <!-- ── Knowledge ──────────────────────────────────────────────── -->
    <div v-else-if="view === 'knowledge'" class="as-split">
      <aside class="as-pane as-side">
        <div class="as-side-head">
          <h3>{{ t('Knowledge') }}</h3>
          <span class="as-count">{{ documents.length }}</span>
        </div>
        <p class="as-side-note">
          {{ t('Notes and documents the assistant can retrieve with search_knowledge.') }}
        </p>
        <div class="as-list">
          <div v-for="row in documents" :key="row.id" class="as-list-item as-doc-item">
            <span class="as-list-copy">
              <span class="as-list-name">{{ row.title }}</span>
              <span class="as-list-meta">{{ row.scope || t('Whole project') }} · {{ row.chars || 0 }} {{ t('chars') }}</span>
            </span>
            <button class="as-link" @click="removeDocument(row)">{{ t('Delete') }}</button>
          </div>
          <p v-if="!documents.length" class="as-empty">{{ t('No documents yet — add a note.') }}</p>
        </div>
      </aside>

      <section class="as-pane as-detail">
        <header class="as-detail-head">
          <div class="as-detail-title">
            <h3>{{ t('Add a note') }}</h3>
            <p>{{ t('Plain text or Markdown. Scope narrows it to one strategy or chart tab.') }}</p>
          </div>
        </header>
        <div class="as-embed">
          <span class="badge" :class="embedding?.enabled ? 'green' : 'gray'">
            {{ embedding?.enabled ? t('Vector search on') : t('Full-text only') }}
          </span>
          <span class="as-hint">
            {{ embedding?.provider || '—' }} · {{ embedding?.model || '—' }} ·
            {{ embeddingChunks }} {{ t('chunks') }}
          </span>
          <span class="as-spacer"></span>
          <button class="btn btn-xs" :disabled="reindexing" @click="reindexEmbeddings">
            {{ reindexing ? t('Indexing…') : t('Reindex') }}
          </button>
        </div>
        <div class="as-form as-form-pad">
          <div class="as-grid">
            <label class="as-field">
              <span>{{ t('Title') }}</span>
              <input v-model="docTitle" class="param-input" />
            </label>
            <label class="as-field">
              <span>{{ t('Scope') }}</span>
              <input
                v-model="docScope"
                class="param-input mono"
                :placeholder="t('empty = whole project')"
              />
            </label>
          </div>
          <label class="as-field">
            <span>{{ t('Content') }}</span>
            <textarea v-model="docContent" class="as-textarea" rows="14"></textarea>
          </label>
          <div>
            <button
              class="btn btn-sm btn-primary"
              :disabled="savingDocument || !docContent.trim()"
              @click="addDocument"
            >
              {{ savingDocument ? t('Saving…') : t('Add document') }}
            </button>
          </div>
        </div>
      </section>
    </div>

    <!-- ── Memory ─────────────────────────────────────────────────── -->
    <div v-else-if="view === 'memory'" class="as-split">
      <aside class="as-pane as-side">
        <div class="as-side-head">
          <h3>{{ t('Memory') }}</h3>
          <span class="as-count">{{ memories.length }}</span>
        </div>
        <p class="as-side-note">
          {{ t('Durable notes the assistant recalls. session = one chat, project = one strategy/chart, module = shared know-how.') }}
        </p>
        <div class="as-form" style="padding: 8px 12px">
          <label class="as-field">
            <span>{{ t('Scope') }}</span>
            <input
              v-model="memoryScope"
              class="param-input mono"
              :placeholder="t('strategy:<id> or chart:<market>:<symbol> or module:strategy')"
              @keydown.enter="saveMemoryScope"
            />
          </label>
          <div class="as-grid">
            <label class="as-field">
              <span>{{ t('Layer') }}</span>
              <select v-model="memoryLayer" class="select-sm wide" @change="loadMemories">
                <option value="">{{ t('All layers') }}</option>
                <option value="session">{{ t('Session') }}</option>
                <option value="project">{{ t('Project') }}</option>
                <option value="module">{{ t('Module') }}</option>
              </select>
            </label>
            <label class="as-field">
              <span>{{ t('Search') }}</span>
              <input
                v-model="memoryQuery"
                class="param-input"
                @keydown.enter="loadMemories"
              />
            </label>
          </div>
          <button class="btn btn-xs" @click="saveMemoryScope">{{ t('Load') }}</button>
        </div>
        <div class="as-list">
          <div v-for="row in memories" :key="row.id" class="as-list-item as-doc-item">
            <button class="as-link" :title="t('Pin')" @click="toggleMemoryPin(row)">
              {{ row.pinned ? '★' : '☆' }}
            </button>
            <span class="as-list-copy">
              <span class="as-list-name">{{ row.content }}</span>
              <span class="as-list-meta">{{ row.layer }} · {{ row.scope }}</span>
            </span>
            <button class="as-link" @click="removeMemory(row)">{{ t('Delete') }}</button>
          </div>
          <p v-if="!memories.length" class="as-empty">
            {{ memoryScope.trim() ? t('No memories for this scope.') : t('Enter a scope to load its memories.') }}
          </p>
        </div>
      </aside>

      <section class="as-pane as-detail">
        <header class="as-detail-head">
          <div class="as-detail-title">
            <h3>{{ t('Add memory') }}</h3>
            <p>{{ t('A self-contained sentence. It is injected into later turns in this scope.') }}</p>
          </div>
        </header>
        <div class="as-form as-form-pad">
          <label class="as-field">
            <span>{{ t('Content') }}</span>
            <textarea v-model="memoryContent" class="as-textarea" rows="6"></textarea>
          </label>
          <label class="as-switch">
            <input v-model="memoryPinned" type="checkbox" />
            <span class="as-switch-track"><span class="as-switch-thumb"></span></span>
            <span>{{ t('Pin to the top') }}</span>
          </label>
          <div>
            <button
              class="btn btn-sm btn-primary"
              :disabled="savingMemory || !memoryScope.trim() || !memoryContent.trim()"
              @click="addMemory"
            >
              {{ savingMemory ? t('Saving…') : t('Save memory') }}
            </button>
          </div>
        </div>
      </section>
    </div>

    <!-- ── Learning journey ─────────────────────────────────────── -->
    <section v-else-if="view === 'learning'" class="as-pane as-detail as-journey-pane as-journey-single">
      <header class="as-detail-head">
        <div class="as-detail-title">
          <h3>{{ t('Learning journey') }}</h3>
          <p>{{ t('Lessons and proposals grow from work, corrections and failures. Click a node to inspect it.') }}</p>
        </div>
        <div class="as-detail-actions">
          <span class="badge" :class="learning?.auto_apply ? 'green' : 'gray'">
            {{ learning?.auto_apply ? t('Auto-apply on') : t('Approval required') }}
          </span>
          <button class="btn btn-xs" @click="lessonModalOpen = true">+ {{ t('Add a lesson') }}</button>
        </div>
      </header>

      <div class="as-journey-toolbar as-journey-toolbar-top">
        <div class="as-journey-filters">
          <button
            v-for="item in JOURNEY_FILTERS"
            :key="item.key"
            class="as-journey-chip"
            :class="{ active: journeyFilter === item.key }"
            @click="journeyFilter = item.key"
          >{{ t(item.label) }}</button>
        </div>
        <select v-model="journeyStatus" class="select-sm">
          <option value="">{{ t('All statuses') }}</option>
          <option value="active">{{ t('Active') }}</option>
          <option value="proposed">{{ t('Proposed') }}</option>
          <option value="applied">{{ t('Applied') }}</option>
          <option value="rejected">{{ t('Rejected') }}</option>
        </select>
        <span class="as-journey-stats">
          {{ t('success') }} {{ outcomeCount('success') }} ·
          {{ t('partial') }} {{ outcomeCount('partial') }} ·
          {{ t('failure') }} {{ outcomeCount('failure') }}
        </span>
        <span class="as-spacer"></span>
        <span class="as-journey-legend-inline">
          <span><i class="as-journey-dot" style="background: #2b6cb0"></i>{{ t('Lesson') }}</span>
          <span><i class="as-journey-dot" style="background: #6b46c1"></i>{{ t('Preference') }}</span>
          <span><i class="as-journey-dot" style="background: #d97706"></i>{{ t('Proposal') }}</span>
          <span><i class="as-journey-dot" style="background: #2f855a"></i>{{ t('Success') }}</span>
          <span><i class="as-journey-dot" style="background: #c53030"></i>{{ t('Failure') }}</span>
        </span>
      </div>

      <div class="as-journey-scroll">
        <svg
          class="as-journey-svg"
          :viewBox="`0 0 ${journey.width} ${journey.height}`"
          :style="{ width: journey.width + 'px', height: journey.height + 'px' }"
        >
          <g class="as-journey-lanes">
            <g v-for="(lane, index) in journey.lanes" :key="lane.key">
              <text x="14" :y="38 + index * 64">{{ t(lane.label) }}</text>
              <line x1="92" :y1="38 + index * 64" :x2="journey.width - 24" :y2="38 + index * 64" />
            </g>
          </g>
          <g class="as-journey-edges">
            <path
              v-for="edge in journey.edges"
              :key="edge.id"
              :d="edgePath(edge)"
              :class="[edge.kind, { hot: isEdgeHot(edge) }]"
            />
          </g>
          <g class="as-journey-nodes">
            <g
              v-for="node in journey.nodes"
              :key="node.id"
              class="as-journey-node"
              :class="[node.type, node.status, { selected: selectedJourneyId === node.id }]"
              :transform="`translate(${node.x}, ${node.y})`"
              role="button"
              tabindex="0"
              @click="selectJourney(node)"
              @keydown.enter="selectJourney(node)"
            >
              <title>{{ node.label }} — {{ node.detail }}</title>
              <rect
                v-if="node.type === 'proposal' || node.type === 'skill'"
                x="-7"
                y="-7"
                width="14"
                height="14"
                rx="3"
                :fill="node.color"
                :stroke="node.color"
              />
              <path
                v-else-if="node.type === 'preference'"
                d="M 0 -8 L 8 0 L 0 8 L -8 0 Z"
                :fill="node.color"
                :stroke="node.color"
              />
              <circle
                v-else
                :r="node.radius"
                :fill="node.color"
                :stroke="node.color"
              />
              <text y="20" text-anchor="middle">{{ node.label }}</text>
            </g>
          </g>
          <g class="as-journey-dates">
            <text
              v-for="tick in journeyDateTicks()"
              :key="`${tick.x}-${tick.label}`"
              :x="tick.x"
              :y="journey.height - 10"
              text-anchor="middle"
            >{{ tick.label }}</text>
          </g>
        </svg>
        <p v-if="!journey.nodes.length" class="as-empty as-journey-empty">
          {{ t('No learning yet. Work with the assistant, correct it, or run a long task.') }}
        </p>
      </div>

      <div v-if="journey.selected" class="as-journey-detail">
        <div class="as-journey-detail-head">
          <span class="as-journey-kind">{{ journey.selected.type }}</span>
          <span class="as-journey-status">{{ journey.selected.status }}</span>
          <span class="as-spacer"></span>
          <span class="as-hint">{{ journeyDate(journey.selected) }}</span>
          <button class="as-link" :aria-label="t('Close')" @click="selectedJourneyId = ''">×</button>
        </div>
        <div v-if="journey.selected.scope" class="as-journey-scope mono">
          {{ journey.selected.scope }}
        </div>
        <div v-if="journey.selected.confidence" class="as-hint">
          {{ t('Confidence') }} {{ Math.round(journey.selected.confidence * 100) }}%
        </div>
        <div class="as-journey-detail-body">{{ journey.selected.detail }}</div>
        <div v-if="journey.selected.episode" class="as-journey-episode">
          <div v-if="journey.selected.episode.feedback_note" class="as-hint">
            {{ journey.selected.episode.feedback_note }}
          </div>
          <div v-if="journey.selected.episode.signals" class="as-journey-signals">
            {{ t('Signals') }}:
            {{ Object.entries(journey.selected.episode.signals).map(([k, v]) => `${k}=${String(v)}`).join(' · ') }}
          </div>
        </div>
        <div
          v-if="journey.selected.lesson && journey.selected.lesson.status === 'proposed'"
          class="as-journey-actions"
        >
          <button
            class="btn btn-xs"
            :disabled="decidingLesson === journey.selected.lesson.id"
            @click="decideSelected(false)"
          >{{ t('Reject') }}</button>
          <button
            class="btn btn-xs btn-primary"
            :disabled="decidingLesson === journey.selected.lesson.id"
            @click="decideSelected(true)"
          >{{ t('Approve') }}</button>
        </div>
      </div>
      <p v-else class="as-empty">{{ t('Click a node to inspect the lesson, proposal or episode.') }}</p>
    </section>

    <!-- ── Schedules ──────────────────────────────────────────────── -->
    <div v-else-if="view === 'schedules'" class="as-split">
      <aside class="as-pane as-side">
        <div class="as-side-head">
          <h3>{{ t('Schedules') }}</h3>
          <button class="btn btn-xs" @click="newTrigger">+ {{ t('New schedule') }}</button>
        </div>
        <p class="as-side-note">
          {{ t('A prompt on an interval. Each run is a normal turn in its own session.') }}
        </p>
        <div class="as-list">
          <div v-for="row in triggers" :key="row.trigger_id" class="as-list-item as-doc-item">
            <span class="as-status-dot" :class="{ on: row.enabled }"></span>
            <span class="as-list-copy">
              <span class="as-list-name">{{ row.scope }}</span>
              <span class="as-list-meta">
                {{ t('every {n} min', { n: row.every_minutes }) }} ·
                {{ row.last_run_at ? t('last run') + ' ' + row.last_run_at.slice(0, 16) : t('never run') }}
              </span>
            </span>
            <button class="as-link" @click="runTrigger(row)">{{ t('Run') }}</button>
            <button class="as-link" @click="editTrigger(row)">{{ t('Edit') }}</button>
            <button class="as-link" @click="removeTrigger(row)">{{ t('Delete') }}</button>
          </div>
          <p v-if="!triggers.length" class="as-empty">{{ t('No schedules yet.') }}</p>
        </div>
      </aside>

      <section class="as-pane as-detail">
        <template v-if="triggerEditor">
          <header class="as-detail-head">
            <div class="as-detail-title">
              <h3>{{ triggerEditor.trigger_id ? t('Edit schedule') : t('New schedule') }}</h3>
            </div>
            <div class="as-detail-actions">
              <button class="btn btn-xs" @click="triggerEditor = null">{{ t('Cancel') }}</button>
              <button
                class="btn btn-sm btn-primary"
                :disabled="savingTrigger || !triggerEditor.scope || !triggerEditor.prompt"
                @click="saveTrigger"
              >{{ savingTrigger ? t('Saving…') : t('Save schedule') }}</button>
            </div>
          </header>
          <div class="as-form as-form-pad">
            <label class="as-field">
              <span>{{ t('Scope') }}</span>
              <input
                v-model="triggerEditor.scope"
                class="param-input mono"
                :placeholder="t('strategy:<id> or chart:<market>:<symbol>')"
              />
            </label>
            <label class="as-field">
              <span>{{ t('Prompt') }}</span>
              <textarea v-model="triggerEditor.prompt" class="as-textarea" rows="8"></textarea>
            </label>
            <div class="as-grid">
              <label class="as-field">
                <span>{{ t('Every (minutes)') }}</span>
                <input
                  v-model.number="triggerEditor.every_minutes"
                  type="number"
                  min="15"
                  max="10080"
                  class="param-input"
                />
              </label>
              <label class="as-field">
                <span>{{ t('Model') }}</span>
                <select v-model="triggerEditor.model_key" class="select-sm wide">
                  <option value="">{{ t('default') }}</option>
                  <option v-for="model in models" :key="model.model_key" :value="model.model_key">
                    {{ model.label || model.model_key }}
                  </option>
                </select>
              </label>
              <label class="as-field">
                <span>{{ t('Interval') }}</span>
                <select v-model="triggerEditor.interval" class="select-sm wide">
                  <option value="1d">{{ t('Daily') }}</option>
                  <option value="1H">1H</option>
                  <option value="30m">30m</option>
                  <option value="15m">15m</option>
                  <option value="5m">5m</option>
                  <option value="1m">1m</option>
                  <option value="1w">1w</option>
                  <option value="4H">4H</option>
                </select>
              </label>
            </div>
            <label class="as-switch">
              <input v-model="triggerEditor.enabled" type="checkbox" />
              <span class="as-switch-track"><span class="as-switch-thumb"></span></span>
              <span>{{ triggerEditor.enabled ? t('Enabled') : t('Disabled') }}</span>
            </label>
          </div>
        </template>
        <p v-else class="as-empty">{{ t('Pick a schedule or create one.') }}</p>
      </section>
    </div>

    <!-- ── Usage ──────────────────────────────────────────────────── -->
    <section v-else-if="view === 'usage'" class="as-pane as-detail">
      <header class="as-detail-head">
        <div class="as-detail-title">
          <h3>{{ t('Usage') }}</h3>
          <p>{{ t('Tokens, cost and latency recorded for this project.') }}</p>
        </div>
        <div class="as-detail-actions">
          <select v-model.number="usageDays" class="select-sm">
            <option :value="7">{{ t('Last 7 days') }}</option>
            <option :value="30">{{ t('Last 30 days') }}</option>
            <option :value="90">{{ t('Last 90 days') }}</option>
          </select>
          <button class="btn btn-xs" :disabled="usageLoading" @click="loadUsage">
            {{ usageLoading ? t('Loading…') : t('Refresh') }}
          </button>
        </div>
      </header>

      <div v-if="usage" class="as-form as-form-pad">
        <div class="as-stat-row">
          <div class="as-stat"><span>{{ t('Turns') }}</span><strong>{{ usage.totals.turns || 0 }}</strong></div>
          <div class="as-stat"><span>{{ t('Failed') }}</span><strong>{{ usage.totals.failed || 0 }}</strong></div>
          <div class="as-stat"><span>{{ t('Tokens') }}</span><strong>{{ Number(usage.totals.total_tokens || 0).toLocaleString() }}</strong></div>
          <div class="as-stat"><span>{{ t('Cost (USD)') }}</span><strong>${{ Number(usage.totals.cost_usd || 0).toFixed(4) }}</strong></div>
          <div class="as-stat"><span>{{ t('Avg latency') }}</span><strong>{{ Math.round(Number(usage.totals.avg_latency_ms || 0)) }} ms</strong></div>
        </div>

        <h4 class="as-subhead">{{ t('By agent and model') }}</h4>
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Agent') }}</th>
              <th>{{ t('Model') }}</th>
              <th>{{ t('Turns') }}</th>
              <th>{{ t('Failed') }}</th>
              <th>{{ t('Tokens') }}</th>
              <th>{{ t('Cost') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in usage.by_model" :key="`${row.agent_key}-${row.model}`">
              <td>{{ row.agent_key }}</td>
              <td class="mono">{{ row.model }}</td>
              <td>{{ row.turns }}</td>
              <td>{{ row.failed }}</td>
              <td>{{ Number(row.total_tokens).toLocaleString() }}</td>
              <td>${{ Number(row.cost_usd).toFixed(4) }}</td>
            </tr>
            <tr v-if="!usage.by_model.length">
              <td colspan="6" class="empty">{{ t('No usage recorded yet.') }}</td>
            </tr>
          </tbody>
        </table>

        <h4 class="as-subhead">{{ t('By day') }}</h4>
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Day') }}</th>
              <th>{{ t('Turns') }}</th>
              <th>{{ t('Tokens') }}</th>
              <th>{{ t('Cost') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in usage.by_day" :key="row.day">
              <td>{{ row.day }}</td>
              <td>{{ row.turns }}</td>
              <td>{{ Number(row.total_tokens).toLocaleString() }}</td>
              <td>${{ Number(row.cost_usd).toFixed(4) }}</td>
            </tr>
            <tr v-if="!usage.by_day.length">
              <td colspan="4" class="empty">{{ t('No usage recorded yet.') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- ── General ────────────────────────────────────────────────── -->
    <section v-else-if="view === 'general'" class="as-pane as-detail as-single">
      <header class="as-detail-head">
        <div class="as-detail-title">
          <h3>{{ t('General') }}</h3>
          <p>{{ t('These defaults apply to every agent unless the agent overrides them.') }}</p>
        </div>
        <div class="as-detail-actions">
          <button class="btn btn-sm btn-primary" :disabled="savingGlobal" @click="saveGlobal">
            {{ savingGlobal ? t('Saving…') : t('Save') }}
          </button>
        </div>
      </header>

      <div class="as-form as-form-pad">
        <div class="as-grid">
          <label class="as-field">
            <span>{{ t('Default model') }}</span>
            <select v-model="globalSettings.default_model_key" class="select-sm wide">
              <option v-for="model in models" :key="model.model_key" :value="model.model_key">
                {{ model.label || model.model_key }}
              </option>
            </select>
            <span class="as-hint">
              {{ t('Used by the chat window when an agent has no model of its own.') }}
            </span>
          </label>
          <label class="as-field">
            <span>{{ t('Max steps') }}</span>
            <input
              v-model.number="globalSettings.max_steps"
              type="number"
              min="1"
              max="40"
              class="param-input"
            />
          </label>
          <label class="as-field">
            <span>{{ t('Turn timeout (s)') }}</span>
            <input
              v-model.number="globalSettings.turn_timeout"
              type="number"
              min="30"
              max="3600"
              class="param-input"
            />
          </label>
          <label class="as-field">
            <span>{{ t('Monthly token budget') }}</span>
            <input
              v-model.number="globalSettings.monthly_token_budget"
              type="number"
              min="0"
              class="param-input"
            />
            <span class="as-hint">{{ t('0 = unlimited. Checked before a turn is queued.') }}</span>
          </label>
        </div>
      </div>
    </section>
  </div>

  <AfModal
    v-if="lessonModalOpen"
    :title="t('Add a lesson')"
    size="md"
    @close="closeLessonModal"
  >
    <div class="as-form">
      <div class="as-grid">
        <label class="as-field">
          <span>{{ t('Kind') }}</span>
          <select v-model="lessonDraft.kind" class="select-sm wide">
            <option value="lesson">{{ t('Lesson') }}</option>
            <option value="preference">{{ t('Preference') }}</option>
          </select>
        </label>
        <label class="as-field">
          <span>{{ t('Layer') }}</span>
          <select v-model="lessonDraft.layer" class="select-sm wide">
            <option value="project">{{ t('Project') }}</option>
            <option value="module">{{ t('Module') }}</option>
            <option value="session">{{ t('Session') }}</option>
          </select>
        </label>
      </div>
      <label class="as-field">
        <span>{{ t('Scope') }}</span>
        <input
          v-model="lessonDraft.scope"
          class="param-input mono"
          :placeholder="t('strategy:<id> or chart:<market>:<symbol> (empty = whole project)')"
        />
      </label>
      <label class="as-field">
        <span>{{ t('Content') }}</span>
        <textarea v-model="lessonDraft.content" class="as-textarea" rows="6"></textarea>
      </label>
      <label class="as-field">
        <span>{{ t('Confidence') }}</span>
        <input
          v-model.number="lessonDraft.confidence"
          type="number"
          min="0"
          max="1"
          step="0.05"
          class="param-input"
        />
      </label>
      <div class="as-detail-actions">
        <button class="btn btn-xs" @click="closeLessonModal">{{ t('Cancel') }}</button>
        <button
          class="btn btn-sm btn-primary"
          :disabled="savingLesson || !lessonDraft.content.trim()"
          @click="addLesson"
        >{{ savingLesson ? t('Saving…') : t('Save lesson') }}</button>
      </div>
    </div>
  </AfModal>

  <AfModal
    v-if="agentVersionOpen"
    :title="t('Agent versions')"
    size="md"
    @close="agentVersionOpen = false"
  >
    <div class="as-version-list">
      <div v-for="row in agentVersions" :key="row.id" class="as-version-row">
        <div class="as-version-copy">
          <strong>v{{ row.version }}</strong>
          <span>{{ row.note || t('updated') }}</span>
          <span class="as-hint">
            {{ row.created_at?.slice(0, 19) }} · {{ row.origin || 'ui' }}
          </span>
        </div>
        <button
          class="btn btn-xs"
          :disabled="restoringVersion === row.version"
          @click="restoreVersion(row.version)"
        >{{ restoringVersion === row.version ? t('Restoring…') : t('Restore') }}</button>
      </div>
      <p v-if="!agentVersions.length" class="as-empty">{{ t('No versions yet.') }}</p>
    </div>
  </AfModal>
</template>

<style scoped>
.assistant-settings {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

/* ── Top section tabs ──────────────────────────────────────────── */
.as-nav {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
  padding: 5px 10px;
}
.as-tabs { display: flex; gap: 2px; flex-wrap: wrap; }
.as-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 11px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text2);
  font-size: 12px;
  cursor: pointer;
}
.as-tab:hover { background: var(--hover); color: var(--text); }
.as-tab.active { background: var(--selected-bg); color: var(--primary); font-weight: 600; }
.as-tab-count {
  font-size: 10px;
  line-height: 15px;
  padding: 0 5px;
  border-radius: 8px;
  background: var(--hover);
  color: var(--text2);
}
.as-tab.active .as-tab-count {
  background: color-mix(in srgb, var(--primary) 14%, transparent);
  color: var(--primary);
}
.as-nav-meta {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--text2);
}
.as-nav-meta strong { color: var(--text); font-weight: 600; }

/* ── Master / detail split ─────────────────────────────────────── */
.as-split {
  display: grid;
  grid-template-columns: 270px minmax(0, 1fr);
  gap: 12px;
  align-items: start;
}
.as-pane {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
}
.as-side { padding: 10px; }
.as-side-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 2px 4px 6px;
}
.as-side-head h3 { margin: 0; font-size: 12px; font-weight: 600; }
.as-count {
  font-size: 10px;
  line-height: 15px;
  padding: 0 6px;
  border-radius: 8px;
  background: var(--hover);
  color: var(--text2);
}
.as-head-actions { display: flex; align-items: center; gap: 6px; }
.as-embed {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 0 0 10px;
}
.as-spacer { flex: 1; }
.as-doc-item { cursor: default; align-items: center; }
.as-doc-item:hover { background: var(--hover); }
.as-stat-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  gap: 10px;
}
.as-stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 9px 10px;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: var(--bg);
  font-size: 10.5px;
  color: var(--text2);
}
.as-stat strong { font-size: 16px; color: var(--text); font-weight: 600; }
.as-subhead { margin: 8px 0 0; font-size: 12px; color: var(--text); }
.as-version-list { display: flex; flex-direction: column; gap: 6px; }
.as-version-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
}
.as-version-copy { display: flex; flex-direction: column; gap: 2px; font-size: 11.5px; }
.as-side-note {
  padding: 0 4px 8px;
  font-size: 10.5px;
  line-height: 1.45;
  color: var(--text2);
}
.as-list { display: flex; flex-direction: column; gap: 2px; }
.as-list-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  width: 100%;
  padding: 8px 9px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  text-align: left;
  cursor: pointer;
  color: var(--text);
}
.as-list-item:hover { background: var(--hover); }
.as-list-item.active {
  border-color: color-mix(in srgb, var(--primary) 45%, var(--border));
  background: var(--selected-bg);
}
.as-status-dot {
  flex: none;
  width: 7px;
  height: 7px;
  margin-top: 5px;
  border-radius: 50%;
  background: #d1d5db;
}
.as-status-dot.on { background: var(--green); }
.as-list-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
.as-list-name {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  font-weight: 600;
  min-width: 0;
}
.as-list-meta {
  font-size: 10.5px;
  color: var(--text2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.as-badges { display: flex; gap: 4px; margin-top: 2px; }
.as-badges .badge { font-size: 9.5px; padding: 1px 5px; }
.as-star { color: #d68910; }

/* ── Detail pane ───────────────────────────────────────────────── */
.as-detail { padding: 14px 18px 18px; min-width: 0; min-height: 420px; }
.as-single { max-width: 760px; min-height: 0; }
.as-detail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding-bottom: 12px;
}
.as-detail-title { min-width: 0; }
.as-detail-title h3 { margin: 0 0 2px; font-size: 15px; font-weight: 600; }
.as-detail-title p {
  margin: 0;
  font-size: 11.5px;
  color: var(--text2);
  overflow-wrap: anywhere;
}
.as-detail-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.as-dirty { font-size: 10.5px; color: var(--amber); white-space: nowrap; }

/* Inner tabs */
.as-subtabs {
  display: flex;
  gap: 2px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 14px;
  flex-wrap: wrap;
}
.as-subtab {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 7px 12px;
  border: none;
  border-bottom: 2px solid transparent;
  background: transparent;
  color: var(--text2);
  font-size: 11.5px;
  cursor: pointer;
}
.as-subtab:hover { color: var(--text); }
.as-subtab.active {
  color: var(--primary);
  border-bottom-color: var(--primary);
  font-weight: 600;
}
.as-subtab-count {
  font-size: 9.5px;
  line-height: 14px;
  padding: 0 5px;
  border-radius: 7px;
  background: var(--hover);
  color: var(--text2);
}
.as-subtab.active .as-subtab-count {
  background: color-mix(in srgb, var(--primary) 14%, transparent);
  color: var(--primary);
}

/* ── Forms ─────────────────────────────────────────────────────── */
.as-form { display: flex; flex-direction: column; gap: 12px; }
.as-form-pad { padding-top: 12px; }
.as-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 12px 14px;
}
.as-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  font-size: 11.5px;
  color: var(--text2);
}
.as-field > span:first-child { font-weight: 500; color: var(--text2); }
.as-field-inline { flex-direction: row; align-items: center; gap: 6px; width: auto; }
.as-field-inline .param-input { width: 84px; }
.as-hint { font-size: 10.5px; line-height: 1.45; color: var(--text2); }
.as-hint-bad { color: var(--red); }
.as-textarea {
  width: 100%;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--card);
  color: var(--text);
  font-family: inherit;
  font-size: 12px;
  line-height: 1.55;
  padding: 8px;
  resize: vertical;
  outline: none;
}
.as-textarea:focus { border-color: var(--primary); box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.12); }
.as-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 12px;
  border-top: 1px dashed var(--border);
}
.as-section-head h4 { margin: 0; font-size: 12px; font-weight: 600; color: var(--text); }
.as-inline-row { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }
.as-check { display: flex; align-items: center; gap: 6px; font-size: 11.5px; color: var(--text); }
.as-input-row { display: flex; align-items: center; gap: 6px; }
.as-input-row .param-input { flex: 1; min-width: 0; }
.as-input-row .btn { flex: none; white-space: nowrap; }
.as-search { max-width: 280px; }
.as-toolbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }

/* ── Switch ────────────────────────────────────────────────────── */
.as-switch {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 11.5px;
  color: var(--text2);
  cursor: pointer;
  user-select: none;
}
.as-switch input { position: absolute; opacity: 0; pointer-events: none; }
.as-switch-track {
  position: relative;
  flex: none;
  width: 30px;
  height: 17px;
  border-radius: 9px;
  background: #d1d5db;
  transition: background 0.15s;
}
.as-switch-thumb {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 13px;
  height: 13px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.2);
  transition: transform 0.15s;
}
.as-switch input:checked + .as-switch-track { background: var(--primary); }
.as-switch input:checked + .as-switch-track .as-switch-thumb { transform: translateX(13px); }

/* ── Tool / skill options ──────────────────────────────────────── */
.as-group { padding-top: 10px; border-top: 1px dashed var(--border); }
.as-group:first-of-type { padding-top: 0; border-top: none; }
.as-group-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
  font-size: 11px;
  font-weight: 600;
  color: var(--text);
}
.as-group-count { font-weight: 400; color: var(--text2); }
.as-group-actions { margin-left: auto; display: flex; gap: 2px; }
.as-link {
  border: none;
  background: none;
  padding: 0 2px;
  color: var(--primary);
  font-size: 10.5px;
  cursor: pointer;
}
.as-link:hover { text-decoration: underline; }
.as-options {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
  gap: 2px 8px;
}
.as-options-wide { grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); }
.as-option {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  padding: 6px 7px;
  border: 1px solid transparent;
  border-radius: 6px;
  font-size: 11.5px;
  cursor: pointer;
  min-width: 0;
}
.as-option:hover { background: var(--hover); }
.as-option input { margin-top: 2px; flex: none; }
.as-option-wide { align-items: flex-start; }
.as-option-copy { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.as-option-name { color: var(--text); overflow-wrap: anywhere; }
.as-option-code { font-family: var(--mono); font-size: 9.5px; color: var(--text2); }
.as-option-desc {
  font-size: 10.5px;
  line-height: 1.4;
  color: var(--text2);
  overflow-wrap: anywhere;
}

/* ── Status / empty ────────────────────────────────────────────── */
.as-test {
  margin-top: 10px;
  padding: 8px 10px;
  border-radius: 6px;
  font-size: 11.5px;
  overflow-wrap: anywhere;
}
.as-test.ok { background: #ecfdf5; color: #137333; }
.as-test.bad { background: #fef2f2; color: #b03a37; }
.as-empty {
  padding: 18px 8px;
  text-align: center;
  font-size: 11.5px;
  color: var(--text2);
}


/* ── Learning journey ──────────────────────────────────────────── */
.as-journey-single { display: flex; flex-direction: column; gap: 8px; }
.as-journey-toolbar-top { flex-wrap: wrap; gap: 8px 10px; }
.as-journey-toolbar-top .as-journey-filters { margin: 0; }
.as-journey-stats { font-size: 10.5px; color: var(--text2); white-space: nowrap; }
.as-journey-legend-inline {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  font-size: 10px;
  color: var(--text2);
}

.as-journey-split { grid-template-columns: 232px minmax(0, 1fr); }
.as-journey-pane { display: flex; flex-direction: column; gap: 8px; padding: 12px; }
.as-journey-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 10.5px;
  color: var(--text2);
}
.as-journey-scroll {
  position: relative;
  overflow: auto;
  min-height: 420px;
  max-height: 62vh;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg);
}
.as-journey-svg { display: block; }
.as-journey-lanes text { font-size: 9.5px; fill: var(--text2); }
.as-journey-lanes line { stroke: var(--border); stroke-dasharray: 2 5; opacity: 0.8; }
.as-journey-edges path {
  fill: none;
  stroke: color-mix(in srgb, var(--text2) 45%, transparent);
  stroke-width: 1;
  opacity: 0.45;
  transition: opacity 0.15s, stroke 0.15s;
}
.as-journey-edges path.sequence { stroke-dasharray: 3 4; opacity: 0.3; }
.as-journey-edges path.skill { stroke: #0f766e; }
.as-journey-edges path.evidence { stroke: #2b6cb0; }
.as-journey-edges path.hot { opacity: 0.95; stroke-width: 1.6; }
.as-journey-node { cursor: pointer; outline: none; }
.as-journey-node text {
  font-size: 9px;
  fill: var(--text2);
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.12s;
}
.as-journey-node:hover text,
.as-journey-node.selected text,
.as-journey-node:focus text { opacity: 1; }
.as-journey-node circle,
.as-journey-node rect,
.as-journey-node path { stroke-width: 1.4; }
.as-journey-node.selected circle,
.as-journey-node.selected rect,
.as-journey-node.selected path {
  stroke: var(--text);
  stroke-width: 2.2;
}
.as-journey-node.rejected { opacity: 0.4; }
.as-journey-node.episode circle { opacity: 0.9; }
.as-journey-dates text { font-size: 9px; fill: var(--text2); opacity: 0.8; }
.as-journey-empty {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  pointer-events: none;
}
.as-journey-filters { display: flex; flex-wrap: wrap; gap: 4px; margin: 8px 0; }
.as-journey-chip {
  border: 1px solid var(--border);
  border-radius: 999px;
  background: transparent;
  color: var(--text2);
  font: inherit;
  font-size: 10px;
  padding: 2px 8px;
  cursor: pointer;
}
.as-journey-chip:hover { background: var(--hover); color: var(--text); }
.as-journey-chip.active { background: var(--primary); border-color: var(--primary); color: #fff; }
.as-journey-legend {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px 8px;
  margin: 8px 0;
  font-size: 10.5px;
  color: var(--text2);
}
.as-journey-dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; margin-right: 4px; }
.as-journey-detail {
  border-top: 1px solid var(--border);
  padding-top: 8px;
  font-size: 11px;
  min-height: 0;
}
.as-journey-detail-head { display: flex; align-items: center; gap: 6px; }
.as-journey-kind,
.as-journey-status {
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 1px 7px;
  font-size: 9.5px;
  color: var(--text2);
  text-transform: capitalize;
}
.as-journey-scope { margin-top: 4px; font-size: 10px; color: var(--text2); }
.as-journey-detail-body {
  margin-top: 5px;
  max-height: 160px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  line-height: 1.5;
  color: var(--text);
}
.as-journey-episode { margin-top: 5px; color: var(--text2); }
.as-journey-signals { font-size: 10px; margin-top: 3px; }
.as-journey-actions { display: flex; justify-content: flex-end; gap: 6px; margin-top: 8px; }

@media (max-width: 960px) {
  .as-split { grid-template-columns: minmax(0, 1fr); }
  .as-journey-split { grid-template-columns: minmax(0, 1fr); }
  .as-detail { min-height: 0; }
  .as-nav-meta { margin-left: 0; }
}
</style>
