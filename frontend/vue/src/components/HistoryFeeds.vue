<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { dataApi } from '../services/data'
import { marketsApi } from '../services/markets'
import type { MarketSpec } from '../services/markets'
import { t } from '../i18n'
import { useToast } from '../stores/toast'

const { addToast } = useToast()

interface HistoryFeed {
  feed_id: string
  name: string
  market: string
  provider: string
  interval: string
  symbols: string
  symbol_limit: number
  lookback_days: number
  enabled: boolean
  status: string
  last_error: string
  last_sync_at: string | null
}

interface HistoryForm {
  name: string
  market: string
  provider: string
  interval: string
  symbols: string
  symbol_limit: number
  lookback_days: number
  enabled: boolean
}

const feeds = ref<HistoryFeed[]>([])
const markets = ref<MarketSpec[]>([])
const providers = ref<Record<string, string[]>>({})
const loading = ref(false)
const busy = ref(false)
const showForm = ref(false)
const editingId = ref('')
const error = ref('')
const syncing = ref('')

function blankForm(): HistoryForm {
  return {
    name: '',
    market: 'us',
    provider: 'eastmoney',
    interval: '1d',
    symbols: '',
    symbol_limit: 50,
    lookback_days: 1095,
    enabled: true,
  }
}

const form = ref<HistoryForm>(blankForm())
const providerOptions = computed(() => providers.value[form.value.market] || [])

function when(value: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function marketLabel(key: string) {
  return markets.value.find(item => item.market === key)?.label || key
}

function isCnA(market: string) {
  return market === 'cn_a'
}

function defaultMarket() {
  if (providers.value.us) return 'us'
  return Object.keys(providers.value)[0] || 'us'
}

function onMarketChange() {
  const options = providerOptions.value
  if (options.length && !options.includes(form.value.provider)) form.value.provider = options[0]
}

function stateLabel(feed: HistoryFeed) {
  if (!feed.enabled) return t('disabled (manual only)')
  if (feed.status === 'error') return t('error')
  return t('manual sync')
}

function stateBadge(feed: HistoryFeed) {
  if (!feed.enabled) return 'gray'
  return feed.status === 'error' ? 'red' : 'blue'
}

function scopeLabel(feed: HistoryFeed) {
  if (isCnA(feed.market)) return t('Full A-share dataset (daily + adj_factor)')
  const configured = feed.symbols.split(',').map(item => item.trim()).filter(Boolean)
  if (configured.length) return t('{n} configured symbols', { n: configured.length })
  return t('up to {n} auto-discovered symbols', { n: feed.symbol_limit })
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [feedRes, catalog] = await Promise.all([
      dataApi.historyFeeds() as unknown as Promise<{ feeds: HistoryFeed[]; providers: Record<string, string[]> }>,
      marketsApi.catalog() as unknown as Promise<{ markets: MarketSpec[] }>,
    ])
    feeds.value = feedRes.feeds || []
    providers.value = feedRes.providers || {}
    markets.value = catalog.markets || []
    if (!providers.value[form.value.market]) form.value.market = defaultMarket()
    onMarketChange()
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not load history feeds')
  } finally {
    loading.value = false
  }
}

function closeForm() {
  showForm.value = false
  editingId.value = ''
  form.value = { ...blankForm(), market: defaultMarket() }
  onMarketChange()
}

function toggleForm() {
  if (showForm.value) closeForm()
  else {
    editingId.value = ''
    form.value = { ...blankForm(), market: defaultMarket() }
    onMarketChange()
    showForm.value = true
  }
}

function openEdit(feed: HistoryFeed) {
  editingId.value = feed.feed_id
  form.value = {
    name: feed.name,
    market: feed.market,
    provider: feed.provider,
    interval: feed.interval,
    symbols: feed.symbols || '',
    symbol_limit: feed.symbol_limit,
    lookback_days: feed.lookback_days,
    enabled: feed.enabled,
  }
  onMarketChange()
  showForm.value = true
}

