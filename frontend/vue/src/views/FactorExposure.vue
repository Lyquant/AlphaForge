<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { factorExposureApi, factorsApi } from '@/services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

const router = useRouter()
const factors = ref<string[]>([])
const stockPool = ref('')
const loading = ref(false)
const result = ref<any>(null)
const factorList = ref<any[]>([])

onMounted(async () => {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    factorList.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch(_e) { /* ignore */ }
})

async function runExposure() {
  if (!factors.value.length) return
  loading.value = true
  result.value = null
  try {
    const resp = await factorExposureApi.compute({
      factors: factors.value,
      stock_pool: stockPool.value || undefined,
    }) as any
    result.value = resp
  } catch (e: any) {
    alert(e.response?.data?.detail || 'Failed to compute exposures')
  } finally {
    loading.value = false
  }
}

function toggleFactor(name: string) {
  const idx = factors.value.indexOf(name)
  if (idx >= 0) factors.value.splice(idx, 1)
  else factors.value.push(name)
}
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <button class="back-btn" @click="router.back()">← Back</button>
      <h1>Factor Exposure Analysis</h1>
      <p>Barra-style style factor exposures — cross-sectional regression of returns against style factors.</p>
    </div>

    <!-- Factor Selection -->
    <div class="card" style="margin-bottom: 12px;">
      <div class="card-header-row">
        <span class="card-title">Select Factors</span>
        <button class="btn btn-primary" :disabled="!factors.length || loading" @click="runExposure()">
          {{ loading ? 'Computing...' : 'Compute Exposures' }}
        </button>
      </div>

      <div style="margin-bottom: 8px;">
        <span class="label-sm">Stock Pool</span>
        <input v-model="stockPool" type="text" placeholder="Optional pool name" class="input-sm" style="margin-left: 8px;" />
      </div>

      <div class="factor-grid">
        <button
          v-for="f in factorList.slice(0, 50)"
          :key="f.factor_name"
          class="factor-chip"
          :class="{ selected: factors.includes(f.factor_name) }"
          @click="toggleFactor(f.factor_name)"
        >
          {{ f.factor_name }}
          <span class="chip-ic">{{ (f.ic_mean * 100).toFixed(2) }}%</span>
        </button>
      </div>

      <div v-if="factors.length" class="selected-factors">
        <span class="label-sm">Selected ({{ factors.length }}):</span>
        <span class="tag" v-for="f in factors" :key="f">{{ f }}</span>
      </div>
    </div>

    <!-- Results -->
    <div v-if="result && result.factors && result.factors.length" class="card">
      <div class="card-header-row">
        <span class="card-title">Factor Exposures ({{ result.n_dates }} dates)</span>
      </div>
      <table class="stat-table">
        <thead>
          <tr>
            <th>Factor</th>
            <th>Mean Exposure</th>
            <th>Std Exposure</th>
            <th>t-Stat</th>
            <th>p-Value</th>
            <th>N Periods</th>
            <th>Significant</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="f in result.factors" :key="f.factor">
            <td class="mono">{{ f.factor }}</td>
            <td :class="f.mean_exposure >= 0 ? 'pos' : 'neg'">{{ f.mean_exposure.toFixed(4) }}</td>
            <td>{{ f.std_exposure.toFixed(4) }}</td>
            <td>{{ f.t_stat.toFixed(2) }}</td>
            <td>{{ f.p_value.toFixed(4) }}</td>
            <td>{{ f.n_periods }}</td>
            <td>
              <span v-if="f.significant" class="badge badge-success">✓ Significant</span>
              <span v-else class="badge badge-muted">Not Significant</span>
            </td>
          </tr>
        </tbody>
      </table>

      <!-- Exposure Series Chart -->
      <div v-if="result.factors[0]?.exposure_series?.length" id="exposure-series-chart" style="height: 300px; margin-top: 16px;"></div>
    </div>

    <div v-if="!result && !loading" class="empty-state">
      Select factors and click "Compute Exposures" to run cross-sectional regression analysis.
    </div>
    <div v-if="loading" class="empty-state">Computing factor exposures...</div>
  </div>
</template>

<style scoped>
.page-header { margin-bottom: 16px; }
.page-header h1 { font-size: 20px; margin: 8px 0 4px; }
.page-header p { font-size: 13px; color: #6b7280; }
.back-btn { background: none; border: 1px solid #e5e7eb; border-radius: 6px; padding: 4px 12px; cursor: pointer; font-size: 13px; }
.back-btn:hover { background: #f9fafb; }
.card { background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 16px; }
.card-header-row { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.card-title { font-weight: 600; font-size: 14px; }
.btn { border: none; border-radius: 6px; padding: 6px 14px; cursor: pointer; font-size: 13px; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: #3b82f6; color: #fff; }
.btn-primary:hover:not(:disabled) { background: #2563eb; }
.factor-grid { display: flex; flex-wrap: wrap; gap: 4px; margin: 8px 0; }
.factor-chip { border: 1px solid #e5e7eb; border-radius: 16px; padding: 3px 10px; cursor: pointer; font-size: 12px; background: #f9fafb; }
.factor-chip.selected { background: #dbeafe; border-color: #3b82f6; }
.chip-ic { margin-left: 4px; color: #6b7280; font-size: 11px; }
.selected-factors { margin-top: 8px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.label-sm { font-size: 12px; color: #6b7280; }
.input-sm { border: 1px solid #e5e7eb; border-radius: 6px; padding: 4px 8px; font-size: 12px; }
.tag { background: #f3f4f6; border-radius: 4px; padding: 2px 6px; font-size: 11px; }
.stat-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.stat-table th { text-align: left; border-bottom: 2px solid #e5e7eb; padding: 6px 8px; font-size: 12px; color: #6b7280; }
.stat-table td { border-bottom: 1px solid #f3f4f6; padding: 6px 8px; }
.stat-table tr:hover { background: #f9fafb; }
.pos { color: #059669; }
.neg { color: #dc2626; }
.mono { font-family: 'SF Mono', 'Fira Code', monospace; font-size: 12px; }
.badge { font-size: 11px; padding: 2px 8px; border-radius: 10px; }
.badge-success { background: #d1fae5; color: #065f46; }
.badge-muted { background: #f3f4f6; color: #6b7280; }
.empty-state { text-align: center; padding: 40px 0; color: #9ca3af; font-size: 14px; }
</style>
