<script setup lang="ts">
/**
 * Fundamental Data — manage cross-sectional / fundamental data quality.
 * Shows data coverage, anomaly detection, industry mapping, and report lag.
 */
import { ref, computed, onMounted } from 'vue'
import * as echarts from 'echarts'
import api from '@/services/client'

const loading = ref(true)
const error = ref('')
const dataOverview = ref<any>(null)
const anomalyList = ref<any[]>([])
const industryCoverage = ref<any>(null)

let coverageChart: echarts.ECharts | null = null
let industryChart: echarts.ECharts | null = null

async function loadData() {
  loading.value = true; error.value = ''
  try {
    const resp = await api.get('/factor/fundamental/overview') as any
    dataOverview.value = resp.overview || {}
    anomalyList.value = resp.anomalies || []
    industryCoverage.value = resp.industry || {}
    await renderCharts()
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Failed to load fundamental data'
  } finally {
    loading.value = false
  }
}

async function renderCharts() {
  await renderCoverageChart()
  await renderIndustryChart()
}

async function renderCoverageChart() {
  const el = document.getElementById('coverage-chart')
  if (!el || !dataOverview.value) return
  coverageChart?.dispose()
  coverageChart = echarts.init(el)

  const ts = dataOverview.value.timeseries || []
  coverageChart.setOption({
    title: { text: 'Daily Fundamental Data Coverage', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 30, right: 16, bottom: 28, left: 56 },
    xAxis: { type: 'category', data: ts.map((d: any) => d.date?.slice(5, 10) || ''), axisLabel: { fontSize: 9, rotate: 30 } },
    yAxis: { type: 'value', splitLine: { show: false }, axisLabel: { fontSize: 9 } },
    tooltip: { trigger: 'axis' },
    series: [
      { name: 'PE data', type: 'line', data: ts.map((d: any) => d.pe_count || 0), smooth: true, showSymbol: false, lineStyle: { width: 2, color: '#3b82f6' } },
      { name: 'ROE data', type: 'line', data: ts.map((d: any) => d.roe_count || 0), smooth: true, showSymbol: false, lineStyle: { width: 1.5, color: '#f59e0b', type: 'dashed' } },
    ],
  })
}

async function renderIndustryChart() {
  const el = document.getElementById('industry-chart')
  if (!el || !industryCoverage.value) return
  industryChart?.dispose()
  industryChart = echarts.init(el)

  const ind = industryCoverage.value.top_industries || []
  if (!ind.length) return
  industryChart.setOption({
    title: { text: 'Top Industries by Stock Count', left: 'center', textStyle: { fontSize: 11, color: '#6b7280' } },
    grid: { top: 30, right: 16, bottom: 28, left: 100 },
    xAxis: { type: 'value', splitLine: { show: false }, axisLabel: { fontSize: 9 } },
    yAxis: { type: 'category', data: ind.map((i: any) => i.industry).reverse(), axisLabel: { fontSize: 8 } },
    series: [{ type: 'bar', data: ind.map((i: any) => i.count).reverse(), itemStyle: { color: '#3b82f6' }, barMaxWidth: 16 }],
  })
}

function fmtDate(d: string) { return d ? d.slice(0, 10) : '—' }
function fmtPct(v: number) { return (v * 100).toFixed(1) + '%' }

