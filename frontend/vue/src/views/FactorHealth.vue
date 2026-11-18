<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, nextTick, onMounted, ref } from 'vue'
import { factorsApi } from '../services/factors'
import { useMarketsStore } from '../stores/markets'
import { useToast } from '../stores/toast'
import type { AlertRow, HealthOverviewRow, IcSeriesPoint, MonitoringHistoryRow, MonitoringRow } from '../types'

const { addToast } = useToast()
const marketsStore = useMarketsStore()
onMounted(() => { marketsStore.load() })

const FX_WINDOWS = ['20', '60', '120'] as const

const market = ref('')
const universe = ref('')
const rows = ref<HealthOverviewRow[]>([])
const checks = ref<Record<string, MonitoringRow>>({})
const alertsByFactor = ref<Record<string, AlertRow[]>>({})
const loading = ref(false)

const search = ref('')
const statusFilter = ref<'all' | 'healthy' | 'warning' | 'critical'>('all')
const sortKey = ref('status')
const sortDir = ref<'asc' | 'desc'>('desc')

const expanded = ref<string | null>(null)
const detailLoading = ref(false)
const icSeries = ref<IcSeriesPoint[]>([])
const history = ref<MonitoringHistoryRow[]>([])
const checking = ref<string | null>(null)

const charts = new Map<string, echarts.ECharts>()

const STATUS_RANK: Record<string, number> = { critical: 2, warning: 1, healthy: 0 }

function sortValue(r: HealthOverviewRow, key: string): string | number {
  switch (key) {
    case 'factor_name': return r.factor_name
    case 'ic20': return r.windows['20']?.ic_mean ?? -Infinity
    case 'ic60': return r.windows['60']?.ic_mean ?? -Infinity
    case 'ic120': return r.windows['120']?.ic_mean ?? -Infinity
    case 'ic_mean': return r.ic_mean
    case 'drift': return r.drift['60'] ?? -Infinity
    case 'status': return STATUS_RANK[r.status] ?? -1
    case 'last_check': return checks.value[r.factor_name]?.check_date || ''
    default: return r.factor_name
  }
}

const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  let list = rows.value.filter(r => {
    if (statusFilter.value !== 'all' && r.status !== statusFilter.value) return false
    if (q && !r.factor_name.toLowerCase().includes(q)) return false
    return true
  })
  const dir = sortDir.value === 'asc' ? 1 : -1
  list = [...list].sort((a, b) => {
    const va = sortValue(a, sortKey.value)
    const vb = sortValue(b, sortKey.value)
    if (va === vb) return a.factor_name.localeCompare(b.factor_name)
    return va < vb ? -dir : dir
  })
  return list
})

function setSort(key: string) {
  if (sortKey.value === key) {
    sortDir.value = sortDir.value === 'asc' ? 'desc' : 'asc'
  } else {
    sortKey.value = key
    sortDir.value = key === 'factor_name' ? 'asc' : 'desc'
  }
}

function sortArrow(key: string) {
  if (sortKey.value !== key) return ''
  return sortDir.value === 'asc' ? ' ↑' : ' ↓'
}

async function load() {
  loading.value = true
  try {
    const [o, m, a] = await Promise.all([
      factorsApi.monitoringOverview(market.value, universe.value) as unknown as Promise<{ factors?: HealthOverviewRow[] }>,
      factorsApi.monitoring(market.value, universe.value, 500) as unknown as Promise<{ factors?: MonitoringRow[] }>,
      factorsApi.listAlerts({ market: market.value, universe: universe.value, status: 'all', limit: 500 }) as unknown as Promise<{ alerts?: AlertRow[] }>,
    ])
    rows.value = o.factors || []
    const checkMap: Record<string, MonitoringRow> = {}
    for (const r of m.factors || []) checkMap[r.factor_name] = r
    checks.value = checkMap
    const alertMap: Record<string, AlertRow[]> = {}
    for (const al of a.alerts || []) {
      ;(alertMap[al.factor_name] ||= []).push(al)
    }
    alertsByFactor.value = alertMap
    if (expanded.value && !rows.value.some(r => r.factor_name === expanded.value)) collapse()
  } catch {
    rows.value = []
    checks.value = {}
    alertsByFactor.value = {}
  } finally {
    loading.value = false
  }
}

