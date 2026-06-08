<script setup lang="ts">
/**
 * ResearchWorkbench sub-components — modular analysis tabs.
 * These components are designed to be used inside the Research Workbench
 * as tab content, loading on-demand.
 */

import { ref, watch, onMounted, onUnmounted, nextTick } from 'vue'
import * as echarts from 'echarts'
import { advancedAnalysisApi } from '@/services/factors'

// ── Fama-MacBeth Tab ─────────────────────────────────────────────────

export const FamaMacBethTab = {
  props: { factors: { type: Array as () => string[], default: () => [] }, stockPool: { type: String, default: '' } },
  template: `
    <div class="fm-tab">
      <div class="fm-header">
        <h3>Fama-MacBeth Regression</h3>
        <p class="fm-desc">Cross-sectional regression + time-series t-test for factor risk premium</p>
        <button class="fm-run-btn" @click="runRegression" :disabled="loading || !factors.length">
          {{ loading ? 'Running...' : 'Run Regression' }}
        </button>
      </div>
      <div v-if="result" class="fm-results">
        <div class="fm-summary">
          <div class="fm-stat"><span class="label">Periods</span><span class="value">{{ result.n_periods }}</span></div>
          <div class="fm-stat"><span class="label">Mean R²</span><span class="value">{{ (result.mean_r_squared * 100).toFixed(2) }}%</span></div>
        </div>

        <table class="fm-table">
          <thead>
            <tr><th>Factor</th><th>β</th><th>t-stat</th><th>p-value</th><th>Significance</th></tr>
          </thead>
          <tbody>
            <tr v-for="f in result.factor_names" :key="f">
              <td class="fm-factor">{{ f }}</td>
              <td>{{ result.mean_coefficients[f]?.toFixed(6) }}</td>
              <td :class="result.t_statistics[f] > 1.96 ? 'sig' : result.t_statistics[f] < -1.96 ? 'sig-neg' : ''">{{ result.t_statistics[f]?.toFixed(3) }}</td>
              <td>{{ result.p_values[f]?.toFixed(4) }}</td>
              <td class="fm-sig">
                <span v-if="result.significant[f]">★★★</span>
                <span v-else-if="result.p_values[f] < 0.10">★</span>
                <span v-else>—</span>
              </td>
            </tr>
          </tbody>
        </table>

        <div class="fm-intercept">
          <span>α (Intercept): {{ result.mean_intercept?.toFixed(6) }}</span>
          <span>t: {{ result.t_stat_intercept?.toFixed(3) }}</span>
          <span>p: {{ result.p_value_intercept?.toFixed(4) }}</span>
          <span v-if="result.significant_intercept" class="sig">Significant</span>
        </div>

        <div id="fm-r2-chart" style="height: 180px; margin-top: 12px;"></div>
      </div>
      <div v-else-if="!loading" class="fm-empty">
        <p>Select at least one factor, then click "Run Regression"</p>
      </div>
    </div>
  `,
  setup(props: any) {
    const loading = ref(false)
    const result = ref<any>(null)
    let chart: echarts.ECharts | null = null

    async function runRegression() {
      if (!props.factors.length) return
      loading.value = true
      try {
        const resp = await advancedAnalysisApi.famaMacbeth({
          factors: props.factors,
          stock_pool: props.stockPool,
          winsorize_pct: 1.0,
        }) as any
        result.value = resp
        await nextTick()
        renderR2Chart()
      } catch (e: any) {
        alert(e?.response?.data?.detail || 'Regression failed')
      } finally {
        loading.value = false
      }
    }

    function renderR2Chart() {
      const el = document.getElementById('fm-r2-chart')
      if (!el || !result.value?.r_squared_series?.length) return
      chart?.dispose()
      chart = echarts.init(el)
      const data = result.value.r_squared_series
      chart.setOption({
        title: { text: 'R² Time Series', textStyle: { fontSize: 12 } },
        grid: { top: 24, right: 16, bottom: 24, left: 40 },
        xAxis: { type: 'category', data: data.map((d: any) => d.date?.slice(5, 10) || ''), axisLabel: { fontSize: 9, rotate: 45 } },
        yAxis: { type: 'value', axisLabel: { formatter: (v: number) => (v * 100).toFixed(1) + '%' } },
        series: [{ type: 'line', data: data.map((d: any) => +(d.r_squared * 100).toFixed(2)), smooth: true, areaStyle: { opacity: 0.2 }, itemStyle: { color: '#3b82f6' } }],
      })
    }

    function handleResize() { chart?.resize() }
    onMounted(() => window.addEventListener('resize', handleResize))
    onUnmounted(() => { chart?.dispose(); window.removeEventListener('resize', handleResize) })

    return { loading, result, runRegression }
  }
}

