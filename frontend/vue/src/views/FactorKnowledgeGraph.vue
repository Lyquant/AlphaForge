<script setup lang="ts">
/**
 * Factor Knowledge Graph — ECharts force-directed graph showing factor relationships.
 * Nodes: factors (colored by category, sized by |IC|)
 * Edges: correlation (green = positive, red = negative) + category links (dashed)
 */
import { ref, onMounted, onUnmounted, nextTick } from 'vue'
import * as echarts from 'echarts'
import { advancedAnalysisApi } from '@/services/factors'

const loading = ref(false)
const graphData = ref<any>(null)
let chart: echarts.ECharts | null = null
const minCorrelation = ref(0.5)
const topN = ref(50)

async function loadGraph() {
  loading.value = true
  try {
    const resp = await advancedAnalysisApi.knowledgeGraph({
      min_correlation: minCorrelation.value,
      top_n: topN.value,
    }) as any
    graphData.value = resp
    await nextTick()
    renderGraph()
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Failed to load')
  } finally {
    loading.value = false
  }
}

function renderGraph() {
  const el = document.getElementById('knowledge-graph-chart')
  if (!el || !graphData.value) return
  chart?.dispose()
  chart = echarts.init(el)

  const nodes = graphData.value.nodes.map((n: any) => ({
    id: n.id,
    name: n.label,
    value: n.ic_mean || 0,
    symbolSize: n.symbolSize || 20,
    category: n.category,
    itemStyle: { color: n.color },
    label: { show: true, formatter: n.label, fontSize: 10 },
    tooltip: {
      formatter: `<b>${n.label}</b><br/>Category: ${n.category}<br/>IC: ${n.ic_mean}<br/>IR: ${n.ic_ir}<br/>${n.description || ''}`,
    },
  }))

  const edges = graphData.value.edges.map((e: any) => ({
    source: e.source,
    target: e.target,
    label: { show: false },
    lineStyle: e.lineStyle || {},
  }))

  const categories = [...new Set(graphData.value.nodes.map((n: any) => n.category))]

  chart.setOption({
    title: {
      text: `Factor Knowledge Graph (${nodes.length} factors, ${edges.length} edges)`,
      textStyle: { fontSize: 14 },
      left: 'center',
    },
    tooltip: {},
    legend: [{
      data: categories,
      orient: 'vertical',
      left: 'left',
      textStyle: { fontSize: 11 },
    }],
    series: [{
      type: 'graph',
      layout: 'force',
      data: nodes,
      links: edges,
      categories: categories.map(c => ({ name: c })),
      roam: true,
      draggable: true,
      force: {
        repulsion: 200,
        edgeLength: [80, 200],
        gravity: 0.1,
        friction: 0.6,
      },
      emphasis: {
        focus: 'adjacency',
        lineStyle: { width: 4 },
      },
      edgeSymbol: ['none', 'none'],
    }],
  })
}

function handleResize() { chart?.resize() }
onMounted(() => {
  loadGraph()
  window.addEventListener('resize', handleResize)
})
onUnmounted(() => {
  chart?.dispose()
  window.removeEventListener('resize', handleResize)
})
</script>

<template>
  <div class="kg-page">
    <div class="kg-header">
      <h2>🔗 Factor Knowledge Graph</h2>
      <div class="kg-controls">
        <label>Min Correlation:
          <input v-model.number="minCorrelation" type="range" min="0" max="0.9" step="0.1" @change="loadGraph()" />
          <span>{{ minCorrelation.toFixed(1) }}</span>
        </label>
        <label>Factor Count:
          <select v-model.number="topN" @change="loadGraph()">
            <option :value="20">20</option>
            <option :value="50">50</option>
            <option :value="100">100</option>
          </select>
        </label>
        <button class="kg-refresh" @click="loadGraph()" :disabled="loading">🔄 Refresh</button>
      </div>
    </div>
    <div class="kg-chart-container" v-loading="loading">
      <div id="knowledge-graph-chart" class="kg-chart"></div>
    </div>
  </div>
</template>

<style scoped>
.kg-page {
  padding: 20px;
  background: #0f172a;
  min-height: 100vh;
  color: #e2e8f0;
}

.kg-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}

.kg-header h2 {
  font-size: 20px;
  margin: 0;
}

.kg-controls {
  display: flex;
  align-items: center;
  gap: 16px;
}

.kg-controls label {
  font-size: 12px;
  color: #94a3b8;
  display: flex;
  align-items: center;
  gap: 6px;
}

.kg-controls input[type="range"] {
  width: 80px;
}

.kg-controls select {
  background: #334155;
  border: 1px solid #475569;
  color: #e2e8f0;
  padding: 2px 8px;
  border-radius: 4px;
}

.kg-refresh {
  background: #3b82f6;
  border: none;
  padding: 6px 14px;
  border-radius: 4px;
  color: white;
  cursor: pointer;
}

.kg-chart-container {
  height: calc(100vh - 120px);
  border-radius: 8px;
  overflow: hidden;
}

.kg-chart {
  width: 100%;
  height: 100%;
  background: #1e293b;
  border-radius: 8px;
}
</style>
