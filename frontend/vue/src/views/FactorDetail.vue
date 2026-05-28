<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { factorsApi } from '../services/factors'

const route = useRoute()
const router = useRouter()

const factorName = route.params.factor as string

interface FactorDetail {
  id: string
  factor: string
  category: string
  description: string
  formula: string
  status: string
  source: string
  created_at: string | null
  computed_at: string | null
}

interface LibraryResult {
  library_id: string
  analysis_id: string
  name: string
  stock_pool: string
  factor_pool: string
  ic_mean: number
  ic_ir: number
  ic_positive_ratio: number
  symbol_count: number
  date_count: number
  computed_at: string | null
}

const detail = ref<FactorDetail | null>(null)
const libraries = ref<LibraryResult[]>([])
const loading = ref(false)

onMounted(async () => {
  loading.value = true
  try {
    const resp = await factorsApi.detail(factorName)
    detail.value = (resp as any).factor
    libraries.value = (resp as any).libraries || []
  } catch (e) {
    console.error('Failed to load factor detail:', e)
  } finally {
    loading.value = false
  }
})

async function toggleStatus() {
  if (!detail.value) return
  const next = detail.value.status === 'active' ? 'inactive' : 'active'
  try {
    await factorsApi.updateStatus(detail.value.factor, next)
    detail.value.status = next
  } catch (e) {
    console.error('toggle status failed:', e)
  }
}

function sourceLabel(s: string) {
  const map: Record<string, string> = { pipeline: 'Pipeline', mining: 'Mining', manual: 'Manual' }
  return map[s] || s || '—'
}

function fmtDate(d: string | null) {
  if (!d) return '—'
  return d.slice(5, 16).replace('T', ' ')
}

function icClass(v: number) {
  if (v > 0.03) return 'positive'
  if (v < -0.03) return 'negative'
  return ''
}
</script>

<template>
  <div v-if="detail">
    <div class="page-header">
      <div>
        <button class="back-btn" @click="router.back()">← Back</button>
        <h2 class="inline">{{ detail.id }}</h2>
        <span class="factor-name-tag">{{ detail.factor }}</span>
      </div>
      <div class="header-actions">
        <span class="status-badge" :class="'status-' + detail.status" @click="toggleStatus" style="cursor:pointer">
          {{ detail.status }}
        </span>
      </div>
    </div>

    <!-- Meta cards -->
    <div class="meta-grid">
      <div class="card">
        <div class="card-title">Info</div>
        <div class="meta-row">
          <span class="meta-label">Category</span>
          <span class="badge" :class="'cat-' + detail.category.toLowerCase().replace(/\s+/g, '-')">{{ detail.category }}</span>
        </div>
        <div class="meta-row">
          <span class="meta-label">Source</span>
          <span class="source-tag" :class="'src-' + (detail.source || 'manual').toLowerCase()">{{ sourceLabel(detail.source) }}</span>
        </div>
        <div class="meta-row">
          <span class="meta-label">Created</span>
          <span>{{ fmtDate(detail.created_at) }}</span>
        </div>
        <div class="meta-row">
          <span class="meta-label">Last Computed</span>
          <span>{{ fmtDate(detail.computed_at) }}</span>
        </div>
        <div class="meta-row">
          <span class="meta-label">Description</span>
          <span class="desc">{{ detail.description || '—' }}</span>
        </div>
      </div>

      <div class="card">
        <div class="card-title">Formula</div>
        <pre class="formula">{{ detail.formula || 'No formula defined' }}</pre>
      </div>
    </div>

    <!-- Library IC results -->
    <div class="section-title">Library Results</div>
    <div v-if="libraries.length" class="card table-card">
      <table class="af lib-ic-table">
        <thead>
          <tr>
            <th>Library ID</th>
            <th>Analysis ID</th>
            <th>Stock Pool</th>
            <th>Factor Pool</th>
            <th>IC Mean</th>
            <th>IC IR</th>
            <th>Hit Rate</th>
            <th>Stocks</th>
            <th>Dates</th>
            <th>Computed</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="lib in libraries" :key="lib.analysis_id" class="clickable-row">
            <td class="id-cell mono">
              <span class="clickable-link" @click="router.push(`/factor-workspaces/${encodeURIComponent(lib.library_id)}`)">{{ lib.library_id }}</span>
            </td>
            <td class="id-cell mono">
              <span class="clickable-link" @click="router.push(`/factor-workspaces/${encodeURIComponent(lib.library_id)}/factor/${encodeURIComponent(detail!.factor)}`)">{{ lib.analysis_id }}</span>
            </td>
            <td>{{ lib.stock_pool || 'All stocks' }}</td>
            <td>{{ lib.factor_pool || 'All factors' }}</td>
            <td :class="icClass(lib.ic_mean)">{{ (lib.ic_mean * 100).toFixed(2) }}%</td>
            <td>{{ lib.ic_ir.toFixed(2) }}</td>
            <td>{{ (lib.ic_positive_ratio * 100).toFixed(1) }}%</td>
            <td>{{ lib.symbol_count }}</td>
            <td>{{ lib.date_count }}</td>
            <td class="date-cell">{{ fmtDate(lib.computed_at) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else class="empty">No library has computed this factor yet.</div>
  </div>

  <div v-else-if="loading" class="loading">Loading...</div>
  <div v-else class="empty">Factor not found.</div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; font-family: var(--mono); }
.factor-name-tag { font-size: 11px; color: var(--text2); font-family: var(--mono); background: var(--hover); padding: 2px 8px; border-radius: 4px; }
.back-btn { background: none; border: none; color: var(--text2); cursor: pointer; font-size: 12px; padding: 0; margin-right: 8px; }
.back-btn:hover { color: var(--text); }

.meta-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 16px; }
.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; }
.card-title { font-size: 10px; text-transform: uppercase; color: var(--text2); font-weight: 600; margin-bottom: 10px; }
.meta-row { display: flex; justify-content: space-between; align-items: center; padding: 4px 0; font-size: 11px; }
.meta-label { color: var(--text2); }
.desc { max-width: 200px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.formula { margin: 0; font-size: 11px; font-family: var(--mono); color: var(--text); white-space: pre-wrap; word-break: break-all; }

.section-title { font-size: 12px; font-weight: 600; color: var(--text2); margin-bottom: 8px; text-transform: uppercase; }
.table-card { overflow-x: auto; }
.lib-ic-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.lib-ic-table th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.lib-ic-table td { padding: 6px 8px; border-bottom: 1px solid var(--border); }

.id-cell { font-family: var(--mono); font-size: 10px; }
.lib-id-cell { min-width: 90px; }
.clickable-link { color: var(--primary); cursor: pointer; text-decoration: none; }
.clickable-link:hover { text-decoration: underline; }

.mono { font-family: var(--mono); }
.date-cell { font-size: 10px; color: var(--text2); }
.positive { color: var(--green); font-weight: 600; }
.negative { color: var(--red); font-weight: 600; }

.status-badge { font-size: 9px; padding: 1px 5px; border-radius: 3px; text-transform: capitalize; }
.status-active { background: #dcfce7; color: #15803d; }
.status-inactive { background: #fee2e2; color: #991b1b; }

.source-tag { font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 500; text-transform: capitalize; }
.src-pipeline { background: #dbeafe; color: #1e40af; }
.src-mining { background: #f3e8ff; color: #7e22ce; }
.src-manual { background: #f3f4f6; color: #4b5563; }

.badge { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: 500; }

.loading { text-align: center; color: var(--text2); padding: 30px; }
.empty { text-align: center; color: var(--text2); padding: 30px; }
</style>