// ── Attribution Tab ────────────────────────────────────────────────────

export const AttributionTab = {
  props: { factors: { type: Array as () => string[], default: () => [] }, stockPool: { type: String, default: '' } },
  template: `
    <div class="attr-tab">
      <div class="attr-header">
        <h3>Factor Attribution</h3>
        <p class="attr-desc">Decompose portfolio returns into factor contributions</p>
        <button class="attr-run-btn" @click="runAttribution" :disabled="loading || !factors.length">
          {{ loading ? 'Analyzing...' : 'Run Attribution' }}
        </button>
      </div>
      <div v-if="result" class="attr-results">
        <div class="attr-summary">
          <span>Total Return: {{ (result.total_return * 100).toFixed(2) }}%</span>
          <span>Alpha: {{ (result.alpha * 100).toFixed(2) }}%</span>
          <span>R²: {{ (result.r_squared * 100).toFixed(1) }}%</span>
          <span>Residual: {{ result.residual_pct }}%</span>
        </div>
        <div class="attr-contributions">
          <div v-for="c in result.contributions" :key="c.factor" class="attr-item" :style="{ width: Math.min(Math.abs(c.pct_of_total) * 3, 200) + 'px' }">
            <span class="attr-name">{{ c.factor }}</span>
            <span class="attr-val">{{ (c.contribution * 100).toFixed(2) }}% ({{ c.pct_of_total }}%)</span>
          </div>
        </div>
      </div>
      <div v-else-if="!loading" class="attr-empty">
        <p>Select at least one factor, then click "Run Attribution"</p>
      </div>
    </div>
  `,
  setup(props: any) {
    const loading = ref(false)
    const result = ref<any>(null)

    async function runAttribution() {
      if (!props.factors.length) return
      loading.value = true
      try {
        const resp = await advancedAnalysisApi.attribution({
          factors: props.factors,
          stock_pool: props.stockPool,
        }) as any
        result.value = resp
      } catch (e: any) {
        alert(e?.response?.data?.detail || 'Attribution failed')
      } finally {
        loading.value = false
      }
    }

    return { loading, result, runAttribution }
  }
}

// ── Rolling IC Tab ────────────────────────────────────────────────────

