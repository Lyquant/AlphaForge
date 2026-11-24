<script setup lang="ts">
import * as echarts from 'echarts'
import { onMounted, onUnmounted, ref, watch } from 'vue'

const props = withDefaults(defineProps<{ options: any; height?: string }>(), { height: '260px' })

const el = ref<HTMLElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null

function render() {
  if (!el.value || !props.options) return
  if (!chart) {
    chart = echarts.init(el.value)
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(el.value)
  }
  chart.setOption(props.options, true)
}

onMounted(render)
watch(() => props.options, render)
onUnmounted(() => {
  observer?.disconnect()
  observer = null
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div ref="el" class="home-chart" :style="{ height }" />
</template>

<style scoped>
.home-chart { width: 100%; min-height: 120px; }
</style>
