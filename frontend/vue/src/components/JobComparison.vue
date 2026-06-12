<script setup lang="ts">
/**
 * JobComparison — side-by-side comparison of multiple analysis job results.
 * Shows key metrics from each job in a comparison table.
 */
import { ref } from 'vue'
import { analysisJobsApi } from '@/services/factors'

const props = defineProps<{
  type: string
}>()

const showComparison = ref(false)
const selectedJobs = ref<string[]>([])
const comparisonResults = ref<any[]>([])
const comparisonLoading = ref(false)
const availableJobs = ref<any[]>([])

async function loadJobs() {
  try {
    const resp = await analysisJobsApi.list(props.type, 'completed') as any
    availableJobs.value = (resp.jobs || []).slice(0, 20)
  } catch(_e) { availableJobs.value = [] }
}

function openComparison() {
  showComparison.value = true
  selectedJobs.value = []
  comparisonResults.value = []
  loadJobs()
}

function toggleJob(id: string) {
  const idx = selectedJobs.value.indexOf(id)
  if (idx >= 0) selectedJobs.value.splice(idx, 1)
  else if (selectedJobs.value.length < 5) selectedJobs.value.push(id)
}

async function runComparison() {
  if (selectedJobs.value.length < 2) return
  comparisonLoading.value = true
  try {
    const resp = await analysisJobsApi.compare(selectedJobs.value) as any
    comparisonResults.value = resp.jobs || []
  } catch(_e) { /* ignored */ }
  finally { comparisonLoading.value = false }
}

const metricKeys = [
  { key: 'ic_mean', label: 'IC Mean', fmt: (v: number | null) => v != null ? (v * 100).toFixed(2) + '%' : '—', cls: (v: number | null) => v != null && v > 0.03 ? 'positive' : v != null && v < -0.03 ? 'negative' : '' },
  { key: 'ic_ir', label: 'IC IR', fmt: (v: number | null) => v != null ? v.toFixed(2) : '—' },
  { key: 'hit_rate', label: 'Hit Rate', fmt: (v: number | null) => v != null ? (v * 100).toFixed(0) + '%' : '—' },
  { key: 'ls_sharpe', label: 'LS Sharpe', fmt: (v: number | null) => v != null ? v.toFixed(2) : '—' },
  { key: 'ls_annualized', label: 'LS Annual', fmt: (v: number | null) => v != null ? (v * 100).toFixed(2) + '%' : '—' },
  { key: 'max_drawdown', label: 'Max DD', fmt: (v: number | null) => v != null ? (v * 100).toFixed(2) + '%' : '—', cls: () => 'negative' },
  { key: 'n_periods', label: 'Periods', fmt: (v: number | null) => v != null ? String(v) : '—' },
  { key: 'quality_score', label: 'Score', fmt: (v: number | null) => v != null ? v.toFixed(1) : '—' },
]

function metricClass(job: any, key: string) {
  const m = metricKeys.find(m => m.key === key)
  if (!m || !job.metrics) return ''
  return m.cls ? m.cls(job.metrics[key]) : ''
}
</script>

