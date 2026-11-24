<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, nextTick, onMounted, onUnmounted, ref, watch, watchEffect } from 'vue'
import AfModal from '../components/AfModal.vue'
import MarketPicker from '../components/MarketPicker.vue'
import { indicatorsApi, scriptsApi } from '../services/indicators'
import { useSidebarStore } from '../stores/sidebar'
import { useToast } from '../stores/toast'
import type { IndicatorDef, IndicatorSymbol } from '../types'
import type {
  AlertRow,
  Drawing,
  IndicatorParam,
  PlotMeta,
  ScriptRow,
  TradingViewCatalog,
  TradingViewScript,
} from '../services/indicators'

const { addToast } = useToast()
const sidebar = useSidebarStore()
const OWNER = 'indicators'

const PALETTE = ['#3b82f6', '#f59e0b', '#8b5cf6', '#10b981', '#ef4444', '#06b6d4']

const catalog = ref<IndicatorDef[]>([])
const categories = ref<{ key: string; label: string }[]>([])
const activeKey = ref('ma')
const params = ref<Record<string, any>>({})

const market = ref('cn_a')
const indicatorUniverse = ref('all')
const symbolInput = ref('600000.SH')
const placeholders: Record<string, string> = {
  cn_a: '600000.SH',
  us: 'AAPL',
  hk: '00700.HK',
  crypto: 'BTC/USDT',
  forex: 'EURUSD',
  futures: 'GC00Y',
}

watch(market, (key) => {
  selectedSymbol.value = null
  symbolInput.value = placeholders[key] || ''
  values.value = null
})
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
let observer: ResizeObserver | null = null

const active = computed(() => catalog.value.find(i => i.key === activeKey.value) || null)
const categoryLabel = (key: string) => categories.value.find(c => c.key === key)?.label || key

const tvCatalog = ref<TradingViewCatalog | null>(null)
const tvScript = ref<TradingViewScript | null>(null)
const tvLoading = ref(false)
const isTradingView = computed(
  () => activeKey.value.startsWith('tv-') || activeKey.value.startsWith('tvb-'),
)
const tvItems = computed(() => {
  if (!tvCatalog.value) return []
  const seen = new Set<string>()
  const items: { key: string; label: string; group: string; hint?: string }[] = []
  for (const list of tvCatalog.value.lists) {
    for (const script of list.scripts) {
      if (seen.has(script.key)) continue
      seen.add(script.key)
      items.push({
        key: script.key,
        label: script.name,
        group: list.label,
        hint: script.computable ? `${script.author} · py` : script.author,
      })
    }
  }
  return items
})
const latestValues = computed(() => {
  if (!values.value?.series) return []
  return Object.entries(values.value.series).map(([name, series]) => {
    const last = [...(series as (number | null)[])].reverse().find(v => v !== null)
    return { name, value: last ?? null }
  })
})

const alerts = computed<AlertRow[]>(() => (values.value?.alerts || []) as AlertRow[])
const tables = computed<Drawing[]>(() =>
  ((values.value?.drawings || []) as Drawing[]).filter(d => d.kind === 'table'),
)
function tableRows(table: Drawing) {
  return Math.max(1, Number(table.rows) || 1)
}
function tableColumns(table: Drawing) {
  return Math.max(1, Number(table.columns) || 1)
}
function tableCell(table: Drawing, row: number, column: number) {
  return table.cells?.[`${row},${column}`] || null
}
function tablePosition(position?: string) {
  return `pos-${position || 'top_right'}`
}

function applyParams(def: IndicatorDef) {
  const next: Record<string, any> = {}
  for (const p of def.params) next[p.name] = p.default
  params.value = next
}

const SOURCES = ['open', 'high', 'low', 'close', 'hl2', 'hlc3', 'ohlc4', 'volume']
function paramOptions(p: IndicatorParam) {
  return p.kind === 'source' ? SOURCES : p.options || []
}

