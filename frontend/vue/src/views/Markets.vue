<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { t } from '../i18n'
import MarketChart from './markets/MarketChart.vue'
import { marketsApi } from '../services/markets'
import { useResearchStore } from '../stores/research'
import { useToast } from '../stores/toast'

const { addToast } = useToast()
const research = useResearchStore()
const route = useRoute()
const router = useRouter()

const markets = ref<any[]>([])
const market = ref(String(route.query.market || research.market || 'cn_a'))
const watchlist = ref<any[]>([])
const loadError = ref('')
const watchSymbol = ref('')
const watchName = ref('')

const view = computed(() => {
  const raw = String(route.query.view || '')
  if (raw === 'watchlist') return raw
  return 'chart'
})
const isChart = computed(() => view.value === 'chart')

const PAGE_TITLES: Record<string, string> = {
  chart: 'Chart',
  watchlist: 'Watchlist',
}
const PAGE_SUBTITLES: Record<string, string> = {
  chart: 'Market chart · indicators, replay and alerts',
  watchlist: 'Symbols you want to revisit',
}
const pageTitle = computed(() => PAGE_TITLES[view.value] || 'Markets')
const pageSubtitle = computed(() => PAGE_SUBTITLES[view.value] || '')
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
})

watch(market, key => {
  research.apply({ market: key })
  if (!isChart.value) syncMarketUrl()
  void loadWatchlist()
})

onMounted(async () => {
  await loadCatalog()
  research.apply({ market: market.value })
  if (!isChart.value) await loadWatchlist()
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
        <button class="btn btn-xs" @click="loadCatalog(); loadWatchlist()">
          {{ t('Retry') }}
        </button>
      </div>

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

    </template>
  </div>
</template>

<style scoped>
.watch-add { display: flex; gap: 8px; margin-bottom: 10px; }
.watch-add .param-input { max-width: 200px; }
</style>