<template>
  <div>
    <button class="compare-btn" @click="openComparison">⚖️ Compare</button>

    <div v-if="showComparison" class="comparison-modal" @click.self="showComparison = false">
      <div class="comparison-dialog">
        <div class="dialog-header">
          <h3>⚖️ Compare Analysis Results</h3>
          <button class="close-btn" @click="showComparison = false">✕</button>
        </div>

        <!-- Job Selection -->
        <template v-if="comparisonResults.length === 0">
          <p class="compare-desc">Select 2-5 completed jobs to compare side by side:</p>
          <div class="job-list">
            <div v-for="j in availableJobs" :key="j.id"
                 class="job-item" :class="{ selected: selectedJobs.includes(j.id) }"
                 @click="toggleJob(j.id)">
              <input type="checkbox" :checked="selectedJobs.includes(j.id)" />
              <span class="job-name">{{ j.name }}</span>
              <span class="job-id">{{ j.id.slice(-8) }}</span>
              <span class="job-date">{{ j.created_at?.slice(5, 16) }}</span>
            </div>
          </div>
          <div class="compare-actions">
            <span class="selected-count">{{ selectedJobs.length }}/5 selected</span>
            <button class="btn btn-sm btn-primary" :disabled="selectedJobs.length < 2 || comparisonLoading" @click="runComparison">
              {{ comparisonLoading ? 'Loading...' : 'Compare' }}
            </button>
          </div>
        </template>

        <!-- Comparison Results -->
        <template v-else>
          <table class="af comparison-table">
            <thead>
              <tr>
                <th>Metric</th>
                <th v-for="j in comparisonResults" :key="j.id" class="job-header">
                  <div class="job-header-name">{{ j.name || j.id.slice(-8) }}</div>
                  <div class="job-header-date">{{ j.created_at?.slice(5, 16) }}</div>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="m in metricKeys" :key="m.key">
                <td class="metric-label">{{ m.label }}</td>
                <td v-for="j in comparisonResults" :key="j.id" class="mono" :class="metricClass(j, m.key)">
                  {{ j.metrics ? m.fmt(j.metrics[m.key]) : '—' }}
                </td>
              </tr>
            </tbody>
          </table>
          <div class="compare-actions" style="margin-top: 12px;">
            <button class="btn btn-sm" @click="comparisonResults = []; selectedJobs = []; loadJobs()">Compare Others</button>
            <button class="btn btn-sm" @click="showComparison = false">Close</button>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped>
.compare-btn {
  padding: 2px 8px; border: 1px solid var(--border); border-radius: 4px;
  background: var(--bg); color: var(--text2); font-size: 10px; cursor: pointer;
}
.compare-btn:hover { border-color: var(--primary); color: var(--primary); }

.comparison-modal {
  position: fixed; inset: 0; background: rgba(0,0,0,0.6);
  display: flex; align-items: center; justify-content: center; z-index: 300;
}
.comparison-dialog {
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 20px; width: 640px; max-width: 95vw; max-height: 80vh; overflow-y: auto;
  box-shadow: 0 8px 32px rgba(0,0,0,0.5);
}
.dialog-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
.dialog-header h3 { margin: 0; font-size: 14px; }
.close-btn { background: none; border: none; color: var(--text2); font-size: 16px; cursor: pointer; }
.compare-desc { font-size: 12px; color: var(--text2); margin: 0 0 8px; }

.job-list { max-height: 200px; overflow-y: auto; margin: 8px 0; }
.job-item {
  display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 4px;
  cursor: pointer; font-size: 12px; border: 1px solid transparent;
}
.job-item:hover { background: var(--hover); }
.job-item.selected { background: var(--selected-bg); border-color: var(--primary); }
.job-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.job-id { font-family: var(--mono); font-size: 10px; color: var(--text2); }
.job-date { font-size: 10px; color: var(--text2); }

.compare-actions { display: flex; align-items: center; justify-content: space-between; margin-top: 8px; }
.selected-count { font-size: 11px; color: var(--text2); }

.comparison-table { font-size: 11px; width: 100%; }
.comparison-table th { text-align: left; padding: 6px 8px; color: var(--text2); font-size: 10px; border-bottom: 1px solid var(--border); }
.comparison-table td { padding: 5px 8px; border-bottom: 1px solid var(--border); text-align: right; }
.comparison-table .metric-label { text-align: left; color: var(--text2); font-size: 11px; }
.job-header { text-align: center !important; }
.job-header-name { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 120px; margin: 0 auto; }
.job-header-date { font-size: 9px; color: var(--text2); }

.positive { color: #059669; }
.negative { color: #dc2626; }
.mono { font-family: var(--mono); }
.af { border-collapse: collapse; }
.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 12px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 11px; }
</style>