export const RollingICTab = {
  props: { factorName: { type: String, default: '' }, stockPool: { type: String, default: '' } },
  template: `
    <div class="rolling-tab">
      <div class="rolling-header">
        <h3>Rolling Window IC</h3>
        <p class="rolling-desc">Track factor IC performance over time</p>
        <button class="rolling-run-btn" @click="loadRollingIC" :disabled="loading || !factorName">
          {{ loading ? 'Loading...' : 'Load' }}
        </button>
      </div>
      <div v-if="result" class="rolling-results">
        <div class="rolling-trend" :class="'trend-' + result.trend">
          <span>Trend: {{ result.trend === 'improving' ? '📈 Improving' : result.trend === 'declining' ? '📉 Declining' : '➡️ Stable' }}</span>
        </div>
        <div id="rolling-ic-chart" style="height: 250px; margin-top: 8px;"></div>
      </div>
      <div v-else-if="!loading" class="rolling-empty">
        <p>Select a factor and click "Load"</p>
      </div>
    </div>
  `,
  setup(props: any) {
    const loading = ref(false)
    const result = ref<any>(null)
    let chart: echarts.ECharts | null = null

    async function loadRollingIC() {
      if (!props.factorName) return
      loading.value = true
      try {
        const resp = await advancedAnalysisApi.rollingIC(props.factorName, {
          stock_pool: props.stockPool,
          window: 60,
          step: 20,
        }) as any
        result.value = resp
        await nextTick()
        renderChart()
      } catch (e: any) {
        alert(e?.response?.data?.detail || 'Failed to load')
      } finally {
        loading.value = false
      }
    }

    function renderChart() {
      const el = document.getElementById('rolling-ic-chart')
      if (!el || !result.value?.windows?.length) return
      chart?.dispose()
      chart = echarts.init(el)
      const windows = result.value.windows
      chart.setOption({
        title: { text: 'Rolling IC (60-day window)', textStyle: { fontSize: 12 } },
        tooltip: { trigger: 'axis' },
        grid: { top: 24, right: 16, bottom: 24, left: 40 },
        xAxis: { type: 'category', data: windows.map((w: any) => w.end_date?.slice(5, 10) || ''), axisLabel: { fontSize: 9, rotate: 45 } },
        yAxis: { type: 'value', axisLabel: { formatter: (v: number) => v.toFixed(3) } },
        visualMap: { show: false, pieces: [{ gt: 0, color: '#059669' }, { lt: 0, color: '#dc2626' }] },
        series: [
          { type: 'bar', data: windows.map((w: any) => +w.ic_mean.toFixed(4)), barMaxWidth: 12 },
          { type: 'line', data: windows.map((w: any) => +w.ic_ir.toFixed(3)), smooth: true, yAxisIndex: 0, itemStyle: { color: '#f59e0b' }, lineStyle: { width: 2 } },
        ],
      })
    }

    function handleResize() { chart?.resize() }
    onMounted(() => window.addEventListener('resize', handleResize))
    onUnmounted(() => { chart?.dispose(); window.removeEventListener('resize', handleResize) })

    return { loading, result, loadRollingIC }
  }
}

// ── Regime Analysis Tab ───────────────────────────────────────────────

export const RegimeAnalysisTab = {
  props: { factorName: { type: String, default: '' }, stockPool: { type: String, default: '' } },
  template: `
    <div class="regime-tab">
      <div class="regime-header">
        <h3>Market Regime Analysis</h3>
        <button class="regime-btn" @click="loadRegime" :disabled="loading || !factorName">
          {{ loading ? 'Loading...' : 'Load' }}
        </button>
      </div>
      <div v-if="result" class="regime-results">
        <div class="regime-grid">
          <div v-for="regime in ['bull', 'bear', 'neutral']" :key="regime" class="regime-card" :class="'regime-' + regime">
            <h4>{{ regime === 'bull' ? '📈 Bull' : regime === 'bear' ? '📉 Bear' : '➡️ Neutral' }}</h4>
            <div class="regime-stats">
              <spanDays: {{ result[regime]?.n_days || 0 }}</span>
              <span>IC: {{ result[regime]?.ic_mean?.toFixed(4) || '—' }}</span>
              <span>IR: {{ result[regime]?.ic_ir?.toFixed(2) || '—' }}</span>
              <span>IC+%: {{ result[regime]?.ic_positive_ratio != null ? (result[regime].ic_positive_ratio * 100).toFixed(1) + '%' : '—' }}</span>
            </div>
          </div>
        </div>
      </div>
      <div v-else-if="!loading" class="regime-empty">
        <p>Select a factor and click "Load"</p>
      </div>
    </div>
  `,
  setup(props: any) {
    const loading = ref(false)
    const result = ref<any>(null)

    async function loadRegime() {
      if (!props.factorName) return
      loading.value = true
      try {
        const resp = await advancedAnalysisApi.regimeAnalysis(props.factorName, { stock_pool: props.stockPool }) as any
        result.value = resp
      } catch (e: any) {
        alert(e?.response?.data?.detail || 'Failed to load')
      } finally {
        loading.value = false
      }
    }

    return { loading, result, loadRegime }
  }
}

