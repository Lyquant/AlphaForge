<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { t } from '../i18n'
import { marketsApi } from '../services/markets'
import type { MarketSpec, QuoteFeed } from '../services/markets'
import { useToast } from '../stores/toast'

const { addToast } = useToast()

// Mirrors backend/markets/quotes.py MARKET_PROVIDERS: a provider can only
// serve the markets it was written for.
const PROVIDERS_BY_MARKET: Record<string, string[]> = {
  cn_a: ['eastmoney', 'sina', 'tencent'],
  us: ['eastmoney'],
  hk: ['eastmoney'],
  forex: ['eastmoney', 'exness'],
  futures: ['eastmoney'],
  crypto: ['binance', 'gate'],
}

interface FeedForm {
  name: string
  market: string
  provider: string
  interval: string
  endpoint: string
  credential_env: string
  enabled: boolean
}

const feeds = ref<QuoteFeed[]>([])
const markets = ref<MarketSpec[]>([])
const providers = ref<string[]>(['eastmoney'])
const providersByMarket = ref<Record<string, string[]>>({})
const intervals = ref<string[]>(['snapshot'])
const loading = ref(false)
const busy = ref(false)
const showForm = ref(false)
const editingId = ref('')
const error = ref('')

function blankForm(): FeedForm {
  return {
    name: '',
    market: 'cn_a',
    provider: 'eastmoney',
    interval: 'snapshot',
    endpoint: '',
    credential_env: '',
    enabled: true,
  }
}

const form = ref<FeedForm>(blankForm())
const availableProviders = computed(
  () => providersByMarket.value[form.value.market] || providers.value,
)
const availableIntervals = computed(() => (intervals.value.length ? intervals.value : ['snapshot']))

