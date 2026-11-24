<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { t } from '../i18n'
import MarketScreener from '../components/markets/MarketScreener.vue'
import MarketChart from './markets/MarketChart.vue'
import { marketsApi } from '../services/markets'
import { useMarketsStore } from '../stores/markets'
import { useResearchStore } from '../stores/research'
import { useToast } from '../stores/toast'

const { addToast } = useToast()
const research = useResearchStore()
const marketsStore = useMarketsStore()
const route = useRoute()
const router = useRouter()

const markets = ref<any[]>([])
const market = ref(String(route.query.market || research.market || 'cn_a'))
const watchlist = ref<any[]>([])
const coverage = ref<any>(null)
const loadError = ref('')
const watchSymbol = ref('')
const watchName = ref('')

const view = computed(() => {
  const raw = String(route.query.view || '')
  if (raw === 'screener' || raw === 'watchlist' || raw === 'coverage') return raw
  return 'chart'
})
const isChart = computed(() => view.value === 'chart')

const PAGE_TITLES: Record<string, string> = {
  chart: 'Chart',
  watchlist: 'Watchlist',
  coverage: 'Instrument coverage',
  screener: 'Screener',
}
const PAGE_SUBTITLES: Record<string, string> = {
  chart: 'Market chart · indicators, replay and alerts',
  watchlist: 'Symbols you want to revisit',
  coverage:
    'Tradable symbols and stored bars per market; panel integrity lives in Settings → Data → Data quality',
  screener: 'Rank the universe by a factor or expression',
}
const pageTitle = computed(() => PAGE_TITLES[view.value] || 'Markets')
const pageSubtitle = computed(() => PAGE_SUBTITLES[view.value] || '')
const universes = computed(() => {
  const item = markets.value.find(row => row.market === market.value)
  return item?.universes?.length ? item.universes : ['all']
})

async function loadCatalog() {
  loadError.value = ''
  try {
    const res: any = await marketsApi.catalog()
    markets.value = res.markets || []
    if (!markets.value.some(item => item.market === market.value) && markets.value.length) {
      market.value = markets.value[0].market
    }
  } catch (e: any) {
    markets.value = []
    loadError.value = e?.response?.data?.detail || t('Could not load the market catalog')
  }
}

async function loadWatchlist() {
  if (isChart.value) return
  try {
    const res: any = await marketsApi.watchlist(market.value)
    watchlist.value = res.items || []
  } catch {
    watchlist.value = []
  }
}

async function loadCoverage() {
  if (view.value !== 'coverage') return
  try {
    coverage.value = await marketsApi.coverage(market.value)
  } catch {
    coverage.value = null
  }
}

function syncMarketUrl() {
  if (String(route.query.market || '') === market.value) return
  void router.replace({ query: { ...route.query, market: market.value } })
}

function onMarketSelect(event: Event) {
  market.value = (event.target as HTMLSelectElement).value
}

