<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { indicatorsApi } from '../services/indicators'
import { useToast } from '../stores/toast'
import type { IndicatorDef, IndicatorSymbol } from '../types'

const { addToast } = useToast()

const PALETTE = ['#3b82f6', '#f59e0b', '#8b5cf6', '#10b981', '#ef4444', '#06b6d4']

const catalog = ref<IndicatorDef[]>([])
const categories = ref<{ key: string; label: string }[]>([])
const activeKey = ref('ma')
const params = ref<Record<string, number>>({})
const category = ref('')

const symbolInput = ref('600000.SH')
const symbolQuery = ref('')
const symbolOptions = ref<IndicatorSymbol[]>([])
const symbolOpen = ref(false)
const selectedSymbol = ref<IndicatorSymbol | null>(null)

const startDate = ref('')
const endDate = ref('')

const values = ref<any>(null)
const loading = ref(false)
const chartEl = ref<HTMLElement | null>(null)
let chart: echarts.ECharts | null = null

const active = computed(() => catalog.value.find(i => i.key === activeKey.value) || null)
const filteredIndicators = computed(() =>
  category.value ? catalog.value.filter(i => i.category === category.value) : catalog.value,
)
const groupedIndicators = computed(() => {
  const groups = new Map<string, IndicatorDef[]>()
  for (const item of filteredIndicators.value) {
    const list = groups.get(item.category) || []
    list.push(item)
    groups.set(item.category, list)
  }
  return [...groups.entries()]
})
const latestValues = computed(() => {
  if (!values.value?.series) return []
  return Object.entries(values.value.series).map(([name, series]) => {
    const last = [...(series as (number | null)[])].reverse().find(v => v !== null)
    return { name, value: last ?? null }
  })
})

function applyParams(def: IndicatorDef) {
  const next: Record<string, number> = {}
  for (const p of def.params) next[p.name] = p.default
  params.value = next
}

async function loadCatalog() {
  try {
    const res = (await indicatorsApi.catalog()) as any
    catalog.value = res.indicators || []
    categories.value = res.categories || []
    if (catalog.value.length && !catalog.value.some(i => i.key === activeKey.value)) {
      activeKey.value = catalog.value[0].key
    }
    applyParams(active.value ?? catalog.value[0])
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Failed to load the indicator catalog', 'error')
  }
}

async function searchSymbols() {
  try {
    const res = (await indicatorsApi.symbols(symbolQuery.value, 20)) as any
    symbolOptions.value = res.symbols || []
    symbolOpen.value = true
  } catch {
    symbolOptions.value = []
  }
}

function pickSymbol(row: IndicatorSymbol) {
  selectedSymbol.value = row
  symbolInput.value = row.ts_code
  symbolOpen.value = false
  symbolQuery.value = ''
}

async function load() {
  const tsCode = symbolInput.value.trim()
  if (!tsCode) {
    addToast('Pick an instrument first', 'error')
    return
  }
  loading.value = true
  try {
    const res = (await indicatorsApi.values({
      indicator: activeKey.value,
      ts_code: tsCode,
      start: startDate.value || undefined,
      end: endDate.value || undefined,
      params: params.value,
    })) as any
    values.value = res
    loading.value = false
    await nextTick()
    renderChart(res)
  } catch (e: any) {
    values.value = null
    addToast(e?.response?.data?.detail || 'Could not compute the indicator', 'error')
  } finally {
    loading.value = false
  }
}

