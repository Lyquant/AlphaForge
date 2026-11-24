<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import AfModal from '../AfModal.vue'
import { t } from '../../i18n'
import { backtestApi, type BacktestRun } from '../../services/backtest'
import { strategiesApi, type StrategyRow } from '../../services/strategies'
import type { IndicatorDef } from '../../types'

const props = defineProps<{
  catalog: IndicatorDef[]
  categories: { key: string; label: string }[]
  activeKeys: string[]
  market: string
  interval: string
  customTotal: number
  runState: Record<string, { busy: boolean; progress: number; error: string }>
  initialTab?: 'all' | 'indicators' | 'custom' | 'strategies'
}>()

const emit = defineEmits<{
  close: []
  addIndicator: [key: string]
  attachStrategy: [payload: {
    runId: string
    runName: string
    sourceId: string
    strategyName: string
    market: string
  }]
  createCustom: []
  manageIndicators: []
  openTradingView: []
  runBacktest: [payload: {
    strategyId: string
    strategyName: string
    market: string
    start: string
    end: string
    cash: number
    name: string
  }]
}>()

const FAV_KEY = 'alphaforge.indicators.favorites'
const RECENT_KEY = 'alphaforge.indicators.recent'

function loadList(key: string): string[] {
  try {
    const raw = JSON.parse(localStorage.getItem(key) || '[]')
    return Array.isArray(raw) ? raw.filter((item) => typeof item === 'string') : []
  } catch {
    return []
  }
}

function saveList(key: string, value: string[]) {
  try {
    localStorage.setItem(key, JSON.stringify(value.slice(0, 24)))
  } catch {
    /* storage can be unavailable */
  }
}

const tab = ref<'all' | 'indicators' | 'custom' | 'strategies'>(props.initialTab || 'all')
const query = ref('')
const category = ref('')
const favorites = ref<string[]>(loadList(FAV_KEY))
const recents = ref<string[]>(loadList(RECENT_KEY))

const strategies = ref<StrategyRow[]>([])
const strategiesLoading = ref(false)
const strategiesError = ref('')
const expanded = ref('')
const runs = reactive<Record<string, BacktestRun[]>>({})
const runsLoading = reactive<Record<string, boolean>>({})
const runForms = reactive<Record<string, { start: string; end: string; cash: number; name: string }>>({})

const categoryOptions = computed(() => {
  const seen = new Map<string, string>()
  for (const item of props.catalog) {
    if (!seen.has(item.category)) {
      const row = props.categories.find((entry) => entry.key === item.category)
      seen.set(item.category, row?.label || item.category)
    }
  }
  return [...seen.entries()].map(([key, label]) => ({ key, label }))
})

function categoryLabel(key: string) {
  if (!key) return t('All')
  const row = props.categories.find((entry) => entry.key === key)
  return row?.label || key
}

function isCustom(item: IndicatorDef) {
  return Boolean(item.custom) || item.source === 'python' || item.key.startsWith('custom:')
}

const filtered = computed(() => {
  const needle = query.value.trim().toLowerCase()
  return props.catalog
    .filter((item) => {
      if (tab.value === 'custom' && !isCustom(item)) return false
      if (tab.value === 'indicators' && isCustom(item)) return false
      if (category.value && item.category !== category.value) return false
      if (!needle) return true
      return [item.label, item.key, item.description, item.formula, item.category]
        .join(' ')
        .toLowerCase()
        .includes(needle)
    })
    .sort((a, b) => {
      const fav = Number(favorites.value.includes(b.key)) - Number(favorites.value.includes(a.key))
      if (fav) return fav
      return `${a.category}:${a.label}`.localeCompare(`${b.category}:${b.label}`)
    })
})

const filteredStrategies = computed(() => {
  const needle = query.value.trim().toLowerCase()
  if (!needle) return strategies.value
  return strategies.value.filter((row) =>
    [row.strategy_name, row.strategy_id, row.description, row.universe, row.market]
      .join(' ')
      .toLowerCase()
      .includes(needle),
  )
})

const recentDefs = computed(() =>
  recents.value
    .map((key) => props.catalog.find((item) => item.key === key))
    .filter((item): item is IndicatorDef => Boolean(item))
    .slice(0, 8),
)

