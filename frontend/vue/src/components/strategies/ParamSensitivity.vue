<script setup lang="ts">
import * as echarts from 'echarts'
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { t } from '../../i18n'

const props = withDefaults(
  defineProps<{
    label: string
    points?: Array<{ value: string; best: number | null; mean: number | null }>
    metricKey?: string
    height?: number
  }>(),
  { points: () => [], metricKey: 'sharpe', height: 150 },
)

const el = ref<HTMLElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null

function isPct() {
  return ['total_return', 'max_drawdown', 'win_rate'].includes(props.metricKey)
}

function fmt(value: number | null) {
  if (value === null) return '—'
  return isPct() ? `${(value * 100).toFixed(2)}%` : value.toFixed(3)
}

function render() {
  if (!el.value) return
  if (!chart || chart.getDom() !== el.value) {
    chart?.dispose()
    chart = echarts.init(el.value)
    observer?.disconnect()
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(el.value)
  }
  const values = props.points.map(point => point.value)
  chart.setOption(
    {
      animation: false,
      backgroundColor: 'transparent',
      grid: { left: 46, right: 10, top: 26, bottom: 22 },
      legend: { top: 0, left: 46, itemWidth: 12, itemHeight: 7, textStyle: { fontSize: 10, color: '#4b5563' } },
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#1a1a2e',
        borderWidth: 0,
        textStyle: { color: '#fff', fontSize: 11 },
        valueFormatter: (value: any) => fmt(value === null || value === undefined ? null : Number(value)),
      },
      xAxis: {
        type: 'category',
        data: values,
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#dcdfe5' } },
        axisLabel: { fontSize: 10, color: '#4b5563' },
      },
      yAxis: {
        type: 'value',
        scale: true,
        axisLabel: {
          fontSize: 10,
          color: '#4b5563',
          formatter: (value: number) => (isPct() ? `${(value * 100).toFixed(1)}%` : String(value)),
        },
        splitLine: { lineStyle: { color: '#e9ecf1' } },
      },
      series: [
        {
          name: t('Best'),
          type: 'line',
          data: props.points.map(point => point.best),
          showSymbol: true,
          symbolSize: 5,
          lineStyle: { width: 1.4, color: '#3b82f6' },
          itemStyle: { color: '#3b82f6' },
        },
        {
          name: t('Mean'),
          type: 'line',
          data: props.points.map(point => point.mean),
          showSymbol: false,
          lineStyle: { width: 1, color: '#94a3b8', type: 'dashed' },
          itemStyle: { color: '#94a3b8' },
        },
      ],
    },
    true,
  )
  requestAnimationFrame(() => chart?.resize())
}

watch(
  () => [props.points, props.metricKey],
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
  <div class="param-sensitivity">
    <div class="param-sensitivity-label">{{ label }}</div>
    <div ref="el" class="param-sensitivity-canvas" :style="{ height: `${height}px` }"></div>
  </div>
</template>

<style scoped>
.param-sensitivity { min-width: 0; }
.param-sensitivity-label {
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--text2);
  margin-bottom: 2px;
}
.param-sensitivity-canvas { width: 100%; }
</style>
