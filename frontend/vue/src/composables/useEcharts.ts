/**
 * Composable for ECharts lifecycle management.
 *
 * Handles chart initialization, resize observer, and disposal.
 *
 * Usage:
 *   const { chartRef, initChart, option } = useEcharts()
 *   onMounted(() => { initChart() })
 *
 *   // Or with direct API:
 *   const { chartRef, setOption } = useEcharts()
 *   onMounted(() => { chartRef.value && setOption({...}) })
 */
import { ref, onBeforeUnmount, nextTick } from 'vue'
import * as echarts from 'echarts'

function useEcharts() {
  const chartRef = ref<HTMLElement>()
  let chart: echarts.ECharts | null = null
  let resizeObserver: ResizeObserver | null = null

  function getInstance() {
    return chart
  }

  function initChart() {
    if (!chartRef.value) return
    if (chart) chart.dispose()
    chart = echarts.init(chartRef.value)
    // Auto-resize via ResizeObserver
    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(() => {
        chart?.resize()
      })
      resizeObserver.observe(chartRef.value)
    }
  }

  function setOption(option: echarts.EChartsCoreOption, notMerge = false) {
    if (chart) {
      chart.setOption(option, notMerge)
    }
  }

  function dispose() {
    if (resizeObserver) {
      resizeObserver.disconnect()
      resizeObserver = null
    }
    if (chart) {
      chart.dispose()
      chart = null
    }
  }

  function resize() {
    chart?.resize()
  }

  onBeforeUnmount(dispose)

  return { chartRef, initChart, setOption, dispose, resize, getInstance }
}
export { useEcharts }