onMounted(loadData)
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Fundamental Data</h2>
        <span class="stats">Coverage · Quality · Industry · Report Lag</span>
      </div>
      <button class="btn btn-sm" @click="loadData">↻ Refresh</button>
    </div>

    <div v-if="loading" class="loading"><div class="spinner"></div><p>Loading...</p></div>
    <div v-else-if="error" class="error-banner">{{ error }}</div>

    <template v-else-if="dataOverview">
      <!-- Coverage Stats -->
      <div class="metrics-grid">
        <div class="metric-card">
          <span class="metric-label">Total Symbols</span>
          <span class="metric-value">{{ dataOverview.total_symbols?.toLocaleString() ?? 0 }}</span>
        </div>
        <div class="metric-card">
          <span class="metric-label">PE Data Dates</span>
          <span class="metric-value">{{ dataOverview.pe_dates ?? 0 }}</span>
        </div>
        <div class="metric-card">
          <span class="metric-label">Avg PE Coverage</span>
          <span class="metric-value">{{ fmtPct(dataOverview.pe_coverage ?? 0) }}</span>
        </div>
        <div class="metric-card">
          <span class="metric-label">Industries</span>
          <span class="metric-value">{{ industryCoverage?.total_industries ?? 0 }}</span>
        </div>
        <div class="metric-card">
          <span class="metric-label">Latest Report</span>
          <span class="metric-value">{{ fmtDate(dataOverview.latest_report_date ?? '') }}</span>
        </div>
        <div class="metric-card">
          <span class="metric-label">Anomalies</span>
          <span class="metric-value neg">{{ anomalyList.length }}</span>
        </div>
      </div>

      <!-- Charts -->
      <div class="charts-grid" style="margin-top: 12px;">
        <div class="card">
          <div id="coverage-chart" class="chart"></div>
        </div>
        <div class="card">
          <div id="industry-chart" class="chart"></div>
        </div>
      </div>

      <!-- Anomalies -->
      <div class="card" style="margin-top: 12px;">
        <div class="card-header">
          <span class="card-title">Data Anomalies ({{ anomalyList.length }})</span>
        </div>
        <table v-if="anomalyList.length" class="af anomaly-table">
          <thead>
            <tr><th>Code</th><th>Date</th><th>Field</th><th>Value</th><th>Issue</th></tr>
          </thead>
          <tbody>
            <tr v-for="a in anomalyList.slice(0, 50)" :key="a.code + a.date + a.field">
              <td class="mono">{{ a.code }}</td>
              <td class="mono">{{ fmtDate(a.date) }}</td>
              <td>{{ a.field }}</td>
              <td class="mono">{{ a.value }}</td>
              <td><span class="anomaly-tag" :class="'tag-' + a.severity">{{ a.issue }}</span></td>
            </tr>
          </tbody>
        </table>
        <div v-else class="placeholder">No anomalies found.</div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }

.metrics-grid { display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; }
@media (max-width: 1000px) { .metrics-grid { grid-template-columns: repeat(3, 1fr); } }
.metric-card { text-align: center; padding: 12px 8px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.metric-label { font-size: 9px; color: var(--text2); text-transform: uppercase; display: block; }
.metric-value { font-size: 16px; font-weight: 700; display: block; }
.metric-value.neg { color: #dc2626; }

.charts-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
@media (max-width: 900px) { .charts-grid { grid-template-columns: 1fr; } }
.chart { height: 260px; width: 100%; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-title { font-size: 10px; text-transform: uppercase; color: var(--text2); font-weight: 600; margin-bottom: 10px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }

.anomaly-table { width: 100%; border-collapse: collapse; font-size: 11px; }
.anomaly-table th { text-align: left; padding: 4px 8px; color: var(--text2); font-weight: 600; font-size: 10px; border-bottom: 1px solid var(--border); }
.anomaly-table td { padding: 3px 8px; border-bottom: 1px solid var(--border); }

.anomaly-tag { font-size: 9px; padding: 1px 6px; border-radius: 3px; font-weight: 600; }
.tag-warning { background: #fef3c7; color: #92400e; }
.tag-critical { background: #fee2e2; color: #991b1b; }

.placeholder { text-align: center; color: var(--text2); padding: 30px; font-size: 13px; }
.loading { text-align: center; padding: 60px; color: var(--text2); }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }
.error-banner { background: #fef2f2; color: #dc2626; padding: 10px 14px; border-radius: 8px; margin-bottom: 16px; font-size: 13px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.mono { font-family: var(--mono); }
</style>
