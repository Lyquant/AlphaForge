<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { dataApi } from '../services/data'
import { marketsApi } from '../services/markets'
import { useToast } from '../stores/toast'
import type { MarketSpec } from '../services/markets'
import type { DataDataset, DataJob, DataRun, DataSource } from '../types'

const { addToast } = useToast()

const datasets = ref<DataDataset[]>([])
const sources = ref<DataSource[]>([])
const runs = ref<DataRun[]>([])
const jobs = ref<DataJob[]>([])
const health = ref<Record<string, any> | null>(null)
const markets = ref<MarketSpec[]>([])
const loading = ref(true)
const busy = ref(false)
const loaded = ref(false)
let pollTimer: number | undefined
let refreshTimer: number | undefined

const activeJob = computed(() => jobs.value.find((j) => j.status === 'queued' || j.status === 'running'))
const summary = computed(() => health.value?.summary ?? {})

const statusBadge = (status: string) =>
  ({ ready: 'green', pending: 'amber', blocked: 'gray', ok: 'green', failed: 'red',
     running: 'blue', queued: 'blue', cancelled: 'amber', completed: 'green',
     never: 'gray' } as Record<string, string>)[status] || 'gray'

const sourceBadge = (source: DataSource) => {
  if (!source.installed) return 'gray'
  if (!source.configured) return 'amber'
  if (source.last_error) return 'red'
  return 'green'
}

const marketBadge = (status: string) =>
  ({ live: 'green', ingestible: 'blue', planned: 'gray' } as Record<string, string>)[status] || 'gray'

const sourceState = (source: DataSource) => {
  if (!source.installed) return 'not installed'
  if (!source.configured) return 'not configured'
  if (source.last_error) return 'error'
  return 'ready'
}

async function loadAll() {
  try {
    const [ds, src, rn, jb, hl, mk] = await Promise.all([
      dataApi.datasets() as unknown as Promise<{ datasets: DataDataset[] }>,
      dataApi.sources() as unknown as Promise<{ sources: DataSource[] }>,
      dataApi.runs(30) as unknown as Promise<{ runs: DataRun[] }>,
      dataApi.jobs(20) as unknown as Promise<{ jobs: DataJob[] }>,
      dataApi.health() as unknown as Promise<Record<string, any>>,
      marketsApi.catalog() as unknown as Promise<{ markets: MarketSpec[] }>,
    ])
    datasets.value = ds.datasets || []
    sources.value = src.sources || []
    runs.value = rn.runs || []
    jobs.value = jb.jobs || []
    health.value = hl
    markets.value = mk.markets || []
  } catch (e: any) {
    if (!loaded.value) {
      addToast(e?.response?.data?.detail || 'Failed to load data module status', 'error')
    }
  } finally {
    loading.value = false
    loaded.value = true
  }
}

async function pollJobs() {
  try {
    const jb = (await dataApi.jobs(20)) as unknown as { jobs: DataJob[] }
    jobs.value = jb.jobs || []
  } catch {
    /* transient: the page keeps the last state */
  }
}

async function triggerSync(datasetsToSync: string[] = []) {
  busy.value = true
  try {
    await dataApi.sync({ datasets: datasetsToSync })
    addToast('Sync queued', 'success')
    await loadAll()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Failed to queue the sync', 'error')
  } finally {
    busy.value = false
  }
}

async function bootstrap() {
  busy.value = true
  try {
    const res = (await dataApi.bootstrap()) as any
    addToast(`Mirror schema ready: ${(res.tables || []).length} tables`, 'success')
    await loadAll()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not create the mirror schema', 'error')
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  await loadAll()
  pollTimer = window.setInterval(pollJobs, 4000)
  refreshTimer = window.setInterval(loadAll, 30000)
})

