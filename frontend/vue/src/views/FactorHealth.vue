<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { factorsApi } from '../services/factors'
import { t } from '../i18n'
import { useMarketsStore } from '../stores/markets'
import { useToast } from '../stores/toast'
import type { AlertRow, HealthOverviewRow, IcSeriesPoint, MonitoringHistoryRow, MonitoringRow } from '../types'

const { addToast } = useToast()
const marketsStore = useMarketsStore()
const route = useRoute()
onMounted(() => { marketsStore.load() })

const FX_WINDOWS = ['20', '60', '120'] as const

const market = ref('')
const universe = ref('')
const allUniverses = computed(() => [...new Set(marketsStore.markets.flatMap((m: any) => m.universes || []))].sort())
const rows = ref<HealthOverviewRow[]>([])
const checks = ref<Record<string, MonitoringRow>>({})
const alertsByFactor = ref<Record<string, AlertRow[]>>({})
const loading = ref(false)
const loadError = ref('')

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

/** One factor can carry IC for several market/universe pairs; the pair is the row identity. */
function rowKey(r: { factor_name: string; market?: string | null; universe?: string | null }): string {
  return `${r.factor_name}::${r.market || ''}::${r.universe || ''}`
}

function chartElId(r: { factor_name: string; market?: string | null; universe?: string | null }): string {
  return `fh-chart-${rowKey(r).replace(/[^a-zA-Z0-9_-]/g, '_')}`
}

function sortValue(r: HealthOverviewRow, key: string): string | number {
  switch (key) {
    case 'factor_name': return r.factor_name
    case 'ic20': return r.windows['20']?.ic_mean ?? -Infinity
    case 'ic60': return r.windows['60']?.ic_mean ?? -Infinity
    case 'ic120': return r.windows['120']?.ic_mean ?? -Infinity
    case 'ic_mean': return r.ic_mean
    case 'drift': return r.drift['60'] ?? -Infinity
    case 'status': return STATUS_RANK[r.status] ?? -1
    case 'last_check': return checks.value[rowKey(r)]?.check_date || ''
    case 'last_date': return r.last_date || ''
    default: return r.factor_name
  }
}

const statusCounts = computed(() => {
  const counts = { healthy: 0, warning: 0, critical: 0 }
  for (const row of rows.value) {
    if (row.status === 'healthy') counts.healthy += 1
    else if (row.status === 'warning') counts.warning += 1
    else if (row.status === 'critical') counts.critical += 1
  }
  return counts
})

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
    if (va === vb) return rowKey(a).localeCompare(rowKey(b))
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

function alertMatches(al: AlertRow, r: HealthOverviewRow): boolean {
  return al.factor_name === r.factor_name
    && (!al.market || al.market === r.market)
    && (!al.universe || al.universe === r.universe)
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const [o, m, a] = await Promise.all([
      factorsApi.monitoringOverview(market.value, universe.value) as unknown as Promise<{ factors?: HealthOverviewRow[] }>,
      factorsApi.monitoring(market.value, universe.value, 500) as unknown as Promise<{ factors?: MonitoringRow[] }>,
      factorsApi.listAlerts({ market: market.value, universe: universe.value, status: 'all', limit: 500 }) as unknown as Promise<{ alerts?: AlertRow[] }>,
    ])
    rows.value = o.factors || []
    const checkMap: Record<string, MonitoringRow> = {}
    for (const r of m.factors || []) checkMap[rowKey(r)] = r
    checks.value = checkMap
    const alertMap: Record<string, AlertRow[]> = {}
    const rawAlerts = a.alerts || []
    for (const r of rows.value) {
      const matched = rawAlerts.filter(al => alertMatches(al, r))
      if (matched.length) alertMap[rowKey(r)] = matched
    }
    alertsByFactor.value = alertMap
    if (expanded.value && !rows.value.some(r => rowKey(r) === expanded.value)) collapse()
  } catch (e: any) {
    rows.value = []
    checks.value = {}
    alertsByFactor.value = {}
    loadError.value = e?.response?.data?.detail || t('Could not load factor health')
  } finally {
    loading.value = false
  }
}

