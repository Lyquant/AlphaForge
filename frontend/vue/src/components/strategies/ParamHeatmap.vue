<script setup lang="ts">
import * as echarts from 'echarts'
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { t } from '../../i18n'

const props = withDefaults(
  defineProps<{
    xKey: string
    yKey: string
    xs: string[]
    ys: string[]
    /** [xIndex, yIndex, value, runId] per cell; null value = no run. */
    cells?: Array<[number, number, number | null, string]>
    metricKey?: string
    height?: number
  }>(),
  { cells: () => [], metricKey: 'sharpe', height: 230 },
)

const emit = defineEmits<{ selectRun: [runId: string] }>()

const el = ref<HTMLElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null
let clickBound = false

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
    clickBound = false
    observer?.disconnect()
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(el.value)
  }
  const data = props.cells
    .filter(cell => cell[2] !== null)
    .map(cell => [cell[0], cell[1], cell[2]])
  const values = data.map(cell => Number(cell[2]))
  const min = values.length ? Math.min(...values) : 0
  const max = values.length ? Math.max(...values) : 1
  const showLabel = props.xs.length * props.ys.length <= 24
  chart.setOption(
    {
      animation: false,
      backgroundColor: 'transparent',
      grid: { left: 54, right: 64, top: 12, bottom: 42 },
      tooltip: {
        backgroundColor: '#1a1a2e',
        borderWidth: 0,
        textStyle: { color: '#fff', fontSize: 11 },
        formatter: (item: any) => {
          const [x, y, value] = item.data
          return `${props.xKey}=${props.xs[x]} · ${props.yKey}=${props.ys[y]}<br/>${fmt(Number(value))}`
        },
      },
      xAxis: {
        type: 'category',
        data: props.xs,
        name: props.xKey,
        nameLocation: 'middle',
        nameGap: 26,
        nameTextStyle: { fontSize: 10, color: '#4b5563' },
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#dcdfe5' } },
        axisLabel: { fontSize: 10, color: '#4b5563' },
        splitArea: { show: true },
      },
      yAxis: {
        type: 'category',
        data: props.ys,
        name: props.yKey,
        nameTextStyle: { fontSize: 10, color: '#4b5563' },
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#dcdfe5' } },
        axisLabel: { fontSize: 10, color: '#4b5563' },
        splitArea: { show: true },
      },
      visualMap: {
        min,
        max: max === min ? min + 1 : max,
        calculable: false,
        orient: 'vertical',
        right: 4,
        top: 'middle',
        itemWidth: 10,
        itemHeight: 90,
        textStyle: { fontSize: 10, color: '#4b5563' },
        formatter: (value: any) => (isPct() ? `${(Number(value) * 100).toFixed(0)}%` : Number(value).toFixed(2)),
        inRange: { color: ['#fee2e2', '#fde68a', '#bbf7d0', '#86efac', '#22c55e'] },
      },
      series: [
        {
          type: 'heatmap',
          data,
          label: {
            show: showLabel,
            fontSize: 10,
            formatter: (item: any) => fmt(Number(item.data[2])),
          },
          emphasis: { itemStyle: { borderColor: '#1a1a2e', borderWidth: 1 } },
          itemStyle: { borderColor: '#fff', borderWidth: 1 },
        },
      ],
    },
    true,
  )
  if (!clickBound) {
    chart.on('click', (params: any) => {
      const [x, y] = params.data || []
      const cell = props.cells.find(item => item[0] === x && item[1] === y)
      if (cell?.[3]) emit('selectRun', cell[3])
    })
    clickBound = true
  }
  requestAnimationFrame(() => chart?.resize())
}

watch(
  () => [props.cells, props.xs, props.ys, props.metricKey],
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
  <div class="param-heatmap">
    <div class="param-heatmap-label">{{ t('Parameter surface') }}</div>
    <div ref="el" class="param-heatmap-canvas" :style="{ height: `${height}px` }"></div>
  </div>
</template>

<style scoped>
.param-heatmap { min-width: 0; }
.param-heatmap-label {
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--text2);
  margin-bottom: 2px;
}
.param-heatmap-canvas { width: 100%; }
</style>
