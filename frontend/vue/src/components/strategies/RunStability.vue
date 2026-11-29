<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { t } from '../../i18n'
import { useMarketsStore } from '../../stores/markets'

const props = withDefaults(
  defineProps<{
    equity?: any[]
    market?: string
    runName?: string
    metrics?: Record<string, any>
    height?: number
  }>(),
  { equity: () => [], market: 'cn_a', runName: '', metrics: () => ({}), height: 150 },
)

const markets = useMarketsStore()

const barsPerYear = computed(() => markets.market(props.market)?.bars_per_year || 252)

const points = computed(() =>
  (props.equity || [])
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
  const rows = points.value
  if (rows.length < 2) return []
  const monthEnd = new Map<string, number>()
  for (const point of rows) monthEnd.set(point.date.slice(0, 7), point.equity)
  const months = [...monthEnd.entries()].sort((a, b) => a[0].localeCompare(b[0]))
  const yearRows = new Map<number, { year: number; months: (number | null)[]; total: number | null }>()
  let previous = rows[0].equity
  let previousYearEnd = rows[0].equity
  for (const [key, value] of months) {
    const year = Number(key.slice(0, 4))
    const month = Number(key.slice(5, 7))
    const change = value / previous - 1
    previous = value
    if (!yearRows.has(year)) yearRows.set(year, { year, months: Array(12).fill(null), total: null })
    const row = yearRows.get(year)!
    row.months[month - 1] = change
    if (month === 12 || key === months[months.length - 1][0]) {
      row.total = value / previousYearEnd - 1
    }
    if (month === 12) previousYearEnd = value
  }
  return [...yearRows.values()].sort((a, b) => b.year - a.year)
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
  const rows = points.value
  const window = Math.max(20, Math.round(barsPerYear.value))
  if (rows.length <= window) return []
  const returns: number[] = []
  for (let index = 1; index < rows.length; index += 1) {
    returns.push(rows[index].equity / rows[index - 1].equity - 1)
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
      const variance = Math.max(0, sumSq / window - mean * mean)
      const std = Math.sqrt(variance)
      out.push({
        date: rows[index + 1].date,
        value: std > 0 ? (mean / std) * Math.sqrt(barsPerYear.value) : 0,
      })
    }
  }
  return out
})

const underwater = computed(() => {
  let longest = 0
  let current = 0
  for (const point of points.value) {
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
  return {
    median: values[Math.floor(values.length / 2)],
    min: values[0],
  }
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
      grid: { left: 46, right: 12, top: 18, bottom: 22 },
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
  () => [props.equity, props.market],
  async () => {
    await nextTick()
    render()
  },
  { deep: true },
)

onMounted(async () => {
  if (!markets.catalog) void markets.load()
  await nextTick()
  render()
})

onUnmounted(() => {
  observer?.disconnect()
  observer = null
  chart?.dispose()
  chart = null
})

const monthLabels = ['01', '02', '03', '04', '05', '06', '07', '08', '09', '10', '11', '12']
</script>

<template>
  <div v-if="monthlyRows.length || rolling.length" class="card stability-card">
    <div class="detail-head">
      <div>
        <h4>{{ t('Returns and stability') }}</h4>
        <span class="sub">{{ runName }} · {{ t('Monthly returns, rolling Sharpe and time under water') }}</span>
      </div>
      <span class="sub stability-bars">{{ barsPerYear }} {{ t('bars per year') }}</span>
    </div>

    <div v-if="monthlyRows.length" class="monthly-block">
      <div class="stability-label">{{ t('Monthly returns') }}</div>
      <div class="table-scroll">
        <table class="af monthly-table">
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
              >{{ value === null ? '' : `${(value * 100).toFixed(1)}%` }}</td>
              <td class="num mono year-cell" :class="(row.total ?? 0) >= 0 ? 'pos' : 'neg'">
                {{ row.total === null ? '—' : `${(row.total * 100).toFixed(1)}%` }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div v-if="rolling.length" class="rolling-block">
      <div class="stability-label">
        {{ t('Rolling Sharpe') }} · {{ barsPerYear }} {{ t('bars') }}
      </div>
      <div ref="chartEl" class="stability-chart" :style="{ height: `${height}px` }"></div>
      <div class="sub stability-stats">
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
        <template v-if="rollingStats">
          · {{ t('Rolling Sharpe median {median} · min {min}', {
            median: rollingStats.median.toFixed(2),
            min: rollingStats.min.toFixed(2),
          }) }}
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stability-card { padding: 12px; }
.stability-card h4 { margin: 0; font-size: 13px; }
.stability-bars { flex: none; }
.stability-label {
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--text2);
  margin: 8px 0 4px;
}
.month-cell { font-size: 10px; min-width: 44px; text-align: right; }
.year-cell { font-weight: 600; }
.rolling-block { margin-top: 6px; }
.stability-chart { width: 100%; }
.stability-stats { margin-top: 4px; }
</style>
