<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import HomeChart from '../components/home/HomeChart.vue'
import AsyncState from '../components/AsyncState.vue'
import { t } from '../i18n'
import { backtestApi } from '../services/backtest'
import { portfolioApi, type PortfolioEvaluation, type StrategyPortfolio } from '../services/strategyPortfolios'
import { useToast } from '../stores/toast'

const route = useRoute()
const router = useRouter()
const { addToast } = useToast()

const rows = ref<StrategyPortfolio[]>([])
const runs = ref<any[]>([])
const loading = ref(false)
const error = ref('')
const saving = ref(false)
const showForm = ref(false)
const name = ref('')
const description = ref('')
const runQuery = ref('')
const draftMembers = ref<Array<{ run_id: string; weight: number; name: string }>>([])
const evaluation = ref<PortfolioEvaluation | null>(null)
const detailLoading = ref(false)

const selectedId = computed(() => String(route.query.portfolio || ''))
const selected = computed(() => rows.value.find(row => row.portfolio_id === selectedId.value) || null)
const completedRuns = computed(() => {
  const needle = runQuery.value.trim().toLowerCase()
  return runs.value.filter((run) => {
    if (run.status !== 'completed') return false
    if (!needle) return true
    const haystack = [
      run.name,
      run.run_id,
      run.strategy_id,
      run.start_date,
      run.end_date,
      JSON.stringify(run.params || {}),
    ].join(' ').toLowerCase()
    return haystack.includes(needle)
  })
})
const availableRuns = computed(() =>
  completedRuns.value.filter(run => !draftMembers.value.some(member => member.run_id === run.run_id)),
)

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [list, runRes] = await Promise.all([
      portfolioApi.list() as unknown as Promise<{ portfolios: StrategyPortfolio[] }>,
      backtestApi.runs(200) as unknown as Promise<{ runs: any[] }>,
    ])
    rows.value = list.portfolios || []
    runs.value = runRes.runs || []
    if (selectedId.value) await loadDetail(selectedId.value)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not load portfolios')
  } finally {
    loading.value = false
  }
}

async function loadDetail(id: string) {
  detailLoading.value = true
  evaluation.value = null
  try {
    evaluation.value = (await portfolioApi.evaluate(id)) as unknown as PortfolioEvaluation
    document.title = `${evaluation.value.portfolio?.name || id} · AlphaForge`
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not evaluate the portfolio'), 'error')
  } finally {
    detailLoading.value = false
  }
}

function openDetail(id: string) {
  void router.replace({ query: { ...route.query, portfolio: id } })
}

function closeDetail() {
  document.title = `${t('Strategy portfolios')} · AlphaForge`
  const query = { ...route.query }
  delete query.portfolio
  void router.replace({ query })
}

function startCreate() {
  showForm.value = true
  name.value = ''
  description.value = ''
  draftMembers.value = []
  runQuery.value = ''
}

function addRun(run: any) {
  if (draftMembers.value.some(member => member.run_id === run.run_id)) return
  draftMembers.value.push({
    run_id: run.run_id,
    weight: 1,
    name: run.name || run.run_id,
  })
}

function removeRun(runId: string) {
  draftMembers.value = draftMembers.value.filter(member => member.run_id !== runId)
}

async function save() {
  if (!name.value.trim() || !draftMembers.value.length) {
    addToast(t('Name and at least one backtest are required'), 'warning')
    return
  }
  saving.value = true
  try {
    const res: any = await portfolioApi.create({
      name: name.value.trim(),
      description: description.value,
      members: draftMembers.value.map(member => ({ run_id: member.run_id, weight: Number(member.weight) || 1 })),
    })
    const portfolio = res.portfolio as StrategyPortfolio
    showForm.value = false
    await load()
    openDetail(portfolio.portfolio_id)
    addToast(t('Portfolio created'), 'success')
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not create the portfolio'), 'error')
  } finally {
    saving.value = false
  }
}

async function remove(portfolio: StrategyPortfolio) {
  if (!window.confirm(t('Delete the portfolio "{name}"?', { name: portfolio.name }))) return
  try {
    await portfolioApi.remove(portfolio.portfolio_id)
    closeDetail()
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the portfolio'), 'error')
  }
}

