<script setup lang="ts">
import * as echarts from 'echarts'
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { t } from '../../i18n'

const props = withDefaults(
  defineProps<{
    points?: any[]
    /** Other runs to draw dashed against `points`, already labelled by the page. */
    baselines?: Array<{ label?: string; points: any[] }>
    height?: number
    showBenchmark?: boolean
    showDrawdown?: boolean
    emptyText?: string
  }>(),
  {
    points: () => [],
    baselines: () => [],
    height: 260,
    showBenchmark: true,
    showDrawdown: true,
    emptyText: 'No equity curve yet.',
  },
)

const BASELINE_COLORS = ['#f59e0b', '#8b5cf6', '#14b8a6']

const chartEl = ref<HTMLElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null

function compact(value: number) {
  const abs = Math.abs(value)
  if (abs >= 1e8) return `${(value / 1e8).toFixed(1)}e8`
  if (abs >= 1e6) return `${(value / 1e6).toFixed(1)}M`
  if (abs >= 1e3) return `${(value / 1e3).toFixed(0)}k`
  return `${Math.round(value)}`
}

const day = (point: any) => String(point.trade_date || point.date || '').slice(0, 10)
const equityOf = (point: any) => Number(point.equity ?? point.value ?? 0)

function render() {
  if (!chartEl.value || !props.points.length) return
  if (!chart || chart.getDom() !== chartEl.value) {
    chart?.dispose()
    chart = echarts.init(chartEl.value)
    observer?.disconnect()
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(chartEl.value)
  }

  const points = props.points
  const baselines = (props.baselines || []).filter(item => item.points?.length)
  const hasBaselines = baselines.length > 0

  const selectedByDate = new Map<string, any>()
  for (const point of points) selectedByDate.set(day(point), point)
  const selectedDates = points.map(day)

  // Runs may cover different windows. Comparing them only makes sense on the
  // dates they share, so the chart clips to the common window when one exists.
  let dates = selectedDates
  if (hasBaselines) {
    const starts = [selectedDates[0], ...baselines.map(item => day(item.points[0]))].filter(Boolean)
    const ends = [
      selectedDates[selectedDates.length - 1],
      ...baselines.map(item => day(item.points[item.points.length - 1])),
    ].filter(Boolean)
    const start = [...starts].sort().at(-1) || ''
    const end = [...ends].sort()[0] || ''
    if (start && end && start <= end) {
      const shared = selectedDates.filter(date => date >= start && date <= end)
      if (shared.length > 1) dates = shared
    }
  }

  const values: (number | null)[] = dates.map((date) => {
    const point = selectedByDate.get(date)
    return point ? equityOf(point) : null
  })
  const benchmarkValues: (number | null)[] = dates.map((date) => {
    const point = selectedByDate.get(date)
    return point && Number.isFinite(Number(point.benchmark)) ? Number(point.benchmark) : null
  })
  const drawdown: (number | null)[] = dates.map((date) => {
    const point = selectedByDate.get(date)
    return point ? Number(point.drawdown || 0) * 100 : null
  })

  const selectedStart = values.find(value => value !== null)
  const baselineSeries = baselines.map((item, index) => {
    const byDate = new Map<string, any>()
    for (const point of item.points) byDate.set(day(point), point)
    const first = dates.map(date => byDate.get(date)).find(Boolean)
    // Rebase onto the selected run's starting capital so the lines overlay.
    const scale = selectedStart && first ? Number(selectedStart) / (equityOf(first) || 1) : 1
    return {
      name: item.label || `${t('Baseline')} ${index + 1}`,
      color: BASELINE_COLORS[index % BASELINE_COLORS.length],
      values: dates.map((date) => {
        const point = byDate.get(date)
        return point ? equityOf(point) * scale : null
      }),
      drawdown: dates.map((date) => {
        const point = byDate.get(date)
        return point ? Number(point.drawdown || 0) * 100 : null
      }),
    }
  })

  const hasBenchmark =
    props.showBenchmark
    && benchmarkValues.some(value => value !== null && Number.isFinite(value) && value !== 0)
  const hasDrawdown =
    props.showDrawdown && points.some(point => Number.isFinite(Number(point.drawdown)))

  const grids = hasDrawdown
    ? [
        { left: 56, right: 16, top: 26, height: '56%' },
        { left: 56, right: 16, top: '74%', height: '18%' },
      ]
    : [{ left: 56, right: 16, top: 26, bottom: 28 }]

  const xAxis = grids.map((_, index) => ({
    type: 'category' as const,
    data: dates,
    gridIndex: index,
    boundaryGap: false,
    axisTick: { show: false },
    axisLine: { lineStyle: { color: '#dcdfe5' } },
    axisLabel: { show: !hasDrawdown || index === 1, fontSize: 10, color: '#4b5563' },
    axisPointer: { label: { backgroundColor: '#1a1a2e' } },
  }))

  const yAxis = [
    {
      type: 'value' as const,
      gridIndex: 0,
      scale: true,
      axisLabel: { fontSize: 10, color: '#4b5563', formatter: compact },
      splitLine: { lineStyle: { color: '#e9ecf1' } },
    },
    ...(hasDrawdown
      ? [
          {
            type: 'value' as const,
            gridIndex: 1,
            splitNumber: 2,
            axisLabel: { fontSize: 9, color: '#6b7280', formatter: '{value}%' },
            splitLine: { lineStyle: { color: '#e9ecf1' } },
          },
        ]
      : []),
  ]

  const series: any[] = [
    {
      name: t('Equity'),
      type: 'line',
      data: values,
      showSymbol: false,
      lineStyle: { width: 1.8, color: '#3b82f6' },
      itemStyle: { color: '#3b82f6' },
      areaStyle: {
        color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
          { offset: 0, color: 'rgba(59, 130, 246, 0.13)' },
          { offset: 1, color: 'rgba(59, 130, 246, 0)' },
        ]),
      },
    },
  ]
  if (hasBenchmark) {
    series.push({
      name: t('Benchmark'),
      type: 'line',
      data: benchmarkValues,
      showSymbol: false,
      lineStyle: { width: 1.1, color: '#94a3b8', type: 'dashed' },
      itemStyle: { color: '#94a3b8' },
    })
  }
  for (const baseline of baselineSeries) {
    series.push({
      name: baseline.name,
      type: 'line',
      data: baseline.values,
      showSymbol: false,
      lineStyle: { width: 1.3, color: baseline.color, type: 'dashed' },
      itemStyle: { color: baseline.color },
    })
  }
  if (hasDrawdown) {
    series.push({
      name: t('Drawdown'),
      type: 'line',
      data: drawdown,
      xAxisIndex: 1,
      yAxisIndex: 1,
      showSymbol: false,
      areaStyle: { color: 'rgba(220, 38, 38, 0.11)' },
      lineStyle: { width: 1, color: '#dc2626' },
      itemStyle: { color: '#dc2626' },
    })
  }
  if (hasDrawdown) {
    for (const baseline of baselineSeries) {
      series.push({
        name: `${baseline.name} · ${t('Drawdown')}`,
        type: 'line',
        data: baseline.drawdown,
        xAxisIndex: 1,
        yAxisIndex: 1,
        showSymbol: false,
        lineStyle: { width: 1, color: baseline.color, type: 'dashed', opacity: 0.8 },
        itemStyle: { color: baseline.color },
      })
    }
  }

  const money = (value: any) =>
    value === null || value === undefined ? '—' : compact(Number(value))

  chart.setOption(
    {
      animation: false,
      backgroundColor: 'transparent',
      grid: grids,
      legend: {
        show: hasBenchmark || hasDrawdown || hasBaselines,
        top: 0,
        left: 56,
        itemWidth: 14,
        itemHeight: 8,
        textStyle: { fontSize: 10, color: '#4b5563' },
        // Baseline drawdowns are colour-matched to their equity line; listing
        // them too would double the legend for no information.
        data: [
          t('Equity'),
          ...(hasBenchmark ? [t('Benchmark')] : []),
          ...baselineSeries.map(item => item.name),
          ...(hasDrawdown ? [t('Drawdown')] : []),
        ],
      },
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#1a1a2e',
        borderWidth: 0,
        textStyle: { color: '#fff', fontSize: 11 },
        axisPointer: { type: 'cross' },
        // Comparing runs is about the gap at a date, so the tooltip states it
        // instead of making the reader subtract lines.
        formatter: hasBaselines
          ? (items: any[]) => {
              const index = items?.[0]?.dataIndex ?? 0
              const selected = values[index]
              const rows = [`<strong>${dates[index] ?? ''}</strong>`, `${t('Equity')}: ${money(selected)}`]
              for (const baseline of baselineSeries) {
                const value = baseline.values[index]
                const gap =
                  selected !== null && value !== null ? Number(selected) - Number(value) : null
                rows.push(
                  `${baseline.name}: ${money(value)}${
                    gap === null ? '' : ` (${gap >= 0 ? '+' : ''}${compact(gap)})`
                  }`,
                )
              }
              rows.push(
                `${t('Drawdown')}: ${drawdown[index] === null ? '—' : `${Number(drawdown[index]).toFixed(2)}%`}`,
              )
              return rows.join('<br/>')
            }
          : undefined,
      },
      xAxis,
      yAxis,
      series,
    },
    true,
  )
  requestAnimationFrame(() => chart?.resize())
}

watch(
  () => [props.points, props.baselines],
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
  <div class="equity-curve" :style="height ? { height: `${height}px` } : { height: '100%' }">
    <div v-if="!points.length" class="equity-empty sub">{{ t(emptyText) }}</div>
    <div v-else ref="chartEl" class="equity-canvas"></div>
  </div>
</template>

<style scoped>
.equity-curve {
  width: 100%;
  min-height: 120px;
}
.equity-canvas {
  width: 100%;
  height: 100%;
}
.equity-empty {
  display: grid;
  place-items: center;
  height: 100%;
  font-size: 11px;
}
</style>