async function toggle(row: HealthOverviewRow) {
  if (expanded.value === row.factor_name) {
    collapse()
    return
  }
  expanded.value = row.factor_name
  icSeries.value = []
  history.value = []
  detailLoading.value = true
  try {
    const [s, h] = await Promise.all([
      factorsApi.icSeries(row.factor_name, row.market, row.universe, 500) as unknown as Promise<{ series?: IcSeriesPoint[] }>,
      factorsApi.monitoringHistory(row.factor_name, row.market, row.universe, 50) as unknown as Promise<{ history?: MonitoringHistoryRow[] }>,
    ])
    icSeries.value = s.series || []
    history.value = h.history || []
  } catch {
    icSeries.value = []
    history.value = []
  } finally {
    detailLoading.value = false
    await nextTick()
    renderChart(row.factor_name)
  }
}

function collapse() {
  if (expanded.value) {
    charts.get(expanded.value)?.dispose()
    charts.delete(expanded.value)
  }
  expanded.value = null
  icSeries.value = []
  history.value = []
}

function renderChart(name: string) {
  const el = document.getElementById(`fh-chart-${name}`)
  if (!el || !icSeries.value.length) return
  charts.get(name)?.dispose()
  const chart = echarts.init(el)
  charts.set(name, chart)
  chart.setOption({
    grid: { left: 48, right: 12, top: 16, bottom: 24 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: icSeries.value.map(d => d.date), axisLabel: { fontSize: 9, hideOverlap: true } },
    yAxis: { type: 'value', axisLabel: { fontSize: 9 } },
    series: [{
      type: 'bar',
      data: icSeries.value.map(d => ({ value: +d.ic.toFixed(4), itemStyle: { color: d.ic >= 0 ? '#059669' : '#dc2626' } })),
      barMaxWidth: 4,
    }],
  })
}

function checkMarkets(): string[] {
  if (market.value) return [market.value]
  return [...new Set(rows.value.map(r => r.market).filter(Boolean))]
}

async function checkAll() {
  const markets = checkMarkets()
  if (!markets.length) return
  checking.value = '*'
  try {
    const totals = { healthy: 0, warning: 0, critical: 0 }
    for (const m of markets) {
      const resp = (await factorsApi.checkAllMonitoring(m)) as { summary?: Record<string, number> }
      const s = resp.summary || {}
      totals.healthy += s.healthy ?? 0
      totals.warning += s.warning ?? 0
      totals.critical += s.critical ?? 0
    }
    addToast(`Checked ${markets.length} market(s): ${totals.healthy} healthy, ${totals.warning} warning, ${totals.critical} critical`, 'success')
    await load()
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || 'Health check failed', 'error')
  } finally {
    checking.value = null
  }
}

async function checkOne(row: HealthOverviewRow) {
  checking.value = row.factor_name
  try {
    await factorsApi.checkMonitoring(row.factor_name, row.market, row.universe)
    addToast(`Checked ${row.factor_name}`, 'success')
    await load()
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || 'Health check failed', 'error')
  } finally {
    checking.value = null
  }
}

function statusBadge(s: string) {
  return { healthy: 'green', warning: 'amber', critical: 'red', unknown: 'gray', not_checked: 'gray' }[s] || 'gray'
}

function fmtIC(v: number | null | undefined) {
  return v == null ? '—' : v.toFixed(4)
}
function fmtDrift(v: number | null | undefined) {
  return v == null ? '—' : (v >= 0 ? '+' : '') + v.toFixed(4)
}
function fmtDate(d: string | null | undefined) {
  return d ? d.slice(0, 19).replace('T', ' ') : '—'
}