async function saveFeed() {
  if (!form.value.name.trim()) {
    addToast(t('Give the feed a name'), 'error')
    return
  }
  busy.value = true
  const payload = {
    ...form.value,
    ...(isCnA(form.value.market) ? { symbols: '', symbol_limit: 50 } : {}),
  }
  try {
    if (editingId.value) {
      await dataApi.updateHistoryFeed(editingId.value, payload)
      addToast(t('History feed updated'), 'success')
    } else {
      await dataApi.createHistoryFeed(payload)
      addToast(t('History feed added'), 'success')
    }
    closeForm()
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the history feed'), 'error')
  } finally {
    busy.value = false
  }
}

async function sync(feed: HistoryFeed) {
  if (!feed.enabled) return
  busy.value = true
  syncing.value = feed.feed_id
  try {
    const res: any = await dataApi.syncHistoryFeed(feed.feed_id)
    const jobId = res.job_id || res.id
    addToast(t('Sync started ({job})', { job: jobId }), 'success')
    if (jobId) await poll(jobId)
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not start the sync'), 'error')
  } finally {
    syncing.value = ''
    busy.value = false
  }
}

async function poll(jobId: string) {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    await new Promise(resolve => setTimeout(resolve, 2000))
    try {
      const job: any = await dataApi.historyJob(jobId)
      if (job.status === 'completed') {
        addToast(t('Sync completed'), 'success')
        return
      }
      if (job.status === 'failed' || job.status === 'cancelled') {
        addToast(job.error || t('Sync failed'), 'error')
        return
      }
    } catch {
      return
    }
  }
  addToast(t('The sync is still running; follow it on the Data page.'), 'info')
}

async function toggle(feed: HistoryFeed) {
  busy.value = true
  try {
    await dataApi.updateHistoryFeed(feed.feed_id, { enabled: !feed.enabled })
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not update the history feed'), 'error')
  } finally {
    busy.value = false
  }
}