function renderChart(data: any) {
  if (!chartEl.value) return
  if (!chart || chart.getDom() !== chartEl.value) {
    chart?.dispose()
    chart = echarts.init(chartEl.value)
  }
  const def: IndicatorDef = data.indicator
  const dates: string[] = data.dates || []
  const overlay = def.panel === 'overlay'

  const grids = overlay
    ? [
        { left: 58, right: 18, top: 18, height: '54%' },
        { left: 58, right: 18, top: '78%', height: '12%' },
      ]
    : [
        { left: 58, right: 18, top: 18, height: '36%' },
        { left: 58, right: 18, top: '58%', height: '24%' },
        { left: 58, right: 18, top: '86%', height: '8%' },
      ]

  const priceIdx = 0
  const signalIdx = overlay ? priceIdx : 1
  const volumeIdx = overlay ? 1 : 2

  const xAxis = grids.map((_, i) => ({
    type: 'category' as const,
    data: dates,
    gridIndex: i,
    boundaryGap: true,
    axisLine: { lineStyle: { color: '#e5e7eb' } },
    axisTick: { show: false },
    axisLabel: { show: i === grids.length - 1, fontSize: 9, color: '#6b7280' },
    axisPointer: { label: { backgroundColor: '#1a1a2e' } },
    splitLine: { show: false },
  }))

  const yAxis = [
    {
      type: 'value' as const,
      gridIndex: priceIdx,
      scale: true,
      axisLabel: { fontSize: 9, color: '#6b7280' },
      splitLine: { lineStyle: { color: '#f0f2f5' } },
    },
    ...(overlay
      ? []
      : [
          {
            type: 'value' as const,
            gridIndex: signalIdx,
            scale: true,
            axisLabel: { fontSize: 9, color: '#6b7280' },
            splitLine: { lineStyle: { color: '#f0f2f5' } },
          },
        ]),
    {
      type: 'value' as const,
      gridIndex: volumeIdx,
      splitNumber: 2,
      axisLabel: {
        fontSize: 9,
        color: '#6b7280',
        formatter: (v: number) =>
          v >= 1e8 ? `${(v / 1e8).toFixed(0)}e8` : v >= 1e4 ? `${(v / 1e4).toFixed(0)}e4` : `${v}`,
      },
      splitLine: { show: false },
    },
  ]

  const bars = data.bars || {}
  const candles = dates.map((_, i) => [
    bars.open?.[i] ?? null,
    bars.close?.[i] ?? null,
    bars.low?.[i] ?? null,
    bars.high?.[i] ?? null,
  ])

  const series: any[] = [
    {
      name: 'Price',
      type: 'candlestick',
      data: candles,
      xAxisIndex: priceIdx,
      yAxisIndex: priceIdx,
      itemStyle: {
        color: '#dc2626',
        color0: '#059669',
        borderColor: '#dc2626',
        borderColor0: '#059669',
      },
    },
  ]

  const seriesEntries = Object.entries(data.series || {}) as [string, (number | null)[]][]
  seriesEntries.forEach(([name, values], i) => {
    series.push({
      name,
      type: 'line',
      data: values,
      xAxisIndex: signalIdx,
      yAxisIndex: signalIdx,
      showSymbol: false,
      smooth: false,
      lineStyle: { width: 1.3, color: PALETTE[i % PALETTE.length] },
      itemStyle: { color: PALETTE[i % PALETTE.length] },
    })
  })

  series.push({
    name: 'Volume',
    type: 'bar',
    data: bars.volume || [],
    xAxisIndex: volumeIdx,
    yAxisIndex: volumeIdx,
    itemStyle: { color: 'rgba(59, 130, 246, 0.35)' },
  })

  chart.setOption(
    {
      animation: false,
      backgroundColor: 'transparent',
      grid: grids,
      xAxis,
      yAxis,
      series,
      legend: {
        show: seriesEntries.length > 0,
        top: 0,
        left: 58,
        textStyle: { fontSize: 10, color: '#6b7280' },
        itemWidth: 14,
        itemHeight: 8,
      },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross' },
        backgroundColor: '#1a1a2e',
        borderWidth: 0,
        textStyle: { color: '#fff', fontSize: 11 },
      },
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      dataZoom: [
        { type: 'inside', xAxisIndex: grids.map((_, i) => i), start: 60, end: 100 },
        {
          type: 'slider',
          xAxisIndex: grids.map((_, i) => i),
          bottom: 2,
          height: 16,
          start: 60,
          end: 100,
          borderColor: '#e5e7eb',
          fillerColor: 'rgba(59, 130, 246, 0.12)',
          handleStyle: { color: '#3b82f6' },
          textStyle: { fontSize: 9, color: '#6b7280' },
        },
      ],
    },
    true,
  )
}

function onResize() {
  chart?.resize()
}

watch(activeKey, key => {
  const def = catalog.value.find(i => i.key === key)
  if (def) applyParams(def)
  load()
})

onMounted(async () => {
  await loadCatalog()
  await load()
  window.addEventListener('resize', onResize)
})

