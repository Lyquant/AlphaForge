<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { t } from '../../i18n'
import { useMarketsStore } from '../../stores/markets'
import EquityCurveChart from '../charts/EquityCurveChart.vue'

const props = withDefaults(
  defineProps<{
    points?: any[]
    baselines?: Array<{ label?: string; points: any[] }>
    metrics?: Record<string, any>
    market?: string
    showBenchmark?: boolean
    height?: number
    /** Let the pane take the height its card leaves instead of a fixed one. */
    fill?: boolean
  }>(),
  {
    points: () => [],
    baselines: () => [],
    metrics: () => ({}),
    market: 'cn_a',
    showBenchmark: true,
    height: 250,
    fill: false,
  },
)

const markets = useMarketsStore()
const barsPerYear = computed(() => markets.market(props.market)?.bars_per_year || 252)

const VIEWS = [
  { key: 'equity', label: 'Equity' },
  { key: 'monthly', label: 'Monthly' },
  { key: 'rolling', label: 'Rolling' },
] as const
const view = ref<'equity' | 'monthly' | 'rolling'>('equity')

const rows = computed(() =>
  (props.points || [])
    .map(point => ({
      date: String(point.trade_date || point.date || '').slice(0, 10),
      equity: Number(point.equity ?? point.value ?? 0),
      drawdown: Number(point.drawdown ?? 0),
    }))
    .filter(point => point.date && Number.isFinite(point.equity) && point.equity > 0)
    .sort((a, b) => a.date.localeCompare(b.date)),
)

/** Monthly returns: last equity of a month over the previous month's last. */
const monthlyRows = computed(() => {
  const points = rows.value
  if (points.length < 2) return []
  const monthEnd = new Map<string, number>()
  for (const point of points) monthEnd.set(point.date.slice(0, 7), point.equity)
  const months = [...monthEnd.entries()].sort((a, b) => a[0].localeCompare(b[0]))
  const byYear = new Map<number, { year: number; months: (number | null)[]; total: number | null }>()
  let previous = points[0].equity
  let previousYearEnd = points[0].equity
  for (const [key, value] of months) {
    const year = Number(key.slice(0, 4))
    const month = Number(key.slice(5, 7))
    const change = value / previous - 1
    previous = value
    if (!byYear.has(year)) byYear.set(year, { year, months: Array(12).fill(null), total: null })
    const row = byYear.get(year)!
    row.months[month - 1] = change
    if (month === 12 || key === months[months.length - 1][0]) row.total = value / previousYearEnd - 1
    if (month === 12) previousYearEnd = value
  }
  return [...byYear.values()].sort((a, b) => b.year - a.year)
})

const monthSummary = computed(() => {
  const values = monthlyRows.value.flatMap(row => row.months).filter((v): v is number => v !== null)
  if (!values.length) return null
  return { best: Math.max(...values), worst: Math.min(...values), count: values.length }
})

function cellStyle(value: number | null) {
  if (value === null) return {}
  const strength = Math.min(0.55, Math.abs(value) * 4)
  return {
    background: value >= 0 ? `rgba(16, 185, 129, ${strength})` : `rgba(239, 68, 68, ${strength})`,
    color: strength > 0.3 ? '#fff' : 'var(--text)',
  }
}

/** Rolling Sharpe over one year of bars, annualised by the market's calendar. */
const rolling = computed(() => {
  const points = rows.value
  const window = Math.max(20, Math.round(barsPerYear.value))
  if (points.length <= window) return []
  const returns: number[] = []
  for (let index = 1; index < points.length; index += 1) {
    returns.push(points[index].equity / points[index - 1].equity - 1)
  }
  const out: Array<{ date: string; value: number }> = []
  let sum = 0
  let sumSq = 0
  for (let index = 0; index < returns.length; index += 1) {
    sum += returns[index]
    sumSq += returns[index] * returns[index]
    if (index >= window) {
      sum -= returns[index - window]
      sumSq -= returns[index - window] * returns[index - window]
    }
    if (index >= window - 1) {
      const mean = sum / window
      const std = Math.sqrt(Math.max(0, sumSq / window - mean * mean))
      out.push({
        date: points[index + 1].date,
        value: std > 0 ? (mean / std) * Math.sqrt(barsPerYear.value) : 0,
      })
    }
  }
  return out
})

const underwater = computed(() => {
  let longest = 0
  let current = 0
  for (const point of rows.value) {
    if (point.drawdown < -1e-9) {
      current += 1
      longest = Math.max(longest, current)
    } else {
      current = 0
    }
  }
  return { longest, current }
})

const rollingStats = computed(() => {
  const values = rolling.value.map(item => item.value).sort((a, b) => a - b)
  if (!values.length) return null
  return { median: values[Math.floor(values.length / 2)], min: values[0] }
})

const hasDrawdownDays = computed(
  () => props.metrics?.max_drawdown_days !== undefined && props.metrics?.max_drawdown_days !== null,
)

const chartEl = ref<HTMLElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null

