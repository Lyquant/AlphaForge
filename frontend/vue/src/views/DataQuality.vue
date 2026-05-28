<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { qualityApi } from '@/services/data'

interface QualityIssue {
  id: string
  symbol: string
  field: string
  issue_type: string
  severity: 'high' | 'medium' | 'low'
  count: number
  first_date: string
  last_date: string
  status: 'open' | 'fixed' | 'ignored'
}

interface CheckResult {
  check: string
  status: 'pass' | 'warn' | 'fail'
  details: string
}

const issues = ref<QualityIssue[]>([])
const healthScore = ref(0)
const loading = ref(false)
const selectedSymbol = ref('')
const selectedSeverity = ref('')
const checkResults = ref<CheckResult[]>([])

const CHECKS = [
  { key: 'completeness', label: 'Data Completeness' },
  { key: 'accuracy', label: 'Price Accuracy' },
  { key: 'consistency', label: 'Schema Consistency' },
  { key: 'continuity', label: 'Date Continuity' },
]

async function loadData() {
  loading.value = true
  try {
    const [issuesRes, scoreRes] = await Promise.all([
      qualityApi.issues(),
      qualityApi.healthScore(),
    ])
    issues.value = ((issuesRes as any).issues || []).map((i: any) => ({
      id: i.id,
      symbol: i.symbol,
      field: i.details?.field || i.issue_type,
      issue_type: i.issue_type.replace('_', ' ').replace(/\b\w/g, c => c.toUpperCase()),
      severity: i.severity,
      count: i.details?.missing_days || i.details?.days_stale || 1,
      first_date: i.details?.date || i.details?.date_start || '',
      last_date: i.details?.date || i.details?.date_end || '',
      status: i.status,
    }))
    healthScore.value = (scoreRes as any).overall ?? 0

    // Build check results from health score categories
    const cats = (scoreRes as any).categories || {}
    checkResults.value = CHECKS.map(c => {
      const score = cats[c.key] ?? 100
      return {
        check: c.label,
        status: score >= 90 ? 'pass' : score >= 60 ? 'warn' : 'fail',
        details: `${score}/100 — ${score >= 90 ? 'Good' : score >= 60 ? 'Needs attention' : 'Critical'}`,
      }
    })
  } catch {
    issues.value = []
    healthScore.value = 0
    checkResults.value = []
  } finally {
    loading.value = false
  }
}

const stats = computed(() => ({
  total: issues.value.length,
  high: issues.value.filter(i => i.severity === 'high' && i.status === 'open').length,
  medium: issues.value.filter(i => i.severity === 'medium' && i.status === 'open').length,
  low: issues.value.filter(i => i.severity === 'low' && i.status === 'open').length,
  fixed: issues.value.filter(i => i.status === 'fixed').length
}))

const filteredIssues = computed(() => {
  let result = issues.value
  if (selectedSymbol.value) result = result.filter(i => i.symbol.includes(selectedSymbol.value))
  if (selectedSeverity.value) result = result.filter(i => i.severity === selectedSeverity.value)
  return result
})

function getSeverityBadge(severity: string) {
  const map: Record<string, string> = { high: 'red', medium: 'amber', low: 'blue' }
  return map[severity] || 'blue'
}

function getStatusBadge(status: string) {
  const map: Record<string, string> = { open: 'amber', fixed: 'green', ignored: 'blue' }
  return map[status] || 'blue'
}

function getCheckStatus(status: string) {
  const map: Record<string, string> = { pass: '✓', warn: '⚠', fail: '✗' }
  return map[status] || '-'
}

async function runCheck() {
  try {
    await qualityApi.runCheck()
    loadData()
  } catch (e) {
    console.error('Run check failed:', e)
  }
}

async function fixIssue(id: string) {
  try {
    await qualityApi.fixIssue(id)
    loadData()
  } catch (e) {
    console.error('Fix failed:', e)
  }
}

async function ignoreIssue(id: string) {
  try {
    await qualityApi.ignoreIssue(id)
    loadData()
  } catch (e) {
    console.error('Ignore failed:', e)
  }
}