const scripts = ref<ScriptRow[]>([])
const scriptOpen = ref(false)
const scriptEditing = ref<string | null>(null)
const scriptKey = ref('')
const scriptName = ref('')
const scriptAuthor = ref('')
const scriptSource = ref('')
const scriptStatus = ref('draft')
const scriptError = ref('')
const scriptBusy = ref(false)
const scriptVersions = ref<any[]>([])
const rollbackVersion = ref<number | null>(null)

const SCRIPT_TEMPLATE = `from alphaforge.runtime import indicator, Input

@indicator(
    key="user_ma",
    label="User MA",
    overlay=True,
    bars_back=250,
    inputs=[Input.int("window", "Window", 20, 1, 200)],
    outputs=["ma"],
)
class UserMA:
    def on_bar(self, bar, ctx):
        ctx.plot("ma", ctx.ta.sma(self.window), color="#3b82f6")
`

function formatError(e: any): string {
  const detail = e?.response?.data?.detail
  if (Array.isArray(detail)) return detail.join('; ')
  return typeof detail === 'string' ? detail : e?.message || 'Request failed'
}

async function loadScriptVersions(key: string) {
  try {
    const res = (await scriptsApi.versions(key)) as any
    scriptVersions.value = res.versions || []
    rollbackVersion.value = scriptVersions.value[0]?.version ?? null
  } catch {
    scriptVersions.value = []
    rollbackVersion.value = null
  }
}

async function loadScripts() {
  try {
    const res = (await scriptsApi.list()) as any
    scripts.value = res.scripts || []
  } catch {
    scripts.value = []
  }
}

function newScript() {
  scriptEditing.value = null
  scriptKey.value = ''
  scriptName.value = ''
  scriptAuthor.value = ''
  scriptSource.value = SCRIPT_TEMPLATE
  scriptStatus.value = 'draft'
  scriptError.value = ''
  scriptVersions.value = []
  rollbackVersion.value = null
  scriptOpen.value = true
}

async function editScript(row: ScriptRow) {
  try {
    const detail = (await scriptsApi.get(row.script_key)) as any
    scriptEditing.value = detail.script_key
    scriptKey.value = detail.script_key
    scriptName.value = detail.name || ''
    scriptAuthor.value = detail.author || ''
    scriptSource.value = detail.source || ''
    scriptStatus.value = detail.status || 'draft'
    scriptError.value = detail.error || ''
    await loadScriptVersions(detail.script_key)
    scriptOpen.value = true
  } catch (e: any) {
    addToast(formatError(e), 'error')
  }
}

async function saveScript(): Promise<boolean> {
  scriptBusy.value = true
  scriptError.value = ''
  try {
    if (scriptEditing.value) {
      await scriptsApi.update(scriptEditing.value, {
        source: scriptSource.value,
        author: scriptAuthor.value,
      })
    } else {
      const key = scriptKey.value.trim().toLowerCase()
      const created = (await scriptsApi.create({
        key,
        name: scriptName.value || key,
        source: scriptSource.value,
        author: scriptAuthor.value,
      })) as any
      scriptEditing.value = created.script_key
      scriptKey.value = created.script_key
    }
    await loadScripts()
    const row = scripts.value.find(s => s.script_key === scriptEditing.value)
    scriptStatus.value = row?.status || 'draft'
    addToast('Script saved', 'success')
    return true
  } catch (e: any) {
    scriptError.value = formatError(e)
    addToast(scriptError.value, 'error')
    return false
  } finally {
    scriptBusy.value = false
  }
}

async function validateScript() {
  if (!scriptEditing.value && !(await saveScript())) return
  if (!scriptEditing.value) return
  scriptBusy.value = true
  scriptError.value = ''
  try {
    const res = (await scriptsApi.validate(scriptEditing.value)) as any
    scriptStatus.value = res.status || 'validated'
    scriptError.value = res.error || ''
    await loadScripts()
    addToast('Validated', 'success')
  } catch (e: any) {
    scriptError.value = formatError(e)
    addToast(scriptError.value, 'error')
  } finally {
    scriptBusy.value = false
  }
}