const chart = computed(() => {
  const series = evaluation.value?.equity || []
  if (series.length < 2) return null
  return {
    animation: false,
    grid: { left: 52, right: 16, top: 20, bottom: 30 },
    tooltip: { trigger: 'axis' },
    legend: { top: 0, textStyle: { fontSize: 10 } },
    xAxis: { type: 'category', data: series.map(point => point.date), axisLabel: { fontSize: 10 } },
    yAxis: { type: 'value', axisLabel: { fontSize: 10 }, splitLine: { lineStyle: { color: 'rgba(148,163,184,0.16)' } } },
    series: [
      { name: t('Portfolio'), type: 'line', data: series.map(point => point.equity), showSymbol: false, itemStyle: { color: '#3b82f6' } },
      { name: t('Benchmark'), type: 'line', data: series.map(point => point.benchmark), showSymbol: false, itemStyle: { color: '#94a3b8' } },
    ],
  }
})

function pct(value?: number | null) {
  return value == null || Number.isNaN(Number(value)) ? '—' : `${(Number(value) * 100).toFixed(2)}%`
}
function num(value?: number | null) {
  return value == null || Number.isNaN(Number(value)) ? '—' : Number(value).toFixed(2)
}

watch(selectedId, (id) => { if (id) void loadDetail(id) })
onMounted(load)
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>{{ t('Strategy portfolios') }}</h2>
        <span class="sub">{{ t('Weighted combinations of completed backtests') }}</span>
      </div>
    </div>

    <div v-if="selectedId && selected" class="card">
      <div class="detail-head">
        <div>
          <button class="back-link" @click="closeDetail">{{ t('← Back to portfolios') }}</button>
          <h3>{{ selected.name }}</h3>
          <span class="sub">{{ selected.description || t('No description') }}</span>
        </div>
        <div class="row-actions">
          <button class="btn btn-sm" :disabled="detailLoading" @click="loadDetail(selectedId)">{{ t('Refresh') }}</button>
          <button class="btn btn-sm btn-danger" @click="remove(selected)">{{ t('Delete') }}</button>
        </div>
      </div>

      <div v-if="detailLoading" class="placeholder"><p>{{ t('Evaluating the portfolio…') }}</p></div>
      <template v-else-if="evaluation">
        <div class="stat-row portfolio-stats">
          <div class="stat-card"><div class="stat-value" :class="(evaluation.metrics.total_return ?? 0) >= 0 ? 'pos' : 'neg'">{{ pct(evaluation.metrics.total_return) }}</div><div class="stat-label">{{ t('Total return') }}</div></div>
          <div class="stat-card"><div class="stat-value">{{ pct(evaluation.metrics.cagr) }}</div><div class="stat-label">CAGR</div></div>
          <div class="stat-card"><div class="stat-value">{{ num(evaluation.metrics.sharpe) }}</div><div class="stat-label">{{ t('Sharpe') }}</div></div>
          <div class="stat-card"><div class="stat-value neg">{{ pct(evaluation.metrics.max_drawdown) }}</div><div class="stat-label">{{ t('Max drawdown') }}</div></div>
          <div class="stat-card"><div class="stat-value">{{ pct(evaluation.metrics.volatility) }}</div><div class="stat-label">{{ t('Volatility') }}</div></div>
          <div class="stat-card"><div class="stat-value">{{ pct(evaluation.metrics.benchmark_return) }}</div><div class="stat-label">{{ t('Benchmark') }}</div></div>
        </div>

        <div class="card portfolio-chart">
          <div class="detail-head">
            <h3>{{ t('Portfolio equity') }}</h3>
            <span class="sub">{{ evaluation.start }} → {{ evaluation.end }}</span>
          </div>
          <HomeChart v-if="chart" :options="chart" height="320px" />
          <div v-else class="placeholder"><p>{{ t('No common dates across the selected runs.') }}</p></div>
        </div>

        <div class="card">
          <h3>{{ t('Members') }}</h3>
          <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Backtest') }}</th><th class="num">{{ t('Weight') }}</th><th class="num">{{ t('Return') }}</th><th class="num">{{ t('Sharpe') }}</th><th>{{ t('Window') }}</th></tr></thead>
              <tbody>
                <tr v-for="member in evaluation.members" :key="member.run_id">
                  <td><div>{{ member.name }}</div><div class="sub mono">{{ member.run_id }}</div></td>
                  <td class="num">{{ member.weight }}</td>
                  <td class="num" :class="member.total_return >= 0 ? 'pos' : 'neg'">{{ pct(member.total_return) }}</td>
                  <td class="num">{{ num(member.sharpe) }}</td>
                  <td class="mono">{{ member.start }} → {{ member.end }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </template>
    </div>

    <div v-else class="card">
      <div class="detail-head">
        <span class="sub">{{ t('Saved portfolios') }}</span>
        <button class="btn btn-primary btn-sm" @click="startCreate">+ {{ t('New portfolio') }}</button>
      </div>

      <div v-if="showForm" class="portfolio-form">
        <div class="row-actions">
          <input v-model="name" class="param-input" :placeholder="t('Portfolio name')" />
          <input v-model="description" class="param-input wide" :placeholder="t('Description (optional)')" />
        </div>
        <div class="portfolio-picker">
          <div class="portfolio-runs">
            <div class="sub">{{ t('Completed backtests') }}</div>
            <input v-model="runQuery" class="param-input" :placeholder="t('Search backtests')" />
            <div class="run-list">
              <button v-for="run in availableRuns.slice(0, 80)" :key="run.run_id" class="run-row" @click="addRun(run)">
                <span>
                  {{ run.name || run.run_id }}
                  <span class="sub">· {{ run.strategy_id || '—' }} · {{ run.start_date || '—' }} → {{ run.end_date || '—' }}</span>
                </span>
                <span class="sub">{{ pct(run.metrics?.total_return) }}</span>
              </button>
              <div v-if="!availableRuns.length" class="sub">{{ t('No more completed backtests.') }}</div>
            </div>
          </div>
          <div class="portfolio-chosen">
            <div class="sub">{{ t('Selected ({n})', { n: draftMembers.length }) }}</div>
            <div v-for="member in draftMembers" :key="member.run_id" class="chosen-row">
              <span>{{ member.name }}</span>
              <input v-model.number="member.weight" class="param-input" type="number" min="0.01" step="0.1" style="max-width:80px" />
              <button class="btn btn-xs" @click="removeRun(member.run_id)">×</button>
            </div>
            <div v-if="!draftMembers.length" class="sub">{{ t('Add at least one backtest.') }}</div>
          </div>
        </div>
        <div class="row-actions">
          <button class="btn btn-primary btn-sm" :disabled="saving" @click="save">{{ saving ? t('Saving…') : t('Create portfolio') }}</button>
          <button class="btn btn-sm" @click="showForm = false">{{ t('Cancel') }}</button>
        </div>
      </div>

      <AsyncState
        :loading="loading"
        :error="error"
        :empty="!loading && !rows.length"
        :empty-text="t('No portfolios yet. Create one from two or more completed backtests to see the combined equity, correlation and risk.')"
        :retry="load"
      >
        <div class="table-scroll">
          <table class="af">
            <thead><tr><th>{{ t('Name') }}</th><th>{{ t('Description') }}</th><th class="num">{{ t('Members') }}</th><th>{{ t('Updated') }}</th><th></th></tr></thead>
            <tbody>
              <tr v-for="portfolio in rows" :key="portfolio.portfolio_id" class="row-click" @click="openDetail(portfolio.portfolio_id)">
                <td>{{ portfolio.name }}</td>
                <td class="sub">{{ portfolio.description || '—' }}</td>
                <td class="num">{{ portfolio.member_count ?? 0 }}</td>
                <td class="mono">{{ String(portfolio.updated_at || '').slice(0, 16).replace('T', ' ') }}</td>
                <td class="row-actions"><button class="btn btn-xs" @click.stop="openDetail(portfolio.portfolio_id)">{{ t('Open') }}</button></td>
              </tr>
            </tbody>
          </table>
        </div>
      </AsyncState>
    </div>
  </div>
</template>

<style scoped>
.back-link { border: none; background: transparent; color: var(--text2); font-size: 11px; padding: 0; margin-bottom: 2px; cursor: pointer; }
.back-link:hover { color: var(--primary); }
.row-click { cursor: pointer; }
.row-click:hover { background: var(--hover); }
.portfolio-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px; margin: 10px 0 12px; }
.portfolio-stats .stat-card { padding: 10px 12px; }
.portfolio-chart { margin-bottom: 12px; }
.portfolio-form { margin: 10px 0 14px; padding: 10px; border: 1px solid var(--border); border-radius: 8px; }
.portfolio-form .wide { min-width: 260px; flex: 1; }
.portfolio-picker { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 10px 0; }
.portfolio-runs, .portfolio-chosen { display: flex; flex-direction: column; gap: 4px; }
.run-list { max-height: 220px; overflow-y: auto; display: flex; flex-direction: column; gap: 2px; }
.run-row { display: flex; justify-content: space-between; gap: 8px; padding: 4px 6px; border: 1px solid var(--border); border-radius: 5px; background: var(--card); font-size: 11px; cursor: pointer; text-align: left; }
.run-row:hover { background: var(--hover); }
.chosen-row { display: flex; align-items: center; gap: 6px; font-size: 11px; }
.chosen-row span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
@media (max-width: 900px) { .portfolio-picker { grid-template-columns: 1fr; } }
</style>
