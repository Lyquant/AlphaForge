<script setup lang="ts">
/**
 * Factor Stats — multiple testing correction & factor significance tests.
 * Addresses: P-value significance, Bonferroni/FDR correction.
 */
import { ref, computed, onMounted } from 'vue'
import { riskApi, factorsApi } from '@/services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const currentTab = ref<'significance' | 'multiple'>('significance')

// ── Significance Test (single factor) ──
const sigFactor = ref('')
const sigStockPool = ref('')
const sigAlpha = ref(0.05)
const sigResult = ref<any>(null)
const sigLoading = ref(false)
const sigError = ref('')
const availableFactors = ref<any[]>([])
const factorSearch = ref('')

const filteredFactors = computed(() => {
  if (!factorSearch.value) return availableFactors.value
  const q = factorSearch.value.toLowerCase()
  return availableFactors.value.filter(f => f.factor_name.toLowerCase().includes(q))
})

async function loadFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    availableFactors.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch { availableFactors.value = [] }
}

async function runSignificanceTest() {
  if (!sigFactor.value) { sigError.value = 'Select a factor'; return }
  sigLoading.value = true; sigError.value = ''; sigResult.value = null
  try {
    sigResult.value = await riskApi.significanceTest({
      factor_name: sigFactor.value,
      stock_pool: sigStockPool.value || '',
      alpha: sigAlpha.value,
    }) as any
  } catch (e: any) {
    sigError.value = e?.response?.data?.detail || 'Test failed'
  } finally { sigLoading.value = false }
}

// ── Multiple Testing Correction (batch) ──
const mtFactors = ref<any[]>([])
const mtSelected = ref<string[]>([])
const mtAlpha = ref(0.05)
const mtMethod = ref('bh')
const mtResult = ref<any>(null)
const mtLoading = ref(false)
const mtError = ref('')
const mtSearch = ref('')

const mtFiltered = computed(() => {
  if (!mtSearch.value) return mtFactors.value
  const q = mtSearch.value.toLowerCase()
  return mtFactors.value.filter(f => f.factor_name.toLowerCase().includes(q))
})

function toggleMtFactor(name: string) {
  const idx = mtSelected.value.indexOf(name)
  if (idx >= 0) mtSelected.value.splice(idx, 1)
  else mtSelected.value.push(name)
}

async function loadMtFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    mtFactors.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch { mtFactors.value = [] }
}

async function runMultipleTesting() {
  if (mtSelected.value.length < 2) { mtError.value = 'Select at least 2 factors'; return }
  mtLoading.value = true; mtError.value = ''; mtResult.value = null
  try {
    mtResult.value = await riskApi.multipleTesting({
      factor_names: mtSelected.value,
      alpha: mtAlpha.value,
      method: mtMethod.value,
    }) as any
  } catch (e: any) {
    mtError.value = e?.response?.data?.detail || 'Correction failed'
  } finally { mtLoading.value = false }
}

function fmtPct(v: number | null) { return v != null ? (v * 100).toFixed(2) + '%' : '—' }
function icClass(v: number) { return v > 0.03 ? 'positive' : v < -0.03 ? 'negative' : '' }
function pClass(v: number) { return v < 0.01 ? 'positive' : v < 0.05 ? '' : 'negative' }