async function remove(feed: HistoryFeed) {
  if (!window.confirm(t('Delete history feed "{name}"?', { name: feed.name }))) return
  busy.value = true
  try {
    await dataApi.deleteHistoryFeed(feed.feed_id)
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the history feed'), 'error')
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="history-feeds">
    <div class="detail-head">
      <div>
        <h3>{{ t('Historical data') }}</h3>
        <span class="sub">{{ t('Bar sources used by backtests · independent from realtime quotes') }}</span>
      </div>
      <div class="row-actions">
        <button class="btn btn-xs" :disabled="busy" @click="load">{{ t('Refresh') }}</button>
        <button class="btn btn-primary btn-xs" @click="toggleForm">{{ t('+ New history feed') }}</button>
      </div>
    </div>

    <div v-if="error" class="app-error-banner">
      <span>{{ error }}</span>
      <button class="btn btn-xs" @click="load">{{ t('Retry') }}</button>
    </div>

    <div v-if="showForm" class="feed-form">
      <div class="form-title">{{ editingId ? t('Edit history feed') : t('New history feed') }}</div>
      <div class="feed-grid">
        <label class="field">
          <span class="field-label">{{ t('Name') }}</span>
          <input v-model="form.name" class="input" placeholder="US daily" />
        </label>
        <label class="field">
          <span class="field-label">{{ t('Market') }}</span>
          <select v-model="form.market" class="select-sm wide" @change="onMarketChange">
            <option v-for="market in markets" :key="market.market" :value="market.market" :disabled="!providers[market.market]">
              {{ t(market.label) }} ({{ market.market }})
            </option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">{{ t('Provider') }}</span>
          <select v-model="form.provider" class="select-sm wide">
            <option v-for="provider in providerOptions" :key="provider" :value="provider">{{ provider }}</option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">{{ t('Interval') }}</span>
          <input v-model="form.interval" class="input" disabled />
        </label>
        <div v-if="isCnA(form.market)" class="field wide scope-note">
          {{ t('A-share history delegates the full dataset sync (daily + adj_factor); symbol selection is not applied.') }}
        </div>
        <template v-else>
          <label class="field wide">
            <span class="field-label">{{ t('Symbols (optional, comma separated)') }}</span>
            <input v-model="form.symbols" class="input mono" :placeholder="t('empty = auto-discover the market')" />
          </label>
          <label class="field">
            <span class="field-label">{{ t('Symbol limit') }}</span>
            <input v-model.number="form.symbol_limit" type="number" min="1" max="500" class="input" />
          </label>
        </template>
        <label class="field">
          <span class="field-label">{{ t('Lookback days') }}</span>
          <input v-model.number="form.lookback_days" type="number" min="30" max="3650" class="input" />
        </label>
        <label class="check field">
          <input v-model="form.enabled" type="checkbox" />
          <span>{{ t('Enabled') }}</span>
        </label>
      </div>
      <div class="row-actions" style="margin-top: 8px">
        <button class="btn btn-primary btn-sm" :disabled="busy" @click="saveFeed">
          {{ editingId ? t('Save changes') : t('Add feed') }}
        </button>
        <button class="btn btn-sm" @click="closeForm">{{ t('Cancel') }}</button>
      </div>
    </div>

    <div v-if="loading" class="async-state"><span class="spinner"></span><span>{{ t('Loading…') }}</span></div>
    <div v-else-if="!feeds.length" class="empty-state">
      {{ t('No historical feed configured. Backtests fall back to data already in daily_bar / market_bars.') }}
    </div>
    <div v-else class="feed-list">
      <div v-for="feed in feeds" :key="feed.feed_id" class="feed-row">
        <div class="feed-main">
          <span class="feed-name">{{ feed.name }}</span>
          <span class="badge blue">{{ t(marketLabel(feed.market)) }}</span>
          <span class="badge gray">{{ feed.provider }}</span>
          <span class="badge gray">{{ feed.interval }}</span>
          <span class="badge" :class="stateBadge(feed)">{{ stateLabel(feed) }}</span>
          <span class="feed-meta mono">{{ t('last sync') }} {{ when(feed.last_sync_at) }}</span>
          <span class="feed-meta">{{ scopeLabel(feed) }}</span>
        </div>
        <div v-if="feed.last_error" class="feed-error">{{ feed.last_error }}</div>
        <div class="row-actions">
          <button class="btn btn-xs" :disabled="busy || !feed.enabled" @click="sync(feed)">
            {{ syncing === feed.feed_id ? t('Syncing…') : t('Sync now') }}
          </button>
          <button class="btn btn-xs" :disabled="busy" @click="openEdit(feed)">{{ t('Edit') }}</button>
          <button class="btn btn-xs" :disabled="busy" @click="toggle(feed)">
            {{ feed.enabled ? t('Disable') : t('Enable') }}
          </button>
          <button class="btn btn-xs btn-danger" :disabled="busy" @click="remove(feed)">{{ t('Delete') }}</button>
        </div>
      </div>
    </div>

    <p class="note">
      {{ t('Backtests read the resulting bars from daily_bar / market_bars. Realtime quote feeds never feed a backtest.') }}
      {{ t('History feeds sync only when you press Sync now; enabling one does not schedule it.') }}
      {{ t('A-share history is delegated to the Data module datasets; other markets sync through their provider.') }}
    </p>
  </div>
</template>

<style scoped>
.history-feeds { margin-top: 12px; border-top: 1px solid var(--border); padding-top: 12px; }
.feed-form { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; }
.form-title { font-size: 12px; font-weight: 600; margin-bottom: 8px; }
.feed-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 8px 14px; }
.field { display: flex; flex-direction: column; gap: 4px; }
.field.wide { grid-column: 1 / -1; }
.field-label { font-size: 11px; color: var(--text2); }
.scope-note { font-size: 11px; color: var(--text2); line-height: 1.5; padding: 6px 8px; background: var(--bg); border-radius: 6px; }
.check { display: inline-flex; align-items: center; gap: 5px; font-size: 11px; }
.check.field { flex-direction: row; }
.feed-list { display: flex; flex-direction: column; gap: 8px; }
.feed-row { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; gap: 6px; }
.feed-main { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.feed-name { font-weight: 600; font-size: 12px; }
.feed-meta { font-size: 10px; color: var(--text2); }
.feed-error { font-size: 11px; color: var(--red); overflow-wrap: anywhere; }
.note { font-size: 11px; color: var(--text2); line-height: 1.6; }
</style>