function countActive(key: string) {
  return props.activeKeys.filter((item) => item === key).length
}

function addIndicator(key: string) {
  emit('addIndicator', key)
  recents.value = [key, ...recents.value.filter((item) => item !== key)].slice(0, 12)
  saveList(RECENT_KEY, recents.value)
}

function toggleFavorite(key: string) {
  favorites.value = favorites.value.includes(key)
    ? favorites.value.filter((item) => item !== key)
    : [...favorites.value, key]
  saveList(FAV_KEY, favorites.value)
}

async function loadStrategies() {
  strategiesLoading.value = true
  strategiesError.value = ''
  try {
    const res: any = await strategiesApi.list({ market: props.market, limit: 500 })
    strategies.value = res?.strategies || []
  } catch (e: any) {
    strategiesError.value = e?.response?.data?.detail || t('Could not load strategies')
  } finally {
    strategiesLoading.value = false
  }
}

function isoDaysAgo(days: number) {
  const stamp = new Date()
  stamp.setDate(stamp.getDate() - days)
  return stamp.toISOString().slice(0, 10)
}

function formFor(id: string) {
  if (!runForms[id]) {
    runForms[id] = { start: isoDaysAgo(730), end: isoDaysAgo(0), cash: 1_000_000, name: '' }
  }
  return runForms[id]
}

function stateFor(id: string) {
  return props.runState[id] || { busy: false, progress: 0, error: '' }
}

function attachBlocker(row: StrategyRow) {
  if (props.interval !== '1d') return t('Strategy overlays require a 1d chart')
  if (row.market !== props.market) return t('Strategy market does not match this chart')
  return ''
}

async function toggleStrategy(row: StrategyRow) {
  const id = row.strategy_id
  expanded.value = expanded.value === id ? '' : id
  formFor(id)
  if (expanded.value && !runs[id] && !runsLoading[id]) {
    runsLoading[id] = true
    try {
      const res: any = await backtestApi.runs(20, id)
      runs[id] = (res?.runs || []).filter((run: BacktestRun) => run.status === 'completed')
    } catch {
      runs[id] = []
    } finally {
      runsLoading[id] = false
    }
  }
}

function attach(row: StrategyRow, run: BacktestRun) {
  emit('attachStrategy', {
    runId: run.run_id,
    runName: run.name || run.run_id,
    sourceId: row.strategy_id,
    strategyName: row.strategy_name,
    market: row.market,
  })
}

function startRun(row: StrategyRow) {
  const form = formFor(row.strategy_id)
  emit('runBacktest', {
    strategyId: row.strategy_id,
    strategyName: row.strategy_name,
    market: row.market,
    start: form.start,
    end: form.end,
    cash: Number(form.cash) || 1_000_000,
    name: form.name,
  })
}

onMounted(() => {
  if (tab.value === 'strategies' || tab.value === 'all') void loadStrategies()
})

watch(tab, (value) => {
  if ((value === 'strategies' || value === 'all') && !strategies.value.length && !strategiesLoading.value) {
    void loadStrategies()
  }
})
</script>

