<script setup lang="ts">
import { computed } from 'vue'
import HomeChart from '../home/HomeChart.vue'
import { t } from '../../i18n'
import type { ChartStrategy } from '../../types'

const props = defineProps<{
  strategies: ChartStrategy[]
  collapsed: boolean
}>()

const emit = defineEmits<{
  toggle: [id: string]
  remove: [id: string]
  openRun: [runId: string]
  'update:collapsed': [value: boolean]
}>()

const collapsed = computed({
  get: () => props.collapsed,
  set: (value: boolean) => emit('update:collapsed', value),
})
const visible = computed(() =>
  props.strategies.filter(
    (item) => item.visible && item.status === 'ready' && item.equity.length,
  ),
)

function pct(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return `${(Number(value) * 100).toFixed(1)}%`
}

function num(value: number | null | undefined, digits = 2) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return Number(value).toFixed(digits)
}

const chartOption = computed(() => {
  const rows = visible.value
  const dateSet = new Set<string>()
  for (const item of rows) for (const point of item.equity) dateSet.add(point.date)
  const dates = [...dateSet].sort()

  const series: any[] = []
  for (const item of rows) {
    const first = item.equity.find((point) => Number.isFinite(point.equity) && point.equity !== 0)
    if (!first) continue
    const base = first.equity
    const map = new Map(item.equity.map((point) => [point.date, (point.equity / base) * 100]))
    series.push({
      name: item.strategyName,
      type: 'line',
      showSymbol: false,
      data: dates.map((date) => map.get(date) ?? null),
      lineStyle: { width: 1.6, color: item.color },
      itemStyle: { color: item.color },
    })
  }

  const withBenchmark = rows.find((item) =>
    item.equity.some((point) => point.benchmark !== null && point.benchmark !== undefined),
  )
  if (withBenchmark) {
    const first = withBenchmark.equity.find(
      (point) => point.benchmark !== null && point.benchmark !== undefined && Number(point.benchmark) !== 0,
    )
    if (first?.benchmark) {
      const base = Number(first.benchmark)
      const map = new Map(
        withBenchmark.equity
          .filter((point) => point.benchmark !== null && point.benchmark !== undefined)
          .map((point) => [point.date, (Number(point.benchmark) / base) * 100]),
      )
      series.push({
        name: t('Benchmark'),
        type: 'line',
        showSymbol: false,
        data: dates.map((date) => map.get(date) ?? null),
        lineStyle: { width: 1, color: '#9ca3af', type: 'dashed' },
        itemStyle: { color: '#9ca3af' },
      })
    }
  }

  return {
    animation: false,
    backgroundColor: 'transparent',
    grid: { left: 46, right: 12, top: 26, bottom: 28 },
    xAxis: {
      type: 'category',
      data: dates,
      axisTick: { show: false },
      axisLabel: { fontSize: 9, color: '#6b7280' },
      axisLine: { lineStyle: { color: '#e5e7eb' } },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { fontSize: 9, color: '#6b7280' },
      splitLine: { lineStyle: { color: '#f0f2f5' } },
    },
    tooltip: {
      trigger: 'axis',
      backgroundColor: '#1a1a2e',
      borderWidth: 0,
      textStyle: { color: '#fff', fontSize: 11 },
    },
    legend: { top: 0, left: 46, textStyle: { fontSize: 9, color: '#6b7280' }, itemWidth: 12, itemHeight: 7 },
    dataZoom: [{ type: 'inside', start: 55, end: 100 }],
    series,
  }
})

</script>

<template>
  <div class="card strategy-tester">
    <div class="tester-head">
      <div class="tester-title">
        <h3>{{ t('Strategy tester') }}</h3>
        <span class="badge gray">{{ strategies.length }}</span>
      </div>
      <button class="btn btn-xs" @click="collapsed = !collapsed">
        {{ collapsed ? t('Show') : t('Hide') }}
      </button>
    </div>

    <div v-if="!collapsed" class="tester-body">
      <div class="tester-cards">
        <div v-for="item in strategies" :key="item.id" class="tester-card">
          <div class="card-head">
            <span class="dot" :style="{ background: item.color }"></span>
            <span class="card-name">{{ item.strategyName }}</span>
            <button class="icon-btn" :title="item.visible ? t('Hide') : t('Show')" @click="emit('toggle', item.id)">
              {{ item.visible ? '◉' : '◌' }}
            </button>
            <button class="icon-btn" :title="t('Open backtest')" @click="emit('openRun', item.runId)">↗</button>
            <button class="icon-btn danger" :title="t('Remove strategy')" @click="emit('remove', item.id)">×</button>
          </div>
          <div class="sub run-name">{{ item.runName }}</div>
          <div v-if="item.status === 'error'" class="form-error">{{ item.error }}</div>
          <div v-else class="metric-grid">
            <span>{{ t('Return') }}<b>{{ pct(item.metrics?.total_return) }}</b></span>
            <span>Sharpe<b>{{ num(item.metrics?.sharpe) }}</b></span>
            <span>{{ t('Max drawdown') }}<b>{{ pct(item.metrics?.max_drawdown) }}</b></span>
            <span>{{ t('Win rate') }}<b>{{ pct(item.metrics?.win_rate) }}</b></span>
            <span>{{ t('Trades') }}<b>{{ item.metrics?.trade_count ?? '—' }}</b></span>
            <span>{{ t('Markers') }}<b>{{ item.markers.length }}</b></span>
          </div>
        </div>
      </div>
      <HomeChart v-if="visible.length" :options="chartOption" height="170px" />
      <div v-else class="sub">{{ t('Show a strategy to see its equity curve.') }}</div>
    </div>
  </div>
</template>

<style scoped>
.strategy-tester { padding: 10px 12px; margin-top: 10px; }
.tester-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.tester-title { display: flex; align-items: center; gap: 8px; }
.tester-title h3 { font-size: 13px; }
.tester-body { margin-top: 8px; display: flex; flex-direction: column; gap: 8px; }
.tester-cards { display: flex; flex-wrap: wrap; gap: 8px; }
.tester-card { border: 1px solid var(--border); border-radius: 8px; padding: 6px 10px; min-width: 220px; flex: 1 1 220px; }
.card-head { display: flex; align-items: center; gap: 6px; }
.dot { width: 8px; height: 8px; border-radius: 2px; flex: none; }
.card-name { font-size: 12px; font-weight: 600; flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.run-name { font-size: 10px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.metric-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 4px 8px; margin-top: 4px; }
.metric-grid span { display: flex; flex-direction: column; font-size: 9px; color: var(--text2); }
.metric-grid b { font-size: 11px; color: var(--text); font-weight: 600; }
.icon-btn { border: none; background: transparent; color: var(--text2); cursor: pointer; font-size: 11px; padding: 0 2px; }
.icon-btn.danger { color: var(--red); }
</style>