// ── Stress Test Tab ───────────────────────────────────────────────────

export const StressTestTab = {
  props: { factorName: { type: String, default: '' }, stockPool: { type: String, default: '' } },
  template: `
    <div class="stress-tab">
      <div class="stress-header">
        <h3>Stress Test</h3>
        <button class="stress-btn" @click="runStressTest" :disabled="loading || !factorName">
          {{ loading ? 'Running...' : 'Run Stress Test' }}
        </button>
      </div>
      <div v-if="result" class="stress-results">
        <table class="stress-table">
          <thead><tr><th>Scenario</th><th>Description</th><th>Days</th><th>IC</th><th>IR</th><th>IC+%</th></tr></thead>
          <tbody>
            <tr v-for="(s, name) in result.scenarios" :key="name">
              <td>{{ name }}</td>
              <td>{{ s.description }}</td>
              <td>{{ s.n_dates }}</td>
              <td :class="s.ic_mean > 0 ? 'pos' : s.ic_mean < 0 ? 'neg' : ''">{{ s.ic_mean?.toFixed(4) ?? '—' }}</td>
              <td>{{ s.ic_ir?.toFixed(2) ?? '—' }}</td>
              <td>{{ s.ic_positive_ratio != null ? (s.ic_positive_ratio * 100).toFixed(1) + '%' : '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else-if="!loading" class="stress-empty">
        <p>Select a factor and click "Run Stress Test"</p>
      </div>
    </div>
  `,
  setup(props: any) {
    const loading = ref(false)
    const result = ref<any>(null)

    async function runStressTest() {
      if (!props.factorName) return
      loading.value = true
      try {
        const resp = await advancedAnalysisApi.stressTest({ factor_name: props.factorName, stock_pool: props.stockPool }) as any
        result.value = resp
      } catch (e: any) {
        alert(e?.response?.data?.detail || 'Stress Test failed')
      } finally {
        loading.value = false
      }
    }

    return { loading, result, runStressTest }
  }
}

// ── Monitoring Tab ────────────────────────────────────────────────────

export const MonitoringTab = {
  props: { stockPool: { type: String, default: '' } },
  template: `
    <div class="monitor-tab">
      <div class="monitor-header">
        <h3>Factor Monitoring Panel</h3>
        <button class="monitor-btn" @click="loadMonitoring" :disabled="loading">
          {{ loading ? 'Loading...' : 'Refresh' }}
        </button>
      </div>
      <div v-if="factors.length" class="monitor-results">
        <div v-for="f in factors" :key="f.factor_name" class="monitor-item" :class="'status-' + f.status">
          <span class="monitor-name">{{ f.factor_name }}</span>
          <span class="monitor-status" :class="'status-' + f.status">
            {{ f.status === 'healthy' ? '✅' : f.status === 'warning' ? '⚠️' : f.status === 'critical' ? '🚨' : f.status === 'not_checked' ? '⬜' : '❌' }}
            {{ f.status }}
          </span>
          <span v-if="f.recent_ic_mean != null" class="monitor-ic">{{ f.recent_ic_mean?.toFixed(4) }}</span>
          <span v-if="f.ic_drift != null" class="monitor-drift" :class="{ drift: Math.abs(f.ic_drift) > 0.01 }">{{ f.ic_drift?.toFixed(4) }}</span>
        </div>
      </div>
      <div v-else-if="!loading" class="monitor-empty">
        <p>Click "Refresh" to load factor health status</p>
      </div>
    </div>
  `,
  setup(props: any) {
    const loading = ref(false)
    const factors = ref<any[]>([])

    async function loadMonitoring() {
      loading.value = true
      try {
        const resp = await advancedAnalysisApi.listMonitoring(props.stockPool) as any
        factors.value = resp.factors || []
      } catch (e: any) {
        alert(e?.response?.data?.detail || 'Failed to load')
      } finally {
        loading.value = false
      }
    }

    return { loading, factors, loadMonitoring }
  }
}