<template>
  <AfModal :title="t('Indicators & strategies')" size="lg" @close="emit('close')">
    <div class="library-top">
      <input
        v-model="query"
        class="param-input wide"
        :placeholder="tab === 'strategies' ? t('Search strategies') : t('Search indicators')"
        autofocus
      />
      <div class="library-tabs">
        <button class="tab-btn" :class="{ active: tab === 'all' }" @click="tab = 'all'">
          {{ t('All indicators') }}
        </button>
        <button class="tab-btn" :class="{ active: tab === 'indicators' }" @click="tab = 'indicators'">
          {{ t('Built-in') }}
        </button>
        <button class="tab-btn" :class="{ active: tab === 'custom' }" @click="tab = 'custom'">
          {{ t('My indicators') }}
        </button>
        <button class="tab-btn" :class="{ active: tab === 'strategies' }" @click="tab = 'strategies'">
          {{ t('Strategies') }}
        </button>
      </div>
    </div>

    <div v-if="tab !== 'strategies' && !query" class="quick-row">
      <span class="sub">{{ t('Favorites') }}</span>
      <span v-if="!favorites.length" class="sub">—</span>
      <button
        v-for="key in favorites"
        :key="`fav-${key}`"
        class="chip-btn"
        @click="addIndicator(key)"
      >
        ★ {{ catalog.find((item) => item.key === key)?.label || key }}
      </button>
    </div>

    <div v-if="tab !== 'strategies' && !query && recentDefs.length" class="quick-row">
      <span class="sub">{{ t('Recent') }}</span>
      <button
        v-for="item in recentDefs"
        :key="`recent-${item.key}`"
        class="chip-btn"
        @click="addIndicator(item.key)"
      >
        {{ item.label }}
      </button>
    </div>

    <div v-if="tab !== 'strategies'" class="category-row">
      <button class="chip-btn" :class="{ active: !category }" @click="category = ''">
        {{ t('All') }}
      </button>
      <button
        v-for="item in categoryOptions"
        :key="item.key"
        class="chip-btn"
        :class="{ active: category === item.key }"
        @click="category = category === item.key ? '' : item.key"
      >
        {{ t(item.label) }}
      </button>
    </div>

    <div v-if="tab !== 'strategies'" class="library-body">
      <div v-if="!filtered.length" class="sub">{{ t('Nothing matches this search.') }}</div>
      <div v-for="item in filtered" :key="item.key" class="library-row">
        <button
          class="star"
          :class="{ on: favorites.includes(item.key) }"
          :title="t('Favorite')"
          @click="toggleFavorite(item.key)"
        >
          {{ favorites.includes(item.key) ? '★' : '☆' }}
        </button>
        <div class="row-text">
          <div class="row-title">
            {{ item.label }}
            <span class="badge gray">{{ categoryLabel(item.category) }}</span>
            <span class="badge">{{ item.panel === 'overlay' ? t('Overlay on price') : t('Own panel') }}</span>
            <span v-if="isCustom(item)" class="badge amber">{{ t('Custom') }}</span>
          </div>
          <div class="sub">{{ item.description || item.formula }}</div>
        </div>
        <button class="btn btn-xs" @click="addIndicator(item.key)">
          {{ countActive(item.key) ? t('Add again') : t('Add') }}
          <span v-if="countActive(item.key)" class="sub">×{{ countActive(item.key) }}</span>
        </button>
      </div>
    </div>

    <div v-else class="library-body">
      <div v-if="strategiesLoading" class="sub">{{ t('Loading strategies…') }}</div>
      <div v-else-if="strategiesError" class="form-error">{{ strategiesError }}</div>
      <div v-else-if="!filteredStrategies.length" class="sub">
        {{ t('No strategies for this market yet.') }}
      </div>
      <div v-for="row in filteredStrategies" :key="row.strategy_id" class="strategy-card">
        <div class="strategy-head" @click="toggleStrategy(row)">
          <div class="row-title">
            {{ row.strategy_name }}
            <span class="badge gray">{{ row.market }}</span>
            <span class="badge">{{ row.universe }}</span>
            <span class="badge">{{ row.interval }}</span>
            <span v-if="row.engine === 'code'" class="badge amber">{{ t('Code') }}</span>
          </div>
          <span class="sub">{{ expanded === row.strategy_id ? '▾' : '▸' }}</span>
        </div>

        <div v-if="expanded === row.strategy_id" class="strategy-body">
          <div v-if="attachBlocker(row)" class="form-error">{{ attachBlocker(row) }}</div>
          <p class="sub">
            {{ t('Backtests run on the strategy universe; buy/sell markers show the chart symbol only.') }}
          </p>

          <div class="sub">{{ t('Attach a completed backtest') }}</div>
          <div v-if="runsLoading[row.strategy_id]" class="sub">{{ t('Loading runs…') }}</div>
          <div v-else-if="!(runs[row.strategy_id] || []).length" class="sub">
            {{ t('No completed backtests yet.') }}
          </div>
          <div v-else class="run-list">
            <div v-for="run in (runs[row.strategy_id] || []).slice(0, 6)" :key="run.run_id" class="run-row">
              <div class="row-text">
                <span class="mono">{{ run.name || run.run_id }}</span>
                <span class="sub">
                  {{ run.start_date }} → {{ run.end_date }} ·
                  {{ t('Return') }} {{ ((run.metrics?.total_return ?? 0) * 100).toFixed(2) }}%
                </span>
              </div>
              <button class="btn btn-xs" :disabled="Boolean(attachBlocker(row))" @click="attach(row, run)">
                {{ t('Attach') }}
              </button>
            </div>
          </div>

          <div class="run-form">
            <div class="sub">{{ t('Run a new backtest') }}</div>
            <div class="run-form-grid">
              <label>{{ t('Start') }}<input v-model="formFor(row.strategy_id).start" class="param-input" type="date" /></label>
              <label>{{ t('End') }}<input v-model="formFor(row.strategy_id).end" class="param-input" type="date" /></label>
              <label>{{ t('Initial cash') }}<input v-model.number="formFor(row.strategy_id).cash" class="param-input" type="number" min="1000" step="10000" /></label>
              <label>{{ t('Name') }}<input v-model="formFor(row.strategy_id).name" class="param-input" :placeholder="t('optional')" /></label>
            </div>
            <div v-if="stateFor(row.strategy_id).error" class="form-error">
              {{ stateFor(row.strategy_id).error }}
            </div>
            <div class="run-actions">
              <span v-if="stateFor(row.strategy_id).busy" class="sub">
                {{ t('Running backtest…') }} {{ stateFor(row.strategy_id).progress }}%
              </span>
              <button
                class="btn btn-primary btn-xs"
                :disabled="Boolean(attachBlocker(row)) || stateFor(row.strategy_id).busy"
                @click="startRun(row)"
              >
                {{ stateFor(row.strategy_id).busy ? t('Running…') : t('Run backtest') }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <template #footer>
      <span class="sub">{{ customTotal }} {{ t('custom indicators') }}</span>
      <button class="btn btn-sm" @click="emit('openTradingView')">{{ t('TradingView library') }}</button>
      <button class="btn btn-sm" @click="emit('manageIndicators')">{{ t('Manage indicators') }}</button>
      <button class="btn btn-sm" @click="emit('createCustom')">{{ t('Create custom indicator') }}</button>
      <button class="btn btn-sm" @click="emit('close')">{{ t('Close') }}</button>
    </template>
  </AfModal>
</template>

<style scoped>
.library-top { display: flex; flex-direction: column; gap: 8px; }
.library-tabs { display: flex; gap: 4px; }
.tab-btn { border: none; background: transparent; padding: 4px 10px; border-radius: 5px; font-size: 12px; color: var(--text2); cursor: pointer; }
.tab-btn.active { background: var(--primary); color: #fff; }
.quick-row, .category-row { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-top: 8px; }
.chip-btn { border: 1px solid var(--border); background: transparent; border-radius: 99px; padding: 2px 9px; font-size: 11px; color: var(--text2); cursor: pointer; }
.chip-btn.active, .chip-btn:hover { border-color: var(--primary); color: var(--primary); }
.library-body { margin-top: 8px; display: flex; flex-direction: column; gap: 4px; max-height: 52vh; overflow: auto; }
.library-row { display: flex; align-items: center; gap: 10px; padding: 6px 8px; border-radius: 6px; }
.library-row:hover { background: var(--hover); }
.star { border: none; background: transparent; color: var(--text2); font-size: 15px; cursor: pointer; padding: 0 2px; }
.star.on { color: #f59e0b; }
.row-text { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
.row-title { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 12px; }
.strategy-card { border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; }
.strategy-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; cursor: pointer; }
.strategy-body { margin-top: 8px; display: flex; flex-direction: column; gap: 8px; }
.run-list { display: flex; flex-direction: column; gap: 4px; }
.run-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 3px 0; }
.run-form { border-top: 1px solid var(--border); padding-top: 8px; display: flex; flex-direction: column; gap: 6px; }
.run-form-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.run-form-grid label { display: flex; flex-direction: column; gap: 2px; font-size: 11px; color: var(--text2); }
.run-actions { display: flex; align-items: center; justify-content: flex-end; gap: 10px; }
</style>