onMounted(loadData)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Data Quality</h2>
      <button class="btn btn-primary btn-sm" @click="runCheck">Run Check</button>
    </div>

    <div class="stats-row">
      <div class="stat-card stat-red">
        <span class="stat-label">High Severity</span>
        <span class="stat-value">{{ stats.high }}</span>
      </div>
      <div class="stat-card stat-amber">
        <span class="stat-label">Medium</span>
        <span class="stat-value">{{ stats.medium }}</span>
      </div>
      <div class="stat-card stat-blue">
        <span class="stat-label">Low</span>
        <span class="stat-value">{{ stats.low }}</span>
      </div>
      <div class="stat-card stat-green">
        <span class="stat-label">Fixed</span>
        <span class="stat-value">{{ stats.fixed }}</span>
      </div>
    </div>

    <div class="grid grid-2" style="margin-bottom: 16px;">
      <div class="card">
        <div class="card-title">Quality Check Summary</div>
        <table class="af check-table">
          <tbody>
            <tr v-for="c in checkResults" :key="c.check">
              <td class="check-status" :class="c.status">{{ getCheckStatus(c.status) }}</td>
              <td class="check-name">{{ c.check }}</td>
              <td class="check-details">{{ c.details }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <div class="card-title">Data Health Score</div>
        <div class="health-score">
          <div class="score-ring">
            <span class="score-value">{{ healthScore }}</span>
            <span class="score-label">/ 100</span>
          </div>
          <div class="score-details">
            <div class="score-item">
              <span>Completeness</span>
              <span class="score-pct">{{ checkResults.find(c => c.check === 'Data Completeness')?.details?.split('—')[0]?.trim() || '-' }}</span>
            </div>
            <div class="score-item">
              <span>Accuracy</span>
              <span class="score-pct">{{ checkResults.find(c => c.check === 'Price Accuracy')?.details?.split('—')[0]?.trim() || '-' }}</span>
            </div>
            <div class="score-item">
              <span>Freshness</span>
              <span class="score-pct">-</span>
            </div>
            <div class="score-item">
              <span>Consistency</span>
              <span class="score-pct">{{ checkResults.find(c => c.check === 'Schema Consistency')?.details?.split('—')[0]?.trim() || '-' }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="section-title">Issues</div>
    <div class="toolbar">
      <div class="toolbar-left">
        <input v-model="selectedSymbol" type="text" class="search-input" placeholder="Filter by symbol..." />
        <select v-model="selectedSeverity" class="select-sm">
          <option value="">All Severities</option>
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
        </select>
      </div>
    </div>

    <div class="card">
      <table class="af">
        <thead>
          <tr>
            <th>Symbol</th>
            <th>Field</th>
            <th>Issue Type</th>
            <th>Severity</th>
            <th>Count</th>
            <th>Date Range</th>
            <th>Status</th>
            <th style="width:120px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="i in filteredIssues" :key="i.id">
            <td class="code-cell">{{ i.symbol }}</td>
            <td class="field-cell">{{ i.field }}</td>
            <td>{{ i.issue_type }}</td>
            <td><span class="badge" :class="getSeverityBadge(i.severity)">{{ i.severity }}</span></td>
            <td class="number-cell">{{ i.count }}</td>
            <td class="date-cell">{{ i.first_date }} ~ {{ i.last_date }}</td>
            <td><span class="badge" :class="getStatusBadge(i.status)">{{ i.status }}</span></td>
            <td class="actions-cell">
              <button v-if="i.status === 'open'" class="btn btn-xs" @click="fixIssue(i.id)">Fix</button>
              <button v-if="i.status === 'open'" class="btn btn-xs" @click="ignoreIssue(i.id)">Ignore</button>
              <span v-else class="text-muted">-</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="info-section">
      <div class="info-icon">ℹ️</div>
      <div class="info-content">
        <div class="info-title">Quality Checks</div>
        <div class="info-text">
          The system automatically runs daily checks for missing values, outliers, data freshness,
          price continuity, volume integrity, and split adjustments. Issues are flagged by severity
          and can be fixed automatically or manually reviewed.
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stats-row { display: flex; gap: 12px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 18px; display: flex; flex-direction: column; gap: 4px; }
.stat-label { font-size: 11px; color: var(--text2); }
.stat-value { font-size: 22px; font-weight: 700; }
.stat-red .stat-value { color: var(--red); }
.stat-amber .stat-value { color: var(--amber); }
.stat-blue .stat-value { color: var(--primary); }
.stat-green .stat-value { color: var(--green); }

.check-table td { padding: 6px 6px; font-size: 11px; }
.check-status { width: 30px; font-weight: 600; }
.check-status.pass { color: var(--green); }
.check-status.warn { color: var(--amber); }
.check-status.fail { color: var(--red); }
.check-name { font-weight: 500; }
.check-details { color: var(--text2); }

.health-score { display: flex; gap: 24px; align-items: center; }
.score-ring { width: 100px; height: 100px; border-radius: 50%; background: conic-gradient(var(--green) 92%, var(--border) 0); display: flex; flex-direction: column; align-items: center; justify-content: center; }
.score-value { font-size: 28px; font-weight: 700; color: var(--green); }
.score-label { font-size: 12px; color: var(--text2); }
.score-details { flex: 1; display: flex; flex-direction: column; gap: 8px; }
.score-item { display: flex; justify-content: space-between; font-size: 12px; }
.score-pct { font-weight: 600; }

.section-title { font-size: 14px; font-weight: 600; color: var(--text); margin-bottom: 12px; }

.toolbar { display: flex; justify-content: space-between; margin-bottom: 12px; }
.toolbar-left { display: flex; gap: 8px; }
.search-input { width: 180px; padding: 6px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); }

.code-cell { font-family: var(--mono); color: var(--primary); }
.field-cell { font-family: var(--mono); }
.date-cell { font-size: 11px; color: var(--text2); }
.number-cell { font-family: var(--mono); }
.actions-cell { white-space: nowrap; }
.text-muted { color: var(--text2); }

.info-section { display: flex; gap: 12px; margin-top: 20px; padding: 16px; background: var(--bg); border-radius: var(--radius); }
.info-icon { font-size: 20px; }
.info-title { font-size: 13px; font-weight: 600; margin-bottom: 4px; }
.info-text { font-size: 12px; color: var(--text2); line-height: 1.5; }
</style>