async function addWatch() {
  const symbol = watchSymbol.value.trim()
  if (!symbol) return
  try {
    await marketsApi.addWatchlist({ market: market.value, symbol, name: watchName.value.trim() })
    watchSymbol.value = ''
    watchName.value = ''
    await loadWatchlist()
    addToast(t('Added to the watchlist'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not add to the watchlist'), 'error')
  }
}

async function removeWatch(id: number) {
  if (!window.confirm(t('Remove this instrument from the watchlist?'))) return
  try {
    await marketsApi.removeWatchlist(id)
    await loadWatchlist()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not remove from the watchlist'), 'error')
  }
}

watch(view, value => {
  if (value === 'watchlist') void loadWatchlist()
  if (value === 'coverage') void loadCoverage()
})

watch(market, key => {
  research.apply({ market: key })
  if (!isChart.value) syncMarketUrl()
  void loadWatchlist()
  void loadCoverage()
})

onMounted(async () => {
  void marketsStore.load()
  await loadCatalog()
  research.apply({ market: market.value })
  if (!isChart.value) await Promise.all([loadWatchlist(), loadCoverage()])
})
</script>

<template>
  <div>
    <MarketChart v-if="isChart" />

    <template v-else>
      <div class="page-header">
        <div>
          <h2>{{ t(pageTitle) }}</h2>
          <span class="sub">{{ t(pageSubtitle) }}</span>
        </div>
        <select
          v-if="view !== 'coverage'"
          class="select-sm"
          :value="market"
          @change="onMarketSelect"
        >
          <option v-for="item in markets" :key="item.market" :value="item.market">
            {{ t(item.label) }}
          </option>
        </select>
      </div>

      <div v-if="loadError" class="app-error-banner">
        <span>{{ loadError }}</span>
        <button class="btn btn-xs" @click="loadCatalog(); loadWatchlist(); loadCoverage()">
          {{ t('Retry') }}
        </button>
      </div>

      <MarketScreener
        v-if="view === 'screener'"
        :market="market"
        :interval="research.interval || '1d'"
        :universes="universes"
      />

      <div v-if="view === 'watchlist'" class="card">
        <div class="detail-head">
          <div>
            <h3>{{ t('Watchlist') }}</h3>
            <span class="sub">{{ t('{n} symbols in this market', { n: watchlist.length }) }}</span>
          </div>
        </div>
        <div class="watch-add">
          <input
            v-model="watchSymbol"
            class="param-input mono"
            :placeholder="t('Symbol')"
            @keyup.enter="addWatch"
          />
          <input v-model="watchName" class="param-input" :placeholder="t('Name (optional)')" />
          <button class="btn btn-sm btn-primary" :disabled="!watchSymbol.trim()" @click="addWatch">
            {{ t('+ Add') }}
          </button>
        </div>
        <div class="table-scroll">
          <table class="af">
            <thead>
              <tr>
                <th>{{ t('Market') }}</th><th>{{ t('Symbol') }}</th><th>{{ t('Name') }}</th>
                <th>{{ t('Added') }}</th><th></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in watchlist" :key="item.id">
                <td class="mono">{{ item.market }}</td>
                <td class="mono">{{ item.symbol }}</td>
                <td>{{ item.name || '—' }}</td>
                <td class="mono">{{ String(item.created_at || '').slice(0, 10) }}</td>
                <td class="row-actions">
                  <button
                    class="btn btn-xs"
                    @click="$router.push(`/markets?market=${item.market}&symbol=${encodeURIComponent(item.symbol)}`)"
                  >
                    {{ t('Open') }}
                  </button>
                  <button class="btn btn-xs" @click="removeWatch(item.id)">{{ t('Remove') }}</button>
                </td>
              </tr>
              <tr v-if="!watchlist.length">
                <td colspan="5" class="empty">{{ t('No symbols yet.') }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="view === 'coverage'" class="card">
        <div class="detail-head">
          <div>
            <h3>{{ t('Instrument coverage') }}</h3>
            <span class="sub">
              {{ t('Instrument availability; panel integrity lives in Settings → Data → Data quality') }}
            </span>
          </div>
        </div>
        <div class="table-scroll">
          <table class="af">
            <thead>
              <tr>
                <th>{{ t('Market') }}</th><th>{{ t('Status') }}</th>
                <th class="col-optional">{{ t('Source') }}</th>
                <th class="num">{{ t('Instruments') }}</th><th>{{ t('Coverage') }}</th>
                <th class="col-optional">{{ t('Rules') }}</th>
                <th class="col-optional">{{ t('Universes') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="m in markets" :key="m.market">
                <td>
                  <div>{{ t(m.label) }}</div>
                  <div class="sub-label mono">{{ m.market }} · {{ m.currency }} · {{ m.timezone }}</div>
                </td>
                <td>
                  <span
                    class="badge"
                    :class="m.status === 'live' ? 'green' : m.status === 'ingestible' ? 'amber' : 'gray'"
                  >{{ t(m.status) }}</span>
                </td>
                <td class="mono col-optional">{{ m.data_source }}</td>
                <td class="num">{{ m.instruments || '—' }}</td>
                <td>
                  <div v-for="c in m.coverage" :key="c.interval" class="sub-label">
                    <span class="mono">{{ c.interval }}</span> · {{ t('{n} symbols', { n: c.symbols }) }} ·
                    {{ t('{n} rows', { n: c.rows.toLocaleString() }) }} · {{ c.first_date || '—' }} →
                    {{ c.last_date || '—' }}
                  </div>
                  <span v-if="!m.coverage.length" class="sub-label">{{ t('no bars stored') }}</span>
                </td>
                <td class="sub-label col-optional">
                  {{ t('Lot') }} {{ m.lot_size }} · {{ m.t_plus_one ? 'T+1' : 'T+0' }} ·
                  {{ m.price_limits ? t('price limits') : t('no price limits') }} ·
                  {{ m.bars_per_year }}/{{ t('year') }}
                </td>
                <td class="sub-label col-optional">{{ m.universes.join(', ') }}</td>
              </tr>
              <tr v-if="!markets.length">
                <td colspan="7" class="empty">{{ t('Market catalog unavailable.') }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.watch-add { display: flex; gap: 8px; margin-bottom: 10px; }
.watch-add .param-input { max-width: 200px; }
</style>