onUnmounted(() => {
  if (pollTimer) window.clearInterval(pollTimer)
  if (refreshTimer) window.clearInterval(refreshTimer)
})
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Data</h2>
        <span class="sub">Market and reference data acquisition · A-share mirror plus multi-market bars</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-sm" :disabled="busy" @click="bootstrap">Bootstrap schema</button>
        <button class="btn btn-primary btn-sm" :disabled="busy" @click="triggerSync([])">Sync now</button>
      </div>
    </div>

    <div v-if="loading" class="placeholder"><p>Loading data module status…</p></div>

    <template v-else>
      <div class="grid grid-4">
        <div class="card stat-card">
          <div class="stat-value">{{ (summary.adjusted_rows || 0).toLocaleString() }}</div>
          <div class="stat-label">Adjusted bars</div>
        </div>
        <div class="card stat-card">
          <div class="stat-value">{{ summary.adjusted_max_date || '—' }}</div>
          <div class="stat-label">Latest trade date</div>
        </div>
        <div class="card stat-card">
          <div class="stat-value">{{ summary.datasets_with_rows || 0 }} / {{ summary.datasets_ready || 0 }}</div>
          <div class="stat-label">Datasets populated</div>
        </div>
        <div class="card stat-card">
          <div class="stat-value">{{ sources.filter(s => sourceState(s) === 'ready').length }} / {{ sources.length }}</div>
          <div class="stat-label">Sources ready</div>
        </div>
      </div>

      <div v-if="activeJob" class="card" style="margin-bottom:12px">
        <div class="detail-head">
          <h3>Sync in progress</h3>
          <span class="badge blue">{{ activeJob.status }}</span>
        </div>
        <div class="ic-bar-bg">
          <div class="ic-bar" :style="{ width: activeJob.progress + '%', background: 'var(--primary)' }"></div>
        </div>
        <div class="sub" style="margin-top:6px">
          {{ activeJob.computed }} / {{ activeJob.total }} datasets · {{ activeJob.current_factor || '—' }}
        </div>
      </div>

      <div class="card" style="margin-bottom:12px">
        <h3>Sources</h3>
        <table class="af">
          <thead><tr><th>Source</th><th>State</th><th>Provides</th><th>Note</th></tr></thead>
          <tbody>
            <tr v-for="s in sources" :key="s.name">
              <td>{{ s.label }}</td>
              <td><span class="badge" :class="sourceBadge(s)">{{ sourceState(s) }}</span></td>
              <td class="mono">{{ s.capabilities.join(', ') || '—' }}</td>
              <td>{{ s.last_error || s.detail }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card" style="margin-bottom:12px">
        <h3>Markets</h3>
        <table class="af">
          <thead>
            <tr>
              <th>Market</th><th>Source</th><th>Intervals</th>
              <th class="num">Instruments</th><th>Coverage</th><th>Status</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in markets" :key="m.market">
              <td>
                <div>{{ m.label }}</div>
                <div class="sub-label mono">{{ m.market }}</div>
              </td>
              <td class="mono">{{ m.data_source }}</td>
              <td class="mono">{{ m.available_intervals.join(', ') }}</td>
              <td class="num">{{ m.instruments || '—' }}</td>
              <td>
                <template v-if="m.coverage.length">
                  <div v-for="c in m.coverage" :key="c.interval" class="sub-label">
                    <span class="mono">{{ c.interval }}</span> · {{ c.symbols }} symbols ·
                    {{ c.rows.toLocaleString() }} rows · {{ c.first_date || '—' }} → {{ c.last_date || '—' }}
                  </div>
                </template>
                <span v-else class="sub-label">no bars stored</span>
              </td>
              <td><span class="badge" :class="marketBadge(m.status)">{{ m.status }}</span></td>
            </tr>
            <tr v-if="!markets.length">
              <td colspan="6" class="empty">Market catalog unavailable.</td>
            </tr>
          </tbody>
        </table>
        <div class="sub-label" style="margin-top:8px">
          A-shares read the external <span class="mono">qlib_cn</span> market store; every other market is
          synced into this database by <span class="mono">scripts/sync_market_bars.py</span>. A planned market
          has no provider on this machine and holds no data.
        </div>
      </div>

      <div class="card" style="margin-bottom:12px">
        <h3>Datasets</h3>
        <table class="af">
          <thead>
            <tr>
              <th>Dataset</th><th>TuShare API</th><th>Status</th>
              <th class="num">Rows</th><th>Coverage</th><th>Last sync</th><th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in datasets" :key="d.name">
              <td>
                <div>{{ d.name }}</div>
                <div class="sub-label">{{ d.description }}</div>
              </td>
              <td class="mono">{{ d.tushare_api || '—' }}</td>
              <td><span class="badge" :class="statusBadge(d.status)">{{ d.status }}</span></td>
              <td class="num">{{ d.rows.toLocaleString() }}</td>
              <td>{{ d.min_date || '—' }} → {{ d.max_date || '—' }}</td>
              <td>
                <div>{{ d.state.last_run_at ? d.state.last_run_at.slice(0, 19) : '—' }}</div>
                <div class="sub-label" :class="d.state.last_status === 'failed' ? 'neg' : ''">
                  {{ d.state.last_status }}{{ d.state.last_error ? ' — ' + d.state.last_error : '' }}
                </div>
              </td>
              <td>
                <button
                  v-if="d.status === 'ready'"
                  class="btn btn-xs"
                  :disabled="busy"
                  @click="triggerSync([d.name])"
                >Sync</button>
                <span v-else class="badge gray">{{ d.status }}</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="card">
        <h3>Recent runs</h3>
        <table class="af">
          <thead>
            <tr><th>Dataset</th><th>Source</th><th>Mode</th><th>Status</th><th class="num">Rows</th><th>Started</th><th>Error</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in runs" :key="r.id">
              <td>{{ r.dataset }}</td>
              <td>{{ r.source }}</td>
              <td>{{ r.mode }}</td>
              <td><span class="badge" :class="statusBadge(r.status)">{{ r.status }}</span></td>
              <td class="num">{{ r.rows_loaded.toLocaleString() }}</td>
              <td>{{ r.started_at ? r.started_at.slice(0, 19) : '—' }}</td>
              <td class="neg">{{ r.error || '—' }}</td>
            </tr>
            <tr v-if="!runs.length">
              <td colspan="7" class="empty">No sync has run yet.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>

<style scoped>
.sub-label { font-size: 10px; color: var(--text2); opacity: 0.75; }
.neg { color: var(--red); }
</style>