function when(value: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function defaultMarket() {
  const withProvider = markets.value.find(market => (providersByMarket.value[market.market] || []).length)
  return withProvider?.market || markets.value[0]?.market || 'cn_a'
}

function onMarketChange() {
  const options = availableProviders.value
  if (!options.includes(form.value.provider)) form.value.provider = options[0] || 'eastmoney'
  if (!availableIntervals.value.includes(form.value.interval)) form.value.interval = availableIntervals.value[0]
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [feedRes, catalog] = await Promise.all([
      marketsApi.feeds() as unknown as Promise<{
        feeds: QuoteFeed[]
        providers: string[]
        providers_by_market?: Record<string, string[]>
        intervals: string[]
      }>,
      marketsApi.catalog() as unknown as Promise<{ markets: MarketSpec[] }>,
    ])
    feeds.value = feedRes.feeds || []
    providers.value = feedRes.providers || providers.value
    providersByMarket.value = feedRes.providers_by_market || PROVIDERS_BY_MARKET
    intervals.value = feedRes.intervals || intervals.value
    markets.value = catalog.markets || []
    if (!markets.value.some(item => item.market === form.value.market)) {
      form.value.market = defaultMarket()
    }
    onMarketChange()
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not load quote feeds')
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

function openEdit(feed: QuoteFeed) {
  editingId.value = feed.feed_id
  form.value = {
    name: feed.name,
    market: feed.market,
    provider: feed.provider,
    interval: feed.interval,
    endpoint: feed.endpoint || '',
    credential_env: feed.credential_env || '',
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
  try {
    if (editingId.value) {
      await marketsApi.updateFeed(editingId.value, { ...form.value })
      addToast(t('Quote feed updated'), 'success')
    } else {
      await marketsApi.createFeed(form.value)
      addToast(t('Quote feed added'), 'success')
    }
    closeForm()
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the feed'), 'error')
  } finally {
    busy.value = false
  }
}

async function check(feed: QuoteFeed) {
  busy.value = true
  try {
    const res: any = await marketsApi.checkFeed(feed.feed_id)
    addToast(res.ok ? t('Quote received for {symbol}', { symbol: res.symbol }) : res.detail, res.ok ? 'success' : 'error')
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Check failed'), 'error')
  } finally {
    busy.value = false
  }
}

async function toggle(feed: QuoteFeed) {
  busy.value = true
  try {
    await marketsApi.updateFeed(feed.feed_id, { enabled: !feed.enabled })
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not update the feed'), 'error')
  } finally {
    busy.value = false
  }
}

async function remove(feed: QuoteFeed) {
  if (!window.confirm(t('Delete quote feed "{name}"?', { name: feed.name }))) return
  busy.value = true
  try {
    await marketsApi.deleteFeed(feed.feed_id)
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the feed'), 'error')
  } finally {
    busy.value = false
  }
}

function marketLabel(key: string) {
  return markets.value.find(item => item.market === key)?.label || key
}

onMounted(load)
</script>

<template>
  <div class="quote-feeds">
    <div class="detail-head">
      <div>
        <h3>{{ t('Realtime quotes') }}</h3>
        <span class="sub">{{ t('Separate from broker connections · credentials stay in the environment') }}</span>
      </div>
      <div class="row-actions">
        <button class="btn btn-xs" :disabled="busy" @click="load">{{ t('Refresh') }}</button>
        <button class="btn btn-primary btn-xs" @click="toggleForm">{{ t('+ New feed') }}</button>
      </div>
    </div>

    <div v-if="error" class="app-error-banner">
      <span>{{ error }}</span>
      <button class="btn btn-xs" @click="load">{{ t('Retry') }}</button>
    </div>

    <div v-if="showForm" class="feed-form">
      <div class="form-title">{{ editingId ? t('Edit quote feed') : t('New quote feed') }}</div>
      <div class="feed-grid">
        <label class="field">
          <span class="field-label">{{ t('Name') }}</span>
          <input v-model="form.name" class="input" :placeholder="t('cn_a realtime')" />
        </label>
        <label class="field">
          <span class="field-label">{{ t('Market') }}</span>
          <select v-model="form.market" class="select-sm wide" @change="onMarketChange">
            <option v-for="market in markets" :key="market.market" :value="market.market">
              {{ t(market.label) }} ({{ market.market }})
            </option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">{{ t('Provider') }}</span>
          <select v-model="form.provider" class="select-sm wide">
            <option v-for="provider in availableProviders" :key="provider" :value="provider">{{ provider }}</option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">{{ t('Interval') }}</span>
          <select v-model="form.interval" class="select-sm wide">
            <option v-for="interval in availableIntervals" :key="interval" :value="interval">{{ interval }}</option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">{{ t('Endpoint (optional)') }}</span>
          <input v-model="form.endpoint" class="input mono" :placeholder="t('default provider endpoint')" />
        </label>
        <label class="field">
          <span class="field-label">{{ t('Credential env (optional)') }}</span>
          <input v-model="form.credential_env" class="input mono" placeholder="QUOTE_API_KEY" />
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
      {{ t('No realtime feed configured. Paper valuations and “Rebalance at close” use the latest daily bar until one is added.') }}
    </div>
    <div v-else class="feed-list">
      <div v-for="feed in feeds" :key="feed.feed_id" class="feed-row">
        <div class="feed-main">
          <span class="feed-name">{{ feed.name }}</span>
          <span class="badge blue">{{ t(marketLabel(feed.market)) }}</span>
          <span class="badge gray">{{ feed.provider }}</span>
          <span class="badge gray">{{ feed.interval }}</span>
          <span v-if="feed.enabled" class="badge green">{{ t('Active') }}</span>
          <span class="badge" :class="feed.enabled ? (feed.status === 'error' ? 'red' : 'green') : 'gray'">
            {{ feed.enabled ? t(feed.status) : t('disabled') }}
          </span>
          <span class="feed-meta mono">{{ t('last quote {time}', { time: when(feed.last_quote_at) }) }}</span>
          <span v-if="feed.credential_env" class="feed-meta mono">${{ feed.credential_env }}</span>
        </div>
        <div v-if="feed.last_error" class="feed-error">{{ feed.last_error }}</div>
        <div class="row-actions">
          <button class="btn btn-xs" :disabled="busy" @click="check(feed)">{{ t('Check') }}</button>
          <button class="btn btn-xs" :disabled="busy" @click="openEdit(feed)">{{ t('Edit') }}</button>
          <button class="btn btn-xs" :disabled="busy" @click="toggle(feed)">{{ feed.enabled ? t('Disable') : t('Use') }}</button>
          <button class="btn btn-xs btn-danger" :disabled="busy" @click="remove(feed)">{{ t('Delete') }}</button>
        </div>
      </div>
    </div>

    <p class="note">
      {{ t('Quotes are snapshots for paper valuation and the manual “Rebalance at close” action. The scheduled') }}
      <span class="mono">paper_pending</span> {{ t('runtime still fills at the next daily bar’s open, matching the backtest.') }}
      {{ t('Only one feed per market is active; enabling a feed disables the others for that market.') }}
    </p>
  </div>
</template>

<style scoped>
.quote-feeds { margin-top: 12px; border-top: 1px solid var(--border); padding-top: 12px; }
.feed-form { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; }
.form-title { font-size: 12px; font-weight: 600; margin-bottom: 8px; }
.feed-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 8px 14px; }
.field { display: flex; flex-direction: column; gap: 4px; }
.field-label { font-size: 11px; color: var(--text2); }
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