function render() {
  if (!chartEl.value || !rolling.value.length) return
  if (!chart || chart.getDom() !== chartEl.value) {
    chart?.dispose()
    chart = echarts.init(chartEl.value)
    observer?.disconnect()
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(chartEl.value)
  }
  chart.setOption(
    {
      animation: false,
      backgroundColor: 'transparent',
      grid: { left: 40, right: 12, top: 14, bottom: 20 },
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#1a1a2e',
        borderWidth: 0,
        textStyle: { color: '#fff', fontSize: 11 },
      },
      xAxis: {
        type: 'category',
        data: rolling.value.map(item => item.date),
        boundaryGap: false,
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#e5e7eb' } },
        axisLabel: { fontSize: 9, color: '#6b7280' },
      },
      yAxis: {
        type: 'value',
        scale: true,
        axisLabel: { fontSize: 9, color: '#6b7280' },
        splitLine: { lineStyle: { color: '#f0f2f5' } },
      },
      series: [
        {
          name: t('Rolling Sharpe'),
          type: 'line',
          data: rolling.value.map(item => Number(item.value.toFixed(3))),
          showSymbol: false,
          lineStyle: { width: 1.2, color: '#8b5cf6' },
          itemStyle: { color: '#8b5cf6' },
          areaStyle: { color: 'rgba(139, 92, 246, 0.08)' },
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: '#94a3b8', type: 'dashed', width: 1 },
            label: { show: false },
            data: [{ yAxis: 0 }],
          },
        },
      ],
    },
    true,
  )
  requestAnimationFrame(() => chart?.resize())
}

watch(
  () => [props.points, props.market, view.value],
  async () => {
    await nextTick()
    if (view.value === 'rolling') render()
  },
  { deep: true },
)

onMounted(async () => {
  if (!markets.catalog) void markets.load()
  await nextTick()
  if (view.value === 'rolling') render()
})

onUnmounted(() => {
  observer?.disconnect()
  observer = null
  chart?.dispose()
  chart = null
})

const monthLabels = ['01', '02', '03', '04', '05', '06', '07', '08', '09', '10', '11', '12']

function pct(value: number | null) {
  return value === null ? '—' : `${(value * 100).toFixed(1)}%`
}
</script>

<template>
  <div class="run-analytics">
    <div class="ra-bar">
      <div class="ra-tabs">
        <button
          v-for="item in VIEWS"
          :key="item.key"
          class="ra-tab"
          :class="{ active: view === item.key }"
          @click="view = item.key"
        >{{ t(item.label) }}</button>
      </div>
      <div class="ra-note sub">
        <template v-if="view === 'monthly' && monthSummary">
          {{ t('Monthly returns') }} (%)
          · {{ t('{n} months', { n: monthSummary.count }) }}
          · {{ t('best {best} · worst {worst}', { best: pct(monthSummary.best), worst: pct(monthSummary.worst) }) }}
        </template>
        <template v-else-if="view === 'rolling' && rollingStats">
          {{ barsPerYear }} {{ t('bars per year') }}
          · {{ t('median {median} · min {min}', {
            median: rollingStats.median.toFixed(2),
            min: rollingStats.min.toFixed(2),
          }) }}
        </template>
      </div>
    </div>

    <div class="ra-body" :class="{ fill }" :style="fill ? undefined : { height: `${height}px` }">
      <EquityCurveChart
        v-if="view === 'equity'"
        :points="points"
        :baselines="baselines"
        :show-benchmark="showBenchmark"
        :height="fill ? 0 : height"
      />

      <div v-else-if="view === 'monthly'" class="ra-scroll">
        <table v-if="monthlyRows.length" class="af monthly-table">
          <thead>
            <tr>
              <th>{{ t('Year') }}</th>
              <th v-for="label in monthLabels" :key="label" class="num">{{ label }}</th>
              <th class="num">{{ t('Year return') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in monthlyRows" :key="row.year">
              <td class="mono">{{ row.year }}</td>
              <td
                v-for="(value, index) in row.months"
                :key="index"
                class="num mono month-cell"
                :style="cellStyle(value)"
              >{{ value === null ? '' : (value * 100).toFixed(1) }}</td>
              <td class="num mono year-cell" :class="(row.total ?? 0) >= 0 ? 'pos' : 'neg'">
                {{ pct(row.total) }}
              </td>
            </tr>
          </tbody>
        </table>
        <div v-else class="empty-inline sub">{{ t('No monthly history yet.') }}</div>
      </div>

      <div v-else class="ra-rolling">
        <div
          ref="chartEl"
          class="ra-chart"
          :style="fill ? { flex: 1, height: 'auto' } : { height: `${height - 22}px` }"
        ></div>
        <div class="ra-stats sub">
          <template v-if="hasDrawdownDays">
            {{ t('Max drawdown days') }} {{ metrics.max_drawdown_days }}
            <template v-if="metrics.recovery_days !== undefined && metrics.recovery_days !== null">
              · {{ t('Recovery days') }} {{ metrics.recovery_days }}
            </template>
            ·
          </template>
          <template v-else>
            {{ t('Longest time under water: {n} bars', { n: underwater.longest }) }} ·
          </template>
          {{ t('Currently under water: {n} bars', { n: underwater.current }) }}
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.run-analytics { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.ra-bar { display: flex; align-items: center; gap: 10px; min-height: 24px; }
.ra-tabs {
  display: inline-flex;
  padding: 2px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--bg);
}
.ra-tab {
  padding: 2px 9px;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: var(--text2);
  font-size: 10.5px;
  cursor: pointer;
}
.ra-tab:hover { color: var(--text); }
.ra-tab.active { background: var(--card); color: var(--text); box-shadow: var(--shadow-sm, 0 1px 2px rgba(0, 0, 0, 0.06)); }
.ra-note { margin-left: auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ra-body { min-height: 0; min-width: 0; }
.ra-body.fill { flex: 1; }
.run-analytics.fill { flex: 1; min-height: 0; }
.ra-scroll { height: 100%; overflow: auto; }
.monthly-table { font-size: 10px; }
.monthly-table th, .monthly-table td { padding: 2px 2px; white-space: nowrap; }
.month-cell { text-align: right; min-width: 30px; }
.year-cell { font-weight: 600; }
.ra-rolling { display: flex; flex-direction: column; height: 100%; }
.ra-chart { width: 100%; }
.ra-stats { margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