onMounted(async () => { await loadFactors(); await loadMtFactors() })
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Statistical Testing</h2>
        <span class="stats">P-value significance & multiple testing correction</span>
      </div>
    </div>

    <!-- Tab Switcher -->
    <div class="tab-bar">
      <button class="tab" :class="{ active: currentTab === 'significance' }" @click="currentTab = 'significance'">
        🔬 Factor Significance
      </button>
      <button class="tab" :class="{ active: currentTab === 'multiple' }" @click="currentTab = 'multiple'">
        📊 Multiple Testing Correction
      </button>
    </div>

    <!-- ═══ Significance Test ═══ -->
    <template v-if="currentTab === 'significance'">
      <div class="layout">
        <div class="left-panel">
          <div class="card">
            <div class="card-header"><span class="card-title">Select Factor</span></div>
            <input v-model="factorSearch" class="input-full" placeholder="Search..." />
            <div class="factor-list">
              <div v-for="f in filteredFactors" :key="f.factor_name"
                   class="factor-item" :class="{ selected: sigFactor === f.factor_name }"
                   @click="sigFactor = f.factor_name">
                <span class="factor-name">{{ f.factor_name }}</span>
                <span class="factor-ic" :class="icClass(f.ic_mean)">{{ fmtPct(f.ic_mean) }}</span>
              </div>
            </div>
          </div>
          <div class="card">
            <div class="card-header"><span class="card-title">Config</span></div>
            <label class="param-label">Alpha
              <input v-model.number="sigAlpha" type="number" step="0.01" class="input-sm" />
            </label>
          </div>
          <button class="btn btn-primary" :disabled="sigLoading || !sigFactor" @click="runSignificanceTest">
            {{ sigLoading ? 'Testing...' : 'Run Significance Test' }}
          </button>
        </div>

        <div class="right-panel">
          <div v-if="sigError" class="error-banner">{{ sigError }}</div>
          <div v-if="sigLoading" class="loading-state"><div class="spinner"></div><p>Testing...</p></div>

          <template v-if="sigResult && !sigLoading">
            <div class="card result-card">
              <div class="card-header"><span class="card-title">Result: {{ sigResult.factor_name }}</span></div>
              <div class="result-summary">
                <div class="metric-box">
                  <span class="metric-label">IC Mean</span>
                  <span class="metric-value mono" :class="icClass(sigResult.ic_mean || 0)">{{ fmtPct(sigResult.ic_mean) }}</span>
                </div>
                <div class="metric-box">
                  <span class="metric-label">N Dates</span>
                  <span class="metric-value mono">{{ sigResult.n_dates || '—' }}</span>
                </div>
                <div class="metric-box">
                  <span class="metric-label">Raw p-value</span>
                  <span class="metric-value mono" :class="pClass(sigResult.raw_p_value || 1)">{{ sigResult.raw_p_value?.toFixed(6) ?? '—' }}</span>
                </div>
                <div class="metric-box">
                  <span class="metric-label">Factors Tested</span>
                  <span class="metric-value mono">{{ sigResult.n_factors_tested || '—' }}</span>
                </div>
              </div>

              <div v-if="sigResult.bonferroni" class="correction-section">
                <h4>Bonferroni Correction</h4>
                <table class="af">
                  <thead><tr><th>Adjusted p</th><th>Significant</th><th>Total Significant</th></tr></thead>
                  <tbody>
                    <tr>
                      <td class="mono" :class="pClass(sigResult.bonferroni.adjusted_p || 1)">{{ sigResult.bonferroni.adjusted_p?.toFixed(6) ?? '—' }}</td>
                      <td>{{ sigResult.bonferroni.significant ? '✅ Yes' : '❌ No' }}</td>
                      <td class="mono">{{ sigResult.bonferroni.n_significant }}/{{ sigResult.n_factors_tested }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <div v-if="sigResult.fdr_bh" class="correction-section">
                <h4>FDR (Benjamini-Hochberg) Correction</h4>
                <table class="af">
                  <thead><tr><th>q-value</th><th>Significant</th><th>Total Significant</th></tr></thead>
                  <tbody>
                    <tr>
                      <td class="mono" :class="pClass(sigResult.fdr_bh.q_value || 1)">{{ sigResult.fdr_bh.q_value?.toFixed(6) ?? '—' }}</td>
                      <td>{{ sigResult.fdr_bh.significant ? '✅ Yes' : '❌ No' }}</td>
                      <td class="mono">{{ sigResult.fdr_bh.n_significant }}/{{ sigResult.n_factors_tested }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <div v-if="sigResult.all_factor_p_values" class="correction-section">
                <h4>All Factors p-values (top significant first)</h4>
                <table class="af">
                  <thead><tr><th>Factor</th><th>p-value</th><th>Significant (α={{ sigAlpha }})</th></tr></thead>
                  <tbody>
                    <tr v-for="[name, pval] in Object.entries(sigResult.all_factor_p_values).sort((a: any, b: any) => a[1] - b[1]).slice(0, 30)" :key="name">
                      <td class="mono">{{ name }}</td>
                      <td class="mono" :class="pClass(pval as number)">{{ (pval as number).toFixed(6) }}</td>
                      <td>{{ (pval as number) < sigAlpha ? '✅' : '❌' }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          </template>

          <template v-if="!sigLoading && !sigResult">
            <div class="placeholder">
              <p>Select a factor to test its statistical significance.</p>
              <p style="margin-top:8px">Raw p-value is computed from the factor's IC time series using a t-test against zero. Bonferroni and FDR corrections account for the total number of factors tested.</p>
            </div>
          </template>
        </div>
      </div>
    </template>

    <!-- ═══ Multiple Testing Correction ═══ -->
    <template v-if="currentTab === 'multiple'">
      <div class="layout">
        <div class="left-panel">
          <div class="card">
            <div class="card-header"><span class="card-title">Select Factors ({{ mtSelected.length }})</span></div>
            <input v-model="mtSearch" class="input-full" placeholder="Search..." />
            <div class="factor-list">
              <div v-for="f in mtFiltered" :key="f.factor_name"
                   class="factor-item" :class="{ selected: mtSelected.includes(f.factor_name) }"
                   @click="toggleMtFactor(f.factor_name)">
                <span class="factor-name">{{ f.factor_name }}</span>
                <span class="factor-ic" :class="icClass(f.ic_mean)">{{ fmtPct(f.ic_mean) }}</span>
              </div>
            </div>
          </div>
          <div class="card">
            <div class="card-header"><span class="card-title">Config</span></div>
            <label class="param-label">Alpha
              <input v-model.number="mtAlpha" type="number" step="0.01" class="input-sm" />
            </label>
          </div>
          <button class="btn btn-primary" :disabled="mtLoading || mtSelected.length < 2" @click="runMultipleTesting">
            {{ mtLoading ? 'Computing...' : 'Run Correction' }}
          </button>
        </div>

        <div class="right-panel">
          <div v-if="mtError" class="error-banner">{{ mtError }}</div>
          <div v-if="mtLoading" class="loading-state"><div class="spinner"></div><p>Computing corrections...</p></div>

          <template v-if="mtResult && !mtLoading">
            <div class="card result-card">
              <div class="card-header"><span class="card-title">Multiple Testing Results — {{ mtResult.n_tests }} Tests, α={{ mtResult.alpha }}</span></div>

              <div v-if="mtResult.factors" class="factors-table">
                <table class="af">
                  <thead><tr><th>Factor</th><th>IC Mean</th><th>IC Std</th><th>N</th><th>Raw p-value</th><th>Significant</th></tr></thead>
                  <tbody>
                    <tr v-for="f in mtResult.factors" :key="f.factor">
                      <td class="mono">{{ f.factor }}</td>
                      <td class="mono" :class="icClass(f.ic_mean || 0)">{{ fmtPct(f.ic_mean) }}</td>
                      <td class="mono">{{ f.ic_std?.toFixed(4) ?? '—' }}</td>
                      <td class="mono">{{ f.n_dates }}</td>
                      <td class="mono" :class="pClass(f.raw_p_value || 1)">{{ f.raw_p_value?.toFixed(6) ?? '—' }}</td>
                      <td>{{ f.raw_p_value < mtResult.alpha ? '✅' : '❌' }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <div class="corrections-grid">
                <div v-if="mtResult.bonferroni" class="correction-box">
                  <h4>Bonferroni</h4>
                  <p>Significant: <strong>{{ mtResult.bonferroni.n_significant }}</strong> / {{ mtResult.n_tests }}</p>
                  <p>Threshold: <code class="mono">{{ (mtResult.alpha / mtResult.n_tests).toFixed(6) }}</code></p>
                </div>
                <div v-if="mtResult.fdr_bh" class="correction-box">
                  <h4>FDR (BH)</h4>
                  <p>Significant: <strong>{{ mtResult.fdr_bh.n_significant }}</strong> / {{ mtResult.n_tests }}</p>
                </div>
                <div v-if="mtResult.fdr_by" class="correction-box">
                  <h4>FDR (BY)</h4>
                  <p>Significant: <strong>{{ mtResult.fdr_by.n_significant }}</strong> / {{ mtResult.n_tests }}</p>
                </div>
              </div>
            </div>
          </template>

          <template v-if="!mtLoading && !mtResult">
            <div class="placeholder">
              <p>Select 2+ factors to apply multiple testing corrections.</p>
              <p style="margin-top:8px">Methods: <strong>Bonferroni</strong> (conservative), <strong>FDR-BH</strong> (independent), <strong>FDR-BY</strong> (arbitrary dependence)</p>
            </div>
          </template>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }

.tab-bar { display: flex; gap: 4px; margin-bottom: 16px; }
.tab { padding: 6px 14px; border: 1px solid var(--border); border-radius: 6px 6px 0 0; background: var(--card); color: var(--text2); cursor: pointer; font-size: 12px; }
.tab.active { background: var(--primary); color: white; border-color: var(--primary); }

.layout { display: grid; grid-template-columns: 300px 1fr; gap: 16px; align-items: start; }
.left-panel { display: flex; flex-direction: column; gap: 12px; position: sticky; top: 16px; }
.right-panel { display: flex; flex-direction: column; gap: 12px; min-width: 0; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-title { font-size: 13px; font-weight: 600; }

.input-full { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.input-sm { width: 80px; padding: 4px 6px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 11px; }
.param-label { display: flex; justify-content: space-between; align-items: center; font-size: 11px; color: var(--text2); margin-bottom: 6px; }

.factor-list { max-height: 300px; overflow-y: auto; }
.factor-item { display: flex; justify-content: space-between; padding: 5px 10px; font-size: 12px; border-radius: 4px; cursor: pointer; }
.factor-item:hover { background: var(--hover); }
.factor-item.selected { background: var(--selected-bg); border-left: 3px solid var(--primary); }
.factor-name { font-weight: 500; }
.factor-ic { font-size: 11px; color: var(--text2); }

.result-card { padding: 18px; }
.result-summary { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 16px; }
.metric-box { background: var(--bg); padding: 10px; border-radius: 6px; text-align: center; }
.metric-label { font-size: 10px; color: var(--text2); text-transform: uppercase; }
.metric-value { font-size: 18px; font-weight: 700; display: block; margin-top: 4px; }

.correction-section { margin-top: 16px; }
.correction-section h4 { font-size: 13px; margin: 0 0 8px; color: var(--primary); }

.corrections-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 16px; }
.correction-box { background: var(--bg); padding: 14px; border-radius: 6px; text-align: center; }
.correction-box h4 { margin: 0 0 6px; color: var(--primary); font-size: 13px; }
.correction-box p { font-size: 12px; margin: 4px 0; }
.correction-box code { font-size: 14px; color: var(--primary); }

.af { width: 100%; border-collapse: collapse; font-size: 11px; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.af td { padding: 5px 8px; border-bottom: 1px solid var(--border); }
.mono { font-family: var(--mono); }

.positive { color: #059669; }
.negative { color: #dc2626; }

.error-banner { background: #fef2f2; color: #dc2626; border: 1px solid #fecaca; border-radius: 6px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; }
.placeholder { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); }
.loading-state { text-align: center; padding: 60px; color: var(--text2); }
.spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border); border-top-color: var(--primary); border-radius: 50%; animation: spin 0.6s linear infinite; margin-bottom: 8px; }
@keyframes spin { to { transform: rotate(360deg); } }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
</style>
