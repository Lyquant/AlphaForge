<script setup lang="ts">
import { computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import MarketChart from './markets/MarketChart.vue'
import { useChartsStore, type ChartTab } from '../stores/charts'

const route = useRoute()
const router = useRouter()
const charts = useChartsStore()
charts.init()

function urlChart(): { market: string; symbol: string; interval: string } {
  return {
    market: String(route.query.market || ''),
    symbol: String(route.query.symbol || ''),
    interval: String(route.query.interval || ''),
  }
}

/** The tab the current URL describes, creating or reusing one when needed. */
function resolveTab(): ChartTab {
  const requested = String(route.query.chart || '')
  const known = charts.tabs.find(tab => tab.id === requested)
  if (known) {
    const fromUrl = urlChart()
    const patch: Partial<ChartTab> = {}
    if (fromUrl.market && fromUrl.market !== known.market) patch.market = fromUrl.market
    if (fromUrl.interval && fromUrl.interval !== known.interval) patch.interval = fromUrl.interval
    if (fromUrl.symbol && fromUrl.symbol !== known.symbol) patch.symbol = fromUrl.symbol
    if (Object.keys(patch).length) charts.update(known.id, patch)
    charts.activate(known.id)
    return charts.tabs.find(tab => tab.id === known.id) || known
  }

  const fromUrl = urlChart()
  if (fromUrl.market || fromUrl.symbol || fromUrl.interval) {
    // A deep link without a tab id: revive the tab for that instrument, or add one.
    const market = fromUrl.market || charts.activeTab?.market || 'cn_a'
    const tab = charts.findChart(market, fromUrl.symbol)
      || charts.create({ market, symbol: fromUrl.symbol, interval: fromUrl.interval || '1d' })
    charts.activate(tab.id)
    return tab
  }

  const tab = charts.activeTab || charts.createDefault()
  charts.activate(tab.id)
  return tab
}

const initialTab = resolveTab()

const activeTab = computed(() => {
  const requested = String(route.query.chart || '')
  return charts.tabs.find(tab => tab.id === requested) || initialTab
})

// The chart pushes its symbol/interval back into the URL; mirror those into the
// tab record so the tab label and the restored tab stay truthful.
watch(
  () => [route.query.chart, route.query.market, route.query.symbol, route.query.interval],
  () => {
    const id = String(route.query.chart || '')
    if (!id) return
    const tab = charts.tabs.find(item => item.id === id)
    if (!tab) return
    charts.activate(id)
    const market = String(route.query.market || tab.market)
    const interval = String(route.query.interval || tab.interval)
    const symbol = String(route.query.symbol || '')
    if (market !== tab.market || interval !== tab.interval || symbol !== tab.symbol) {
      charts.update(id, { market, interval, symbol })
    }
  },
  { immediate: true },
)

onMounted(() => {
  const tab = activeTab.value
  const query: Record<string, any> = {
    ...route.query,
    chart: tab.id,
    market: tab.market,
    interval: tab.interval,
  }
  if (tab.symbol) query.symbol = tab.symbol
  else delete query.symbol
  const same =
    String(route.query.chart || '') === tab.id &&
    String(route.query.market || '') === tab.market &&
    String(route.query.interval || '') === tab.interval &&
    String(route.query.symbol || '') === (tab.symbol || '')
  if (!same) void router.replace({ path: '/markets', query })
})
</script>

<template>
  <MarketChart
    v-if="activeTab"
    :key="activeTab.id"
    :chart-id="activeTab.id"
    :market="activeTab.market"
    :symbol="activeTab.symbol"
    :interval="activeTab.interval"
  />
</template>