onMounted(load)
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Factor Health</h2>
        <span class="sub">IC decay over time — windowed IC, drift vs history, sign flips</span>
      </div>
      <div class="header-actions">
        <select v-model="market" class="select-sm" @change="load">
          <option value="">all markets</option>
          <option v-for="m in marketsStore.markets" :key="m.market" :value="m.market">
            {{ m.label }}
          </option>
        </select>
        <button class="btn btn-primary btn-sm" :disabled="checking === '*' || !filtered.length" @click="checkAll">
          {{ checking === '*' ? 'Checking…' : 'Check All' }}
        </button>
      </div>
    </div>

    <div class="card">
      <div class="list-head">
        <h3>Decay overview</h3>
        <input v-model="search" class="search-input" placeholder="Search factor…" />
        <select v-model="statusFilter" class="select-sm">
          <option value="all">All statuses</option>
          <option value="healthy">Healthy</option>
          <option value="warning">Warning</option>
          <option value="critical">Critical</option>
        </select>
      </div>

      <table class="af">
        <thead>
          <tr>
            <th class="sortable" @click="setSort('factor_name')">Factor{{ sortArrow('factor_name') }}</th>
            <th class="num sortable" @click="setSort('ic20')">IC · 20d{{ sortArrow('ic20') }}</th>
            <th class="num sortable" @click="setSort('ic60')">IC · 60d{{ sortArrow('ic60') }}</th>
            <th class="num sortable" @click="setSort('ic120')">IC · 120d{{ sortArrow('ic120') }}</th>
            <th class="num sortable" @click="setSort('ic_mean')">Historical IC{{ sortArrow('ic_mean') }}</th>
            <th class="num sortable" title="60-day window mean − full-history mean" @click="setSort('drift')">Drift{{ sortArrow('drift') }}</th>
            <th class="sortable" @click="setSort('status')">Status{{ sortArrow('status') }}</th>
            <th class="sortable" @click="setSort('last_check')">Last check{{ sortArrow('last_check') }}</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="9" class="empty">Loading…</td></tr>
          <tr v-else-if="!filtered.length"><td colspan="9" class="empty">
            <div class="empty-state">
              <p class="empty-title">No factor health data</p>
              <p>No factor health data yet — push an IC series with PUT /api/factor/&lt;name&gt;/ic and its drift windows and check history will appear here.</p>
              <p v-if="rows.length" class="muted">No factor matches the current search / status filter.</p>
            </div>
          </td></tr>

          <template v-for="r in filtered" :key="r.factor_name">
            <tr class="row-click" :class="{ open: expanded === r.factor_name }" @click="toggle(r)">
              <td class="name">
                <span class="chev">{{ expanded === r.factor_name ? '▾' : '▸' }}</span>{{ r.factor_name }}
                <span class="mkt">{{ r.market || '—' }}</span>
              </td>
              <td class="num">{{ fmtIC(r.windows['20']?.ic_mean) }}</td>
              <td class="num">{{ fmtIC(r.windows['60']?.ic_mean) }}</td>
              <td class="num">{{ fmtIC(r.windows['120']?.ic_mean) }}</td>
              <td class="num">{{ fmtIC(r.ic_mean) }}</td>
              <td class="num" :class="(r.drift['60'] ?? 0) >= 0 ? 'pos' : 'neg'" :title="`ICIR ${r.icir} · positive ${(r.positive_ratio * 100).toFixed(1)}% · ${r.n_dates} dates`">
                {{ fmtDrift(r.drift['60']) }}
                <span v-if="r.sign_flip['60']" class="flip">flip</span>
              </td>
              <td><span class="badge" :class="statusBadge(r.status)">{{ r.status }}</span></td>
              <td class="mono">{{ fmtDate(checks[r.factor_name]?.check_date) }}</td>
              <td @click.stop>
                <button class="btn btn-xs" :disabled="!!checking" @click="checkOne(r)">Check</button>
              </td>
            </tr>

            <tr v-if="expanded === r.factor_name" class="detail-row">
              <td colspan="9">
                <div v-if="detailLoading" class="empty">Loading detail…</div>
                <div v-else class="detail">
                  <div class="detail-block">
                    <div class="detail-title">IC trend · stored daily IC ({{ icSeries.length }})</div>
                    <div v-if="icSeries.length" :id="`fh-chart-${r.factor_name}`" class="ic-chart"></div>
                    <div v-else class="empty-inline">No stored IC series for this factor.</div>
                  </div>

                  <div class="detail-block">
                    <div class="detail-title">Check history ({{ history.length }})</div>
                    <table v-if="history.length" class="af sub-table">
                      <thead>
                        <tr><th>Checked</th><th class="num">Recent IC</th><th class="num">Historical IC</th><th class="num">Drift</th><th>Status</th><th>Alerts</th></tr>
                      </thead>
                      <tbody>
                        <tr v-for="h in history" :key="h.id">
                          <td class="mono">{{ fmtDate(h.check_date) }}</td>
                          <td class="num">{{ fmtIC(h.recent_ic_mean) }}</td>
                          <td class="num">{{ fmtIC(h.historical_ic_mean) }}</td>
                          <td class="num">{{ fmtDrift(h.ic_drift) }}</td>
                          <td><span class="badge" :class="statusBadge(h.status)">{{ h.status }}</span></td>
                          <td class="alerts">
                            <span v-if="!h.alerts?.length" class="muted">—</span>
                            <span v-for="(a, i) in h.alerts" :key="i" class="alert-chip">{{ a }}</span>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                    <div v-else class="empty-inline">No checks yet — press <b>Check</b> to record one.</div>
                  </div>

                  <div class="detail-block">
                    <div class="detail-title">Alerts ({{ (alertsByFactor[r.factor_name] || []).length }})</div>
                    <div v-if="(alertsByFactor[r.factor_name] || []).length" class="alerts">
                      <div v-for="al in alertsByFactor[r.factor_name]" :key="al.id" class="alert-line">
                        <span class="badge" :class="al.severity === 'critical' ? 'red' : 'amber'">{{ al.severity }}</span>
                        <span>{{ al.message || al.alert_type }}</span>
                        <span class="badge" :class="al.acknowledged ? 'gray' : 'amber'">{{ al.acknowledged ? 'acknowledged' : 'open' }}</span>
                      </div>
                    </div>
                    <div v-else class="empty-inline">No alerts.</div>
                  </div>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 12px; }