onUnmounted(() => {
  window.removeEventListener('resize', onResize)
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Indicators</h2>
        <span class="sub">Technical indicator library over daily bars · back-adjusted prices</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-primary btn-sm" :disabled="loading" @click="load">
          {{ loading ? 'Computing…' : 'Compute' }}
        </button>
      </div>
    </div>

    <div class="indicator-layout">
      <div class="card indicator-side">
        <div class="side-section">
          <div class="side-title">Indicator</div>
          <select v-model="category" class="select-sm side-select">
            <option value="">All categories</option>
            <option v-for="c in categories" :key="c.key" :value="c.key">{{ c.label }}</option>
          </select>
          <div class="indicator-list">
            <template v-for="[cat, items] in groupedIndicators" :key="cat">
              <div class="side-subtitle">{{ categories.find(c => c.key === cat)?.label || cat }}</div>
              <button
                v-for="item in items"
                :key="item.key"
                class="indicator-item"
                :class="{ active: item.key === activeKey }"
                :title="item.description"
                @click="activeKey = item.key"
              >
                {{ item.label }}
              </button>
            </template>
          </div>
        </div>

        <div v-if="active" class="side-section">
          <div class="side-title">Parameters</div>
          <div v-for="p in active.params" :key="p.name" class="param-row">
            <label>{{ p.label }}</label>
            <input
              v-model.number="params[p.name]"
              class="param-input"
              type="number"
              :min="p.minimum"
              :max="p.maximum"
              :step="p.step"
            />
          </div>
          <div v-if="!active.params.length" class="sub">This indicator has no parameters.</div>
        </div>

        <div class="side-section">
          <div class="side-title">Instrument</div>
          <div class="symbol-picker">
            <input
              v-model="symbolInput"
              class="param-input wide"
              placeholder="600000.SH"
              @focus="searchSymbols"
              @input="searchSymbols"
              @keyup.enter="load"
            />
            <div v-if="symbolOpen && symbolOptions.length" class="symbol-menu">
              <button
                v-for="s in symbolOptions"
                :key="s.ts_code"
                class="symbol-row"
                @click="pickSymbol(s)"
              >
                <span class="mono">{{ s.ts_code }}</span>
                <span>{{ s.name }}</span>
              </button>
            </div>
          </div>
          <div v-if="selectedSymbol" class="sub">
            {{ selectedSymbol.name }} · {{ selectedSymbol.industry || 'n/a' }}
          </div>
        </div>

        <div class="side-section">
          <div class="side-title">Window</div>
          <div class="param-row">
            <label>Start</label>
            <input v-model="startDate" class="param-input" type="date" />
          </div>
          <div class="param-row">
            <label>End</label>
            <input v-model="endDate" class="param-input" type="date" />
          </div>
        </div>
      </div>

      <div class="card indicator-main">
        <div class="detail-head">
          <div>
            <h3>{{ active?.label || 'Indicator' }}</h3>
            <span class="sub">{{ active?.description }}</span>
          </div>
          <div class="value-chips">
            <span v-for="v in latestValues" :key="v.name" class="value-chip">
              <span class="chip-name">{{ v.name }}</span>
              <span class="chip-value">{{ v.value === null ? '—' : v.value.toFixed(3) }}</span>
            </span>
          </div>
        </div>

        <div v-if="loading" class="placeholder"><p>Computing…</p></div>
        <div v-else-if="!values" class="placeholder"><p>No data loaded.</p></div>
        <div v-else ref="chartEl" class="indicator-chart"></div>

        <div v-if="active" class="formula">
          <span class="chip-name">Formula</span>
          <span class="mono">{{ active.formula }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.indicator-layout {
  display: grid;
  grid-template-columns: 260px minmax(0, 1fr);
  gap: 12px;
  align-items: start;
}
@media (max-width: 900px) {
  .indicator-layout { grid-template-columns: 1fr; }
}
.indicator-side { padding: 12px; }
.side-section { margin-bottom: 14px; }
.side-title {
  font-size: 9px;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text2);
  margin-bottom: 6px;
}
.side-subtitle {
  font-size: 9px;
  color: var(--text2);
  opacity: 0.8;
  margin: 8px 0 4px;
}
.side-select { width: 100%; margin-bottom: 8px; }
.indicator-list {
  max-height: 260px;
  overflow-y: auto;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 4px;
}
.indicator-item {
  display: block;
  width: 100%;
  text-align: left;
  padding: 4px 8px;
  border: none;
  background: transparent;
  border-radius: 4px;
  font-size: 12px;
  cursor: pointer;
  color: var(--text);
}
.indicator-item:hover { background: var(--hover); }
.indicator-item.active { background: var(--selected-bg); color: var(--primary); font-weight: 600; }
.param-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
}
.param-row label { font-size: 11px; color: var(--text2); }
.param-input {
  width: 96px;
  padding: 3px 6px;
  border: 1px solid var(--border);
  border-radius: 5px;
  font-size: 12px;
  color: var(--text);
  outline: none;
}
.param-input.wide { width: 100%; }
.param-input:focus { border-color: var(--primary); }
.symbol-picker { position: relative; }
.symbol-menu {
  position: absolute;
  z-index: 20;
  top: 100%;
  left: 0;
  right: 0;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 6px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);
  max-height: 220px;
  overflow-y: auto;
}
.symbol-row {
  display: flex;
  gap: 8px;
  width: 100%;
  padding: 5px 8px;
  border: none;
  background: transparent;
  font-size: 11px;
  cursor: pointer;
  text-align: left;
  color: var(--text);
}
.symbol-row:hover { background: var(--hover); }
.indicator-main { padding: 12px; }
.indicator-chart { width: 100%; height: 520px; }
.value-chips { display: flex; gap: 8px; flex-wrap: wrap; }
.value-chip {
  display: inline-flex;
  gap: 6px;
  align-items: baseline;
  padding: 2px 8px;
  border: 1px solid var(--border);
  border-radius: 99px;
  font-size: 11px;
}
.chip-name { font-size: 9px; text-transform: uppercase; color: var(--text2); letter-spacing: 0.05em; }
.chip-value { font-family: var(--mono); }
.formula {
  display: flex;
  gap: 8px;
  align-items: baseline;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--border);
  font-size: 11px;
  color: var(--text2);
}
</style>
