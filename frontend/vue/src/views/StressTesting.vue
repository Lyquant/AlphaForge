<script setup lang="ts">
/**
 * Stress Testing — factor performance under market stress scenarios.
 * Mode: instant computation (no history list)
 */
import { ref, computed, onMounted } from 'vue'
import { advancedAnalysisApi, factorsApi } from '@/services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const availableFactors = ref<any[]>([])
const selectedFactor = ref('')
const factorSearch = ref('')
const stockPool = ref('')
const startDate = ref('')
const endDate = ref('')
const loading = ref(false)
const error = ref('')
const result = ref<any>(null)
const pools = ref<any[]>([])

const filteredFactors = computed(() => {
  if (!factorSearch.value) return availableFactors.value
  const q = factorSearch.value.toLowerCase()
  return availableFactors.value.filter(f => f.factor_name.toLowerCase().includes(q))
})

async function loadFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    availableFactors.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch(_e) { availableFactors.value = [] }
}

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch(_e) { /* */ }
}

async function runStressTest() {
  if (!selectedFactor.value) { error.value = 'Select a factor'; return }
  loading.value = true; error.value = ''; result.value = null

  try {
    const resp = await advancedAnalysisApi.stressTest({
      factor_name: selectedFactor.value,
      stock_pool: stockPool.value || undefined,
      start_date: startDate.value || undefined,
      end_date: endDate.value || undefined,
    }) as any
    result.value = resp
  } catch (e: any) {
    error.value = e?.response?.data?.detail || 'Stress test failed'
  } finally { loading.value = false }
}

function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function icClass(v: number | null) { if (v == null) return ''; return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : '' }

const scenarioIcons: Record<string, string> = {
  market_crash: '📉', extreme_rally: '📈', high_volatility: '⚡', low_liquidity: '💧'
}

onMounted(async () => { await loadFactors(); await loadPools() })
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Stress Testing</h2>
        <span class="stats">Evaluate factor performance under market stress scenarios</span>
      </div>
    </div>

    <div class="layout">
      <div class="left-panel">
        <div class="card">
          <div class="card-header"><span class="card-title">Stock Pool</span></div>
          <select v-model="stockPool" class="input-full">
            <option value="">All Stocks</option>
            <option v-for="p in pools" :key="p.name" :value="p.name">{{ p.name }}</option>
          </select>
        </div>
        <div class="card">
          <div class="card-header"><span class="card-title">Date Range (optional)</span></div>
          <label class="param-label">Start <input v-model="startDate" type="date" class="input-full" /></label>
          <label class="param-label" style="margin-top:6px">End <input v-model="endDate" type="date" class="input-full" /></label>
        </div>
        <div class="card">
          <div class="card-header"><span class="card-title">Select Factor</span></div>
          <input v-model="factorSearch" class="input-full" placeholder="Search..." />
          <div class="factor-list">
            <div v-for="f in filteredFactors" :key="f.factor_name"
                 class="factor-item" :class="{ selected: selectedFactor === f.factor_name }"
                 @click="selectedFactor = f.factor_name">
              <span class="factor-name">{{ f.factor_name }}</span>
              <span class="factor-ic">{{ f.ic_mean != null ? (f.ic_mean * 100).toFixed(2) + '%' : '—' }}</span>
            </div>
          </div>
        </div>
        <button class="btn btn-primary" :disabled="loading || !selectedFactor" @click="runStressTest">
          {{ loading ? 'Testing...' : 'Run Stress Test' }}
        </button>
      </div>

      <div class="right-panel">
        <div v-if="error" class="error-banner">{{ error }}</div>
        <div v-if="loading" class="loading-state"><div class="spinner"></div><p>Running stress test...</p></div>

        <template v-if="result && !loading">
          <div class="scenarios-grid">
            <div v-for="(sc, key) in result.scenarios" :key="key" class="scenario-card">
              <div class="scenario-header">
                <span class="scenario-icon">{{ scenarioIcons[key] || '📊' }}</span>
                <div>
                  <div class="scenario-name">{{ key.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase()) }}</div>
                  <div class="scenario-desc">{{ sc.description }}</div>
                </div>
              </div>
              <div v-if="sc.n_dates === 0" class="scenario-empty">
                <p>No stress dates found for this scenario</p>
              </div>
              <template v-else>
                <div class="scenario-metrics">
                  <div class="metric">
                    <span class="metric-label">Stress Dates</span>
                    <span class="metric-value">{{ sc.n_dates }}</span>
                  </div>
                  <div class="metric">
                    <span class="metric-label">IC Mean</span>
                    <span class="metric-value mono" :class="icClass(sc.ic_mean)">{{ fmtPct(sc.ic_mean) }}</span>
                  </div>
                  <div class="metric">
                    <span class="metric-label">IC IR</span>
                    <span class="metric-value mono">{{ sc.ic_ir?.toFixed(3) ?? '—' }}</span>
                  </div>
                  <div class="metric">
                    <span class="metric-label">IC Positive</span>
                    <span class="metric-value mono">{{ sc.ic_positive_ratio != null ? (sc.ic_positive_ratio * 100).toFixed(1) + '%' : '—' }}</span>
                  </div>
                </div>
              </template>
            </div>
          </div>
        </template>

        <template v-if="!loading && !result">
          <div class="placeholder">
            <p>Select a factor and click <strong>Run Stress Test</strong> to evaluate performance under 4 stress scenarios:</p>
            <ul>
              <li><strong>Market Crash</strong> — Market drops > 3%</li>
              <li><strong>Extreme Rally</strong> — Market surges > 3%</li>
              <li><strong>High Volatility</strong> — Market vol > 2.5%</li>
              <li><strong>Low Liquidity</strong> — Bottom 10% volume days</li>
            </ul>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }

.layout { display: grid; grid-template-columns: 300px 1fr; gap: 16px; align-items: start; }
.left-panel { display: flex; flex-direction: column; gap: 12px; position: sticky; top: 16px; }
.right-panel { display: flex; flex-direction: column; gap: 12px; min-width: 0; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-title { font-size: 13px; font-weight: 600; }

.input-full { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.param-label { display: flex; flex-direction: column; font-size: 11px; color: var(--text2); gap: 4px; }

.factor-list { max-height: 350px; overflow-y: auto; }
.factor-item { display: flex; justify-content: space-between; padding: 5px 10px; font-size: 12px; border-radius: 4px; cursor: pointer; }
.factor-item:hover { background: var(--hover); }
.factor-item.selected { background: var(--selected-bg); border-left: 3px solid var(--primary); }
.factor-name { font-weight: 500; }
.factor-ic { font-size: 11px; color: var(--text2); }

.scenarios-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.scenario-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px; }
.scenario-header { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
.scenario-icon { font-size: 24px; }
.scenario-name { font-weight: 600; font-size: 14px; }
.scenario-desc { font-size: 11px; color: var(--text2); }

.scenario-metrics { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.metric { background: var(--bg); padding: 8px; border-radius: 6px; text-align: center; }
.metric-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.metric-value { font-size: 16px; font-weight: 700; display: block; margin-top: 2px; }
.scenario-empty { text-align: center; color: var(--text2); font-size: 12px; padding: 16px; }

.positive { color: #059669; }
.negative { color: #dc2626; }

.error-banner { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; }
.placeholder { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 40px; text-align: center; color: var(--text2); }
.placeholder ul { text-align: left; margin-top: 12px; font-size: 13px; line-height: 2; }
.loading-state { text-align: center; padding: 60px; color: var(--text2); }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
</style>
