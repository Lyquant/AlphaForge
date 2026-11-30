<script setup lang="ts">
import * as echarts from 'echarts'
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { t } from '../../i18n'

const props = withDefaults(
  defineProps<{
    points?: any[]
    height?: number
  }>(),
  {
    points: () => [],
    height: 260,
  },
)

const chartEl = ref<HTMLElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null

function compact(value: number) {
  const abs = Math.abs(value)
  if (abs >= 1e9) return `${(value / 1e9).toFixed(2)}B`
  if (abs >= 1e6) return `${(value / 1e6).toFixed(3)}M`
  if (abs >= 1e3) return `${(value / 1e3).toFixed(1)}k`
  return `${value.toFixed(0)}`
}

function money(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return Math.round(Number(value)).toLocaleString()
}

function render() {
  if (!chartEl.value || !props.points.length) return
  if (!chart || chart.getDom() !== chartEl.value) {
    chart?.dispose()
    chart = echarts.init(chartEl.value)
    observer?.disconnect()
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(chartEl.value)
  }

  const rows = props.points.map((point: any) => ({
    date: String(point.trade_date || point.date || '').slice(0, 16),
    equity: Number(point.equity) || 0,
  }))
  const dates = rows.map(row => row.date)
  const equity = rows.map(row => row.equity)
  const dailyPnl = rows.map((row, index) =>
    index === 0 ? null : row.equity - rows[index - 1].equity,
  )

  chart.setOption(
    {
      animationDuration: 320,
      backgroundColor: 'transparent',
      grid: [
        { left: 66, right: 18, top: 34, height: '52%' },
        { left: 66, right: 18, top: '74%', height: '18%' },
      ],
      legend: {
        top: 4,
        left: 66,
        itemWidth: 14,
        itemHeight: 8,
        textStyle: { fontSize: 10, color: '#6b7280' },
      },
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#1a1a2e',
        borderWidth: 0,
        textStyle: { color: '#fff', fontSize: 11 },
        axisPointer: { type: 'line', lineStyle: { color: '#94a3b8' } },
        formatter: (items: any[]) => {
          const date = items[0]?.axisValue || ''
          const eq = items.find(item => item.seriesName === t('Equity'))?.value
          const pnl = items.find(item => item.seriesName === t('Daily P&L'))?.value
          const lines = [`<b>${date}</b>`]
          if (eq !== undefined && eq !== null) lines.push(`${t('Equity')}: ${money(eq)}`)
          if (pnl !== undefined && pnl !== null) {
            const tone = Number(pnl) >= 0 ? '#34d399' : '#f87171'
            lines.push(`${t('Daily P&L')}: <span style="color:${tone}">${Number(pnl) >= 0 ? '+' : ''}${money(pnl)}</span>`)
          }
          return lines.join('<br/>')
        },
      },
      xAxis: [
        {
          type: 'category',
          data: dates,
          gridIndex: 0,
          boundaryGap: false,
          axisLabel: { show: false },
          axisTick: { show: false },
          axisLine: { lineStyle: { color: '#e5e7eb' } },
        },
        {
          type: 'category',
          data: dates,
          gridIndex: 1,
          boundaryGap: true,
          axisLabel: { fontSize: 9, color: '#6b7280' },
          axisTick: { show: false },
          axisLine: { lineStyle: { color: '#e5e7eb' } },
        },
      ],
      yAxis: [
        {
          type: 'value',
          gridIndex: 0,
          scale: true,
          splitNumber: 4,
          axisLabel: { fontSize: 9, color: '#6b7280', formatter: (value: number) => compact(value) },
          splitLine: { lineStyle: { color: '#f1f5f9' } },
        },
        {
          type: 'value',
          gridIndex: 1,
          splitNumber: 2,
          axisLabel: { fontSize: 9, color: '#6b7280', formatter: (value: number) => compact(value) },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: t('Equity'),
          type: 'line',
          data: equity,
          showSymbol: equity.length <= 80,
          symbolSize: 4,
          lineStyle: { width: 2, color: '#3b82f6' },
          itemStyle: { color: '#3b82f6' },
          areaStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: 'rgba(59, 130, 246, 0.22)' },
              { offset: 1, color: 'rgba(59, 130, 246, 0.01)' },
            ]),
          },
        },
        {
          name: t('Daily P&L'),
          type: 'bar',
          xAxisIndex: 1,
          yAxisIndex: 1,
          itemStyle: { color: '#059669' },
          data: dailyPnl.map((value: number | null) => ({
            value,
            itemStyle: { color: (value ?? 0) >= 0 ? 'rgba(5, 150, 105, 0.75)' : 'rgba(220, 38, 38, 0.72)' },
          })),
          barMaxWidth: 16,
        },
      ],
    },
    true,
  )
  requestAnimationFrame(() => chart?.resize())
}

watch(
  () => props.points,
  async () => {
    await nextTick()
    render()
  },
  { deep: true },
)

onMounted(async () => {
  await nextTick()
  render()
})

onUnmounted(() => {
  observer?.disconnect()
  observer = null
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div class="performance-chart" :style="{ height: `${height}px` }">
    <div v-if="!points.length" class="performance-empty sub">{{ t('No equity snapshots yet.') }}</div>
    <div v-else ref="chartEl" class="performance-canvas"></div>
  </div>
</template>

<style scoped>
.performance-chart { width: 100%; min-height: 140px; }
.performance-canvas { width: 100%; height: 100%; }
.performance-empty { display: grid; place-items: center; height: 100%; font-size: 11px; }
</style>