async function activateScript() {
  if (!scriptEditing.value) return
  scriptBusy.value = true
  try {
    const res = (await scriptsApi.activate(scriptEditing.value)) as any
    scriptStatus.value = res.status || 'active'
    await Promise.all([loadScripts(), loadCatalog()])
    addToast('Activated — the script is now in the library', 'success')
  } catch (e: any) {
    scriptError.value = formatError(e)
    addToast(scriptError.value, 'error')
  } finally {
    scriptBusy.value = false
  }
}

async function disableScript() {
  if (!scriptEditing.value) return
  scriptBusy.value = true
  try {
    const res = (await scriptsApi.disable(scriptEditing.value)) as any
    scriptStatus.value = res.status || 'disabled'
    await Promise.all([loadScripts(), loadCatalog()])
    addToast('Disabled', 'success')
  } catch (e: any) {
    scriptError.value = formatError(e)
    addToast(scriptError.value, 'error')
  } finally {
    scriptBusy.value = false
  }
}

async function rollbackScript() {
  if (!scriptEditing.value || rollbackVersion.value === null) return
  scriptBusy.value = true
  try {
    const res = (await scriptsApi.rollback(scriptEditing.value, rollbackVersion.value)) as any
    scriptStatus.value = res.status || 'draft'
    scriptSource.value = res.source || scriptSource.value
    scriptError.value = ''
    await loadScriptVersions(scriptEditing.value)
    await loadScripts()
    addToast(`Rolled back to v${rollbackVersion.value}`, 'success')
  } catch (e: any) {
    scriptError.value = formatError(e)
    addToast(scriptError.value, 'error')
  } finally {
    scriptBusy.value = false
  }
}

async function removeScript() {
  if (!scriptEditing.value) return
  if (!window.confirm(`Delete ${scriptEditing.value} and all its versions?`)) return
  scriptBusy.value = true
  try {
    await scriptsApi.remove(scriptEditing.value)
    scriptOpen.value = false
    scriptEditing.value = null
    await Promise.all([loadScripts(), loadCatalog()])
    addToast('Deleted', 'success')
  } catch (e: any) {
    scriptError.value = formatError(e)
    addToast(scriptError.value, 'error')
  } finally {
    scriptBusy.value = false
  }
}

async function loadCatalog() {
  try {
    const res = (await indicatorsApi.catalog()) as any
    catalog.value = res.indicators || []
    categories.value = res.categories || []
    if (catalog.value.length && !catalog.value.some(i => i.key === activeKey.value)) {
      activeKey.value = catalog.value[0].key
    }
    const fallback = active.value ?? catalog.value[0]
    if (fallback) applyParams(fallback)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Failed to load the indicator catalog', 'error')
  }
  try {
    tvCatalog.value = (await indicatorsApi.tradingview()) as any
  } catch {
    tvCatalog.value = null
  }
}

async function loadTradingViewScript(key: string) {
  tvLoading.value = true
  tvScript.value = null
  values.value = null
  chart?.dispose()
  chart = null
  try {
    tvScript.value = (await indicatorsApi.tradingviewScript(key)) as any
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not load the TradingView script', 'error')
  } finally {
    tvLoading.value = false
  }
}

function sourceNote(script: TradingViewScript) {
  if (script.catalog_kind === 'standard' || script.catalog_kind === 'candlestick') {
    return 'Built-in TradingView study: its Pine code is compiled into the app and is not exposed.'
  }
  return 'This script is not open source; TradingView does not expose its Pine code.'
}

async function searchSymbols() {
  try {
    const res = (await indicatorsApi.symbols(market.value, symbolQuery.value, 20)) as any
    symbolOptions.value = res.symbols || []
    symbolOpen.value = true
  } catch {
    symbolOptions.value = []
  }
}