async function toggle(row: HealthOverviewRow) {
  const key = rowKey(row)
  if (expanded.value === key) {
    collapse()
    return
  }
  expanded.value = key
  icSeries.value = []
  history.value = []
  detailLoading.value = true
  try {
    const [s, h] = await Promise.all([
      factorsApi.icSeries(row.factor_name, row.market, row.universe, 500) as unknown as Promise<{ series?: IcSeriesPoint[] }>,
      factorsApi.monitoringHistory(row.factor_name, row.market, row.universe, 50) as unknown as Promise<{ history?: MonitoringHistoryRow[] }>,
    ])
    if (expanded.value !== key) return
    icSeries.value = s.series || []
    history.value = h.history || []
  } catch {
    if (expanded.value !== key) return
    icSeries.value = []
    history.value = []
  } finally {
    if (expanded.value !== key) return
    detailLoading.value = false
    await nextTick()
    renderChart(row)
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

function renderChart(row: HealthOverviewRow) {
  const el = document.getElementById(chartElId(row))
  if (!el || !icSeries.value.length) return
  const key = rowKey(row)
  charts.get(key)?.dispose()
  const chart = echarts.init(el)
  charts.set(key, chart)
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
    addToast(
      t('Checked {markets} market(s): {healthy} healthy, {warning} warning, {critical} critical', {
        markets: markets.length,
        healthy: totals.healthy,
        warning: totals.warning,
        critical: totals.critical,
      }),
      'success',
    )
    await load()
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Health check failed'), 'error')
  } finally {
    checking.value = null
  }
}

async function checkOne(row: HealthOverviewRow) {
  checking.value = row.factor_name
  try {
    await factorsApi.checkMonitoring(row.factor_name, row.market, row.universe)
    addToast(t('Checked {name}', { name: row.factor_name }), 'success')
    await load()
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Health check failed'), 'error')
  } finally {
    checking.value = null
  }
}

const acking = ref<string | null>(null)

async function acknowledge(al: AlertRow) {
  acking.value = `${al.factor_name}:${al.alert_type}`
  try {
    await factorsApi.acknowledgeAlert(al.factor_name, al.alert_type)
    for (const list of Object.values(alertsByFactor.value)) {
      for (const row of list) {
        if (row.factor_name === al.factor_name && row.alert_type === al.alert_type) {
          row.acknowledged = true
        }
      }
    }
    addToast(t('Alert acknowledged'), 'success')
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Acknowledge failed'), 'error')
  } finally {
    acking.value = null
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

function isStale(d: string | null | undefined) {
  if (!d) return false
  const stamp = new Date(d).getTime()
  if (Number.isNaN(stamp)) return false
  return (Date.now() - stamp) / 86_400_000 > 10
}

async function applyRouteFilter() {
  const factor = String(route.query.factor || '')
  const marketFilter = String(route.query.market || '')
  const universeFilter = String(route.query.universe || '')
  if (factor) search.value = factor
  if (marketFilter) market.value = marketFilter
  if (universeFilter) universe.value = universeFilter
  await load()
  if (!factor) return
  const match = filtered.value[0]
  if (match) {
    if (expanded.value && expanded.value !== rowKey(match)) collapse()
    await toggle(match)
  }
}

onMounted(applyRouteFilter)
watch(() => route.query.factor, () => { void applyRouteFilter() })
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>{{ t('Factor Health') }}</h2>
        <span class="sub">{{ t('IC decay over time — windowed IC, drift vs history, sign flips') }}</span>
      </div>
      <div class="header-actions">
        <select v-model="market" class="select-sm" @change="load">
          <option value="">{{ t('all markets') }}</option>
          <option v-for="m in marketsStore.markets" :key="m.market" :value="m.market">
            {{ m.label }}
          </option>
        </select>
        <select v-model="universe" class="select-sm" @change="load">
          <option value="">{{ t('all universes') }}</option>
          <option v-for="u in allUniverses" :key="u" :value="u">{{ u }}</option>
        </select>
        <button class="btn btn-primary btn-sm" :disabled="checking === '*' || !filtered.length" @click="checkAll">
          {{ checking === '*' ? t('Checking…') : t('Check All') }}
        </button>
      </div>
    </div>

    <div class="stat-row">
      <div class="stat-card">
        <span class="stat-label">{{ t('Tracked factors') }}</span>
        <span class="stat-value-sm">{{ rows.length }}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">{{ t('Healthy') }}</span>
        <span class="stat-value-sm pos">{{ statusCounts.healthy }}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">{{ t('Warning') }}</span>
        <span class="stat-value-sm" style="color: var(--amber)">{{ statusCounts.warning }}</span>
      </div>
      <div class="stat-card">
        <span class="stat-label">{{ t('Critical') }}</span>
        <span class="stat-value-sm neg">{{ statusCounts.critical }}</span>
      </div>
    </div>

    <div class="card">
      <div class="list-head">
        <h3>{{ t('Decay overview') }}</h3>
        <input v-model="search" class="search-input" :placeholder="t('Search factor…')" />
        <select v-model="statusFilter" class="select-sm">
          <option value="all">{{ t('All statuses') }}</option>
          <option value="healthy">{{ t('Healthy') }}</option>
          <option value="warning">{{ t('Warning') }}</option>
          <option value="critical">{{ t('Critical') }}</option>
        </select>
      </div>

      <div class="table-scroll">
      <table class="af health-table table-actions">
        <thead>
          <tr>
            <th class="sortable" @click="setSort('factor_name')">{{ t('Factor') }}{{ sortArrow('factor_name') }}</th>
            <th class="num sortable" @click="setSort('ic20')">{{ t('IC · 20d') }}{{ sortArrow('ic20') }}</th>
            <th class="num sortable" @click="setSort('ic60')">{{ t('IC · 60d') }}{{ sortArrow('ic60') }}</th>
            <th class="num sortable col-optional" @click="setSort('ic120')">{{ t('IC · 120d') }}{{ sortArrow('ic120') }}</th>
            <th class="num sortable col-optional" @click="setSort('ic_mean')">{{ t('Historical IC') }}{{ sortArrow('ic_mean') }}</th>
            <th class="num sortable" :title="t('60-day window mean − full-history mean')" @click="setSort('drift')">{{ t('Drift') }}{{ sortArrow('drift') }}</th>
            <th class="sortable" @click="setSort('status')">{{ t('Status') }}{{ sortArrow('status') }}</th>
            <th class="sortable col-optional" @click="setSort('last_check')">{{ t('Last check') }}{{ sortArrow('last_check') }}</th>
            <th class="sortable" @click="setSort('last_date')">{{ t('IC through') }}{{ sortArrow('last_date') }}</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading"><td colspan="10" class="empty">{{ t('Loading…') }}</td></tr>
          <tr v-else-if="loadError"><td colspan="10" class="empty">
            <div class="empty-state">
              <p class="empty-title">{{ t('Could not load factor health') }}</p>
              <p>{{ loadError }}</p>
              <button class="btn btn-sm" @click="load">{{ t('Retry') }}</button>
            </div>
          </td></tr>
          <tr v-else-if="!filtered.length"><td colspan="10" class="empty">
            <div class="empty-state">
              <p class="empty-title">{{ t('No factor health data') }}</p>
              <p>{{ t('No factor health data yet — push an IC series with PUT /api/factor/<name>/ic and its drift windows and check history will appear here.') }}</p>
              <p v-if="rows.length" class="muted">{{ t('No factor matches the current search / status filter.') }}</p>
            </div>
          </td></tr>

          <template v-for="r in filtered" :key="rowKey(r)">
            <tr class="row-click" :class="{ open: expanded === rowKey(r) }" @click="toggle(r)">
              <td class="name">
                <span class="chev">{{ expanded === rowKey(r) ? '▾' : '▸' }}</span>{{ r.factor_name }}
                <span class="mkt">{{ r.market || '—' }}{{ r.universe ? ' / ' + r.universe : '' }}</span>
              </td>
              <td class="num">{{ fmtIC(r.windows['20']?.ic_mean) }}</td>
              <td class="num">{{ fmtIC(r.windows['60']?.ic_mean) }}</td>
              <td class="num col-optional">{{ fmtIC(r.windows['120']?.ic_mean) }}</td>
              <td class="num col-optional">{{ fmtIC(r.ic_mean) }}</td>
              <td class="num" :class="(r.drift['60'] ?? 0) >= 0 ? 'pos' : 'neg'" :title="t('ICIR {icir} · positive {positive}% · {n} dates', { icir: r.icir, positive: (r.positive_ratio * 100).toFixed(1), n: r.n_dates })">
                {{ fmtDrift(r.drift['60']) }}
                <span v-if="r.sign_flip['60']" class="flip">{{ t('flip') }}</span>
              </td>
              <td><span class="badge" :class="statusBadge(r.status)">{{ t(r.status) }}</span></td>
              <td class="mono col-optional">{{ fmtDate(checks[rowKey(r)]?.check_date) }}</td>
              <td class="mono">
                {{ fmtDate(r.last_date) }}
                <span v-if="isStale(r.last_date)" class="badge amber">{{ t('stale') }}</span>
              </td>
              <td @click.stop>
                <router-link class="btn btn-xs" :to="{ path: '/factors', query: { factor: r.factor_name, market: r.market, universe: r.universe, interval: '1d' } }">{{ t('Open') }}</router-link>
                <button class="btn btn-xs" :disabled="!!checking" @click="checkOne(r)">{{ t('Check') }}</button>
              </td>
            </tr>

            <tr v-if="expanded === rowKey(r)" class="detail-row">
              <td colspan="10">
                <div v-if="detailLoading" class="empty">{{ t('Loading detail…') }}</div>
                <div v-else class="detail">
                  <div class="detail-block">
                    <div class="detail-title">{{ t('IC trend · stored daily IC ({n})', { n: icSeries.length }) }}</div>
                    <div v-if="icSeries.length" :id="chartElId(r)" class="ic-chart"></div>
                    <div v-else class="empty-inline">{{ t('No stored IC series for this factor.') }}</div>
                  </div>

                  <div class="detail-block">
                    <div class="detail-title">{{ t('Check history ({n})', { n: history.length }) }}</div>
                    <table v-if="history.length" class="af sub-table">
                      <thead>
                        <tr><th>{{ t('Checked') }}</th><th class="num">{{ t('Recent IC') }}</th><th class="num">{{ t('Historical IC') }}</th><th class="num">{{ t('Drift') }}</th><th>{{ t('Status') }}</th><th>{{ t('Alerts') }}</th></tr>
                      </thead>
                      <tbody>
                        <tr v-for="h in history" :key="h.id">
                          <td class="mono">{{ fmtDate(h.check_date) }}</td>
                          <td class="num">{{ fmtIC(h.recent_ic_mean) }}</td>
                          <td class="num">{{ fmtIC(h.historical_ic_mean) }}</td>
                          <td class="num">{{ fmtDrift(h.ic_drift) }}</td>
                          <td><span class="badge" :class="statusBadge(h.status)">{{ t(h.status) }}</span></td>
                          <td class="alerts">
                            <span v-if="!h.alerts?.length" class="muted">—</span>
                            <span v-for="(a, i) in h.alerts" :key="i" class="alert-chip">{{ a }}</span>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                    <div v-else class="empty-inline">{{ t('No checks yet — press Check to record one.') }}</div>
                  </div>

                  <div class="detail-block">
                    <div class="detail-title">{{ t('Alerts ({n})', { n: (alertsByFactor[rowKey(r)] || []).length }) }}</div>
                    <div v-if="(alertsByFactor[rowKey(r)] || []).length" class="alerts">
                      <div v-for="al in alertsByFactor[rowKey(r)]" :key="al.id" class="alert-line">
                        <span class="badge" :class="al.severity === 'critical' ? 'red' : 'amber'">{{ t(al.severity) }}</span>
                        <span>{{ al.message || al.alert_type }}</span>
                        <span class="badge" :class="al.acknowledged ? 'gray' : 'amber'">{{ al.acknowledged ? t('acknowledged') : t('open') }}</span>
                        <button v-if="!al.acknowledged" class="btn btn-xs"
                                :disabled="acking === `${al.factor_name}:${al.alert_type}`"
                                @click.stop="acknowledge(al)">{{ t('Acknowledge') }}</button>
                      </div>
                    </div>
                    <div v-else class="empty-inline">{{ t('No alerts.') }}</div>
                  </div>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.health-table th:first-child, .health-table td:first-child { position: sticky; left: 0; background: var(--card); z-index: 1; }
.health-table th:first-child { z-index: 2; }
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