.header-actions { display: flex; gap: 8px; align-items: center; }
.list-head { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; }
.list-head h3 { flex: 1; }
.search-input {
  padding: 4px 8px; font-size: 11px; border: 1px solid var(--border);
  border-radius: 5px; background: var(--bg); color: var(--text); outline: none; width: 180px;
}
.search-input:focus { border-color: var(--primary); }
.num { text-align: right; font-variant-numeric: tabular-nums; }
.mono { font-family: var(--mono); font-size: 10px; }
.name { font-weight: 500; }
.mkt { font-size: 9px; color: var(--text2); margin-left: 6px; font-family: var(--mono); }
.chev { display: inline-block; width: 12px; color: var(--text2); }
.sortable { cursor: pointer; user-select: none; }
.sortable:hover { color: var(--text); }
.row-click { cursor: pointer; }
.row-click.open td { background: var(--hover); }
.pos { color: var(--green); }
.neg { color: var(--red); }
.flip { color: var(--amber); font-size: 9px; margin-left: 4px; text-transform: uppercase; }
.muted { color: var(--text2); }
.empty-state { max-width: 520px; margin: 0 auto; white-space: normal; }
.empty-title { font-weight: 600; color: var(--text); margin-bottom: 4px; }
.empty-inline { color: var(--text2); font-size: 11px; padding: 8px 0; }
.detail-row td { background: var(--hover); }
.detail { display: grid; grid-template-columns: 1.4fr 1fr 1fr; gap: 16px; padding: 6px 2px; align-items: start; }
.detail-block { min-width: 0; }
.detail-title { font-size: 11px; font-weight: 600; margin-bottom: 6px; }
.ic-chart { width: 100%; height: 160px; }
.sub-table { font-size: 10px; white-space: normal; }
.alerts { display: flex; flex-direction: column; gap: 3px; max-width: 260px; white-space: normal; }
.alert-line { display: flex; align-items: center; gap: 6px; font-size: 10px; white-space: normal; }
.alert-chip { font-size: 10px; color: var(--amber); display: block; }
@media (max-width: 900px) {
  .detail { grid-template-columns: 1fr; }
}
</style>