function pickSymbol(row: IndicatorSymbol) {
  selectedSymbol.value = row
  symbolInput.value = row.symbol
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
      market: market.value,
      symbol: tsCode,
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

function drawingSeries(items: Drawing[], dates: string[], xIndex: number, yIndex: number) {
  return {
    name: 'Drawings',
    type: 'custom',
    xAxisIndex: xIndex,
    yAxisIndex: yIndex,
    clip: true,
    silent: true,
    z: 10,
    encode: { x: 0, y: 1 },
    data: items.map(drawing => {
      const x = Number(
        drawing.kind === 'box' ? drawing.left : drawing.kind === 'line' ? drawing.x1 : drawing.x,
      )
      const y = Number(
        drawing.kind === 'box' ? drawing.top : drawing.kind === 'line' ? drawing.y1 : drawing.y,
      )
      return { value: [dates[x] ?? x, y], drawing }
    }),
    renderItem: (params: any, api: any) => {
      const d = items[params.dataIndex] as Drawing
      if (!d) return null
      const point = (x: number, y: number) => api.coord([dates[x] ?? x, y])
      if (d.kind === 'box') {
        const a = point(Number(d.left), Number(d.top))
        const b = point(Number(d.right), Number(d.bottom))
        if (!a || !b) return null
        return {
          type: 'rect',
          shape: {
            x: Math.min(a[0], b[0]),
            y: Math.min(a[1], b[1]),
            width: Math.abs(b[0] - a[0]),
            height: Math.abs(b[1] - a[1]),
          },
          style: {
            fill: d.color || 'rgba(59, 130, 246, 0.10)',
            stroke: d.border_color || d.color || '#3b82f6',
            lineWidth: Number(d.border_width) || 1,
          },
        }
      }
      if (d.kind === 'line') {
        const a = point(Number(d.x1), Number(d.y1))
        const b = point(Number(d.x2), Number(d.y2))
        if (!a || !b) return null
        return {
          type: 'line',
          shape: { x1: a[0], y1: a[1], x2: b[0], y2: b[1] },
          style: {
            stroke: d.color || '#3b82f6',
            lineWidth: Number(d.width) || 1,
            lineDash: d.style === 'dashed' ? [5, 5] : d.style === 'dotted' ? [2, 3] : undefined,
          },
        }
      }
      if (d.kind === 'label') {
        const p = point(Number(d.x), Number(d.y))
        if (!p) return null
        return {
          type: 'text',
          style: {
            x: p[0],
            y: p[1],
            text: String(d.text ?? ''),
            fill: d.text_color || d.color || '#111827',
            font: '11px sans-serif',
            align: d.align || 'left',
            verticalAlign: d.vertical_align || 'bottom',
            backgroundColor: d.bgcolor || 'transparent',
            padding: [2, 4],
          },
          z2: 20,
        }
      }
      return null
    },
  }
}

function markPointLabels(items: Drawing[], dates: string[]) {
  return {
    symbol: 'circle',
    symbolSize: 1,
    silent: true,
    itemStyle: { color: 'transparent', borderWidth: 0 },
    label: { show: true, position: 'top', fontSize: 11, color: '#111827', padding: [2, 4] },
    data: items.map(drawing => ({
      coord: [dates[Number(drawing.x)] ?? Number(drawing.x), Number(drawing.y)],
      label: {
        show: true,
        formatter: String(drawing.text ?? ''),
        color: drawing.text_color || drawing.color || '#111827',
        backgroundColor: drawing.bgcolor || 'transparent',
        padding: [2, 4],
        position: 'top',
      },
    })),
  }
}

function renderChart(data: any) {
  if (!chartEl.value) return
  if (!chart || chart.getDom() !== chartEl.value) {
    chart?.dispose()
    chart = echarts.init(chartEl.value)
    observer?.disconnect()
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(chartEl.value)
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

  const plotMeta = new Map<string, PlotMeta>(
    ((data.plots || []) as PlotMeta[]).map(plot => [plot.name, plot]),
  )
  const seriesEntries = Object.entries(data.series || {}) as [string, (number | null)[]][]
  seriesEntries.forEach(([name, values], i) => {
    const meta = plotMeta.get(name)
    const color = meta?.color || PALETTE[i % PALETTE.length]
    const target = meta?.panel === 'overlay' ? priceIdx : signalIdx
    series.push({
      name,
      type: 'line',
      data: values,
      xAxisIndex: target,
      yAxisIndex: target,
      showSymbol: false,
      smooth: false,
      lineStyle: { width: 1.3, color },
      itemStyle: { color },
    })
  })

  const drawings = (data.drawings || []) as Drawing[]
  const isPanel = (drawing: Drawing, panel: string) => (drawing.panel || 'overlay') === panel
  const shapes = drawings.filter(drawing => drawing.kind === 'box' || drawing.kind === 'line')
  const labels = drawings.filter(drawing => drawing.kind === 'label')
  const overlayShapes = shapes.filter(drawing => isPanel(drawing, 'overlay'))
  const subShapes = shapes.filter(drawing => !isPanel(drawing, 'overlay'))
  const overlayLabels = labels.filter(drawing => isPanel(drawing, 'overlay'))
  const subLabels = labels.filter(drawing => !isPanel(drawing, 'overlay'))
  if (overlayShapes.length) series.push(drawingSeries(overlayShapes, dates, priceIdx, priceIdx))
  if (subShapes.length) series.push(drawingSeries(subShapes, dates, signalIdx, signalIdx))
  if (overlayLabels.length) {
    ;(series[0] as any).markPoint = markPointLabels(overlayLabels, dates)
  }
  if (subLabels.length) {
    const host =
      series.find(item => item.type === 'line' && item.xAxisIndex === signalIdx) || series[0]
    ;(host as any).markPoint = markPointLabels(subLabels, dates)
  }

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
  // The card may still be laying out when the chart is created.
  requestAnimationFrame(() => chart?.resize())
}

function onResize() {
  chart?.resize()
}

watch(activeKey, key => {
  if (key.startsWith('tv-') || key.startsWith('tvb-')) {
    loadTradingViewScript(key).then(() => {
      const port = tvScript.value?.port_key
      const definition = port ? catalog.value.find(i => i.key === port) : null
      if (definition) applyParams(definition)
    })
    return
  }
  const def = catalog.value.find(i => i.key === key)
  if (def) applyParams(def)
  load()
})

watchEffect(() => {
  sidebar.publish({
    owner: OWNER,
    title: 'Indicators',
    active: activeKey.value,
    onSelect: key => { activeKey.value = key },
    items: [
      ...catalog.value.map(item => ({
        key: item.key,
        label: item.label,
        group: categoryLabel(item.category),
      })),
      ...tvItems.value,
    ],
  })
})

onMounted(async () => {
  await loadCatalog()
  await loadScripts()
  await load()
  window.addEventListener('resize', onResize)
})

onUnmounted(() => {
  sidebar.clear(OWNER)
  window.removeEventListener('resize', onResize)
  observer?.disconnect()
  observer = null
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
        <button class="btn btn-sm" @click="newScript">Python</button>
        <button
          v-if="!isTradingView"
          class="btn btn-primary btn-sm"
          :disabled="loading"
          @click="load"
        >
          {{ loading ? 'Computing…' : 'Compute' }}
        </button>
      </div>
    </div>

    <div class="indicator-layout">
      <div class="card indicator-side">
        <template v-if="!isTradingView">
          <div v-if="active" class="side-section">
            <div class="side-title">Parameters</div>
            <div v-for="p in active.params" :key="p.name" class="param-row">
              <label>{{ p.label }}</label>
              <input
                v-if="!p.kind || p.kind === 'int' || p.kind === 'float'"
                v-model.number="params[p.name]"
                class="param-input"
                type="number"
                :min="p.minimum ?? undefined"
                :max="p.maximum ?? undefined"
                :step="p.step ?? undefined"
              />
              <input v-else-if="p.kind === 'bool'" v-model="params[p.name]" type="checkbox" />
              <select
                v-else-if="p.kind === 'enum' || p.kind === 'source'"
                v-model="params[p.name]"
                class="param-input"
              >
                <option v-for="option in paramOptions(p)" :key="option" :value="option">
                  {{ option }}
                </option>
              </select>
              <input
                v-else
                v-model="params[p.name]"
                class="param-input"
                :type="p.kind === 'color' ? 'color' : 'text'"
              />
            </div>
            <div v-if="!active.params.length" class="sub">This indicator has no parameters.</div>
          </div>

          <div class="side-section">
            <div class="side-title">Instrument</div>
            <MarketPicker
              v-model:market="market"
              v-model:universe="indicatorUniverse"
              :show-universe="false"
              :show-interval="false"
              compact
            />
            <div style="height: 6px"></div>
            <div class="symbol-picker">
              <input
                v-model="symbolInput"
                class="param-input wide"
                :placeholder="placeholders[market] || 'symbol'"
                @focus="searchSymbols"
                @input="searchSymbols"
                @keyup.enter="load"
              />
              <div v-if="symbolOpen && symbolOptions.length" class="symbol-menu">
                <button
                  v-for="s in symbolOptions"
                  :key="`${s.market}:${s.symbol}`"
                  class="symbol-row"
                  @click="pickSymbol(s)"
                >
                  <span class="mono">{{ s.symbol }}</span>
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
        </template>

        <div v-else class="side-section">
          <div class="side-title">TradingView library</div>
          <div v-if="tvScript" class="sub">
            By {{ tvScript.author || 'unknown' }} · {{ tvScript.likes.toLocaleString() }} likes
          </div>
          <div v-if="tvScript" class="sub mono">
            {{ Object.entries(tvScript.ranks).map(([k, v]) => `${k} #${v}`).join(' · ') }}
          </div>
          <div class="sub">
            {{
              tvScript?.computable
                ? `Ported to Python as ${tvScript.port_key}; Compute runs our engine.`
                : 'Reference only: this script cannot be expressed as a daily OHLCV series.'
            }}
          </div>
          <a
            v-if="tvScript?.url"
            class="btn btn-sm"
            :href="tvScript.url"
            target="_blank"
            rel="noreferrer"
          >
            Open on TradingView
          </a>
        </div>

        <div class="side-section">
          <div class="side-title">Python scripts</div>
          <button class="btn btn-sm" @click="newScript">New script</button>
          <div v-if="!scripts.length" class="sub" style="margin-top: 6px">No scripts yet.</div>
          <button
            v-for="s in scripts"
            :key="s.script_key"
            class="script-row"
            @click="editScript(s)"
          >
            <span class="script-name">{{ s.name }}</span>
            <span class="script-hint">v{{ s.version }}</span>
            <span class="script-status" :class="s.status">{{ s.status }}</span>
          </button>
        </div>
      </div>

      <div class="card indicator-main">
        <template v-if="isTradingView">
          <div class="detail-head">
            <div>
              <h3>{{ tvScript?.name || 'TradingView script' }}</h3>
              <span v-if="tvScript" class="sub">
                {{ tvScript.author ? `by ${tvScript.author}` : 'unknown author' }} ·
                {{ tvScript.likes.toLocaleString() }} likes · {{ tvScript.kind }}
              </span>
            </div>
            <div class="value-chips">
              <span v-for="(rank, list) in tvScript?.ranks || {}" :key="list" class="value-chip">
                <span class="chip-name">{{ list }}</span>
                <span class="chip-value">#{{ rank }}</span>
              </span>
            </div>
          </div>

          <div v-if="tvLoading" class="placeholder"><p>Loading source…</p></div>
          <div v-else-if="!tvScript" class="placeholder"><p>Nothing loaded.</p></div>
          <template v-else>
            <div v-if="tvScript.computable" class="port-row">
              <span class="chip-name">Python port</span>
              <span class="mono">{{ tvScript.port_key }}</span>
              <button class="btn btn-primary btn-sm" :disabled="loading" @click="load">
                {{ loading ? 'Computing…' : 'Compute' }}
              </button>
            </div>
            <div v-if="loading" class="placeholder"><p>Computing…</p></div>
            <div v-else-if="values" ref="chartEl" class="indicator-chart"></div>
            <pre v-else class="pine-source mono">{{
              tvScript.pine_source || sourceNote(tvScript)
            }}</pre>
          </template>
        </template>

        <template v-else>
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

          <div
            v-for="table in tables"
            :key="table.id"
            class="tv-table"
            :class="tablePosition(table.position)"
          >
            <table>
              <tbody>
                <tr v-for="row in tableRows(table)" :key="row">
                  <td
                    v-for="column in tableColumns(table)"
                    :key="column"
                    :style="{
                      color: tableCell(table, row - 1, column - 1)?.text_color || undefined,
                      background: tableCell(table, row - 1, column - 1)?.bgcolor || undefined,
                    }"
                  >
                    {{ tableCell(table, row - 1, column - 1)?.text || '' }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <div v-if="active" class="formula">
            <span class="chip-name">Formula</span>
            <span class="mono">{{ active.formula }}</span>
          </div>

          <div v-if="alerts.length" class="alert-list">
            <div class="side-title">Alerts · {{ alerts.length }}</div>
            <div
              v-for="(alert, index) in alerts.slice(-10).reverse()"
              :key="`${alert.index}-${index}`"
              class="alert-row"
            >
              <span class="mono">{{ alert.date || '' }}</span>
              <span>{{ alert.message }}</span>
            </div>
          </div>
          <div v-if="values?.truncated" class="sub">
            Output was truncated at the drawing or alert limit.
          </div>
        </template>
      </div>
    </div>

    <AfModal v-if="scriptOpen" title="Python indicator" size="lg" @close="scriptOpen = false">
      <div class="script-form">
        <div class="form-row">
          <label>Key</label>
          <input
            v-model="scriptKey"
            :disabled="!!scriptEditing"
            class="param-input wide"
            placeholder="user_my_indicator"
          />
        </div>
        <div class="form-row">
          <label>Name</label>
          <input v-model="scriptName" class="param-input wide" placeholder="My indicator" />
        </div>
        <div class="form-row">
          <label>Author</label>
          <input v-model="scriptAuthor" class="param-input wide" placeholder="optional" />
        </div>
        <div class="script-meta">
          <span class="script-status" :class="scriptStatus">{{ scriptStatus || 'draft' }}</span>
          <span v-if="scriptError" class="script-error">{{ scriptError }}</span>
        </div>
        <div v-if="scriptVersions.length" class="form-row version-row">
          <label>Version</label>
          <select v-model="rollbackVersion" class="param-input wide">
            <option v-for="version in scriptVersions" :key="version.version" :value="version.version">
              v{{ version.version }} — {{ version.note || 'saved' }}
            </option>
          </select>
          <button
            class="btn btn-sm"
            :disabled="scriptBusy || rollbackVersion === null"
            @click="rollbackScript"
          >
            Rollback
          </button>
        </div>
        <textarea
          v-model="scriptSource"
          class="code-editor mono"
          spellcheck="false"
          wrap="off"
        ></textarea>
        <div class="sub">
          SDK: <span class="mono">@indicator(...)</span> + <span class="mono">on_bar(bar, ctx)</span>;
          outputs via <span class="mono">ctx.plot</span>, <span class="mono">ctx.alert</span>,
          <span class="mono">ctx.ta.*</span>.
        </div>
      </div>
      <template #footer>
        <button class="btn btn-sm" :disabled="scriptBusy" @click="saveScript">Save</button>
        <button
          class="btn btn-sm"
          :disabled="scriptBusy || (!scriptEditing && !scriptKey)"
          @click="validateScript"
        >
          Validate
        </button>
        <button
          class="btn btn-primary btn-sm"
          :disabled="scriptBusy || !scriptEditing"
          @click="activateScript"
        >
          Activate
        </button>
        <button
          class="btn btn-sm"
          :disabled="scriptBusy || !scriptEditing"
          @click="disableScript"
        >
          Disable
        </button>
        <button
          class="btn btn-sm danger"
          :disabled="scriptBusy || !scriptEditing"
          @click="removeScript"
        >
          Delete
        </button>
      </template>
    </AfModal>
  </div>
</template>

<style scoped>
.indicator-layout {
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr);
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
.indicator-main { padding: 12px; position: relative; }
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
.pine-source {
  max-height: 62vh;
  overflow: auto;
  margin: 10px 0 0;
  padding: 12px;
  border-radius: 8px;
  background: #0f172a;
  color: #e2e8f0;
  font-size: 11px;
  line-height: 1.55;
  white-space: pre;
  tab-size: 2;
}
.port-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 10px 0;
}

.script-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  margin-top: 6px;
  padding: 4px 6px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: transparent;
  color: var(--text);
  font-size: 11px;
  cursor: pointer;
  text-align: left;
}
.script-row:hover { background: var(--hover, rgba(0, 0, 0, 0.04)); }
.script-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.script-hint { flex: none; font-size: 9px; color: var(--text2); }
.script-status {
  flex: none;
  padding: 1px 6px;
  border-radius: 99px;
  font-size: 9px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  background: #e5e7eb;
  color: #374151;
}
.script-status.active { background: #dcfce7; color: #166534; }
.script-status.validated { background: #dbeafe; color: #1e40af; }
.script-status.draft { background: #fef3c7; color: #92400e; }
.script-status.disabled { background: #f3f4f6; color: #6b7280; }
.script-form { display: flex; flex-direction: column; gap: 8px; }
.script-form .form-row { display: flex; align-items: center; gap: 8px; }
.script-form .form-row label { width: 64px; font-size: 11px; color: var(--text2); }
.version-row select { flex: 1; }
.script-meta { display: flex; align-items: center; gap: 10px; min-height: 20px; }
.script-error { color: #b91c1c; font-size: 11px; }
.code-editor {
  width: 100%;
  min-height: 360px;
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: #0f172a;
  color: #e2e8f0;
  font-size: 12px;
  line-height: 1.5;
  resize: vertical;
  tab-size: 4;
}

.tv-table {
  position: absolute;
  z-index: 5;
  padding: 4px 6px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.94);
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.08);
  font-size: 10px;
  max-width: 45%;
  overflow: auto;
}
.tv-table table { border-collapse: collapse; }
.tv-table td { padding: 2px 6px; white-space: nowrap; }
.tv-table.pos-top_right { top: 8px; right: 8px; }
.tv-table.pos-top_left { top: 8px; left: 8px; }
.tv-table.pos-bottom_right { bottom: 8px; right: 8px; }
.tv-table.pos-bottom_left { bottom: 8px; left: 8px; }
.tv-table.pos-middle_right { top: 50%; right: 8px; }
.tv-table.pos-middle_left { top: 50%; left: 8px; }
.alert-list {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px solid var(--border);
}
.alert-row {
  display: flex;
  gap: 8px;
  padding: 2px 0;
  font-size: 11px;
  color: var(--text2);
}
</style>
