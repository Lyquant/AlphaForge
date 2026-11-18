<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, nextTick, onMounted, onUnmounted, ref, watchEffect } from 'vue'
import { backtestApi } from '../services/strategies'
import type { BacktestRun } from '../services/strategies'
import { strategiesApi } from '../services/strategies'
import type { StrategyRow } from '../services/strategies'
import { useSidebarStore } from '../stores/sidebar'
import { useToast } from '../stores/toast'

const { addToast } = useToast()
const sidebar = useSidebarStore()
const OWNER = 'backtest'

const strategies = ref<StrategyRow[]>([])
const runs = ref<BacktestRun[]>([])
const strategyId = ref('')
const openRunId = ref('')
const startDate = ref('')
const endDate = ref('')
const initialCash = ref(1_000_000)
const running = ref(false)
const loadingRun = ref(false)
const detail = ref<any>(null)
const chartEl = ref<HTMLElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null
let pollTimer: number | undefined

const activeJob = ref<any>(null)
const metrics = computed<Record<string, number>>(() => detail.value?.run?.metrics || {})
const strategy = computed(
  () => strategies.value.find(s => s.strategy_id === strategyId.value) || null,
)
const strategyRuns = computed(() => runs.value.filter(r => r.strategy_id === strategyId.value))
const runsByStrategy = computed(() => {
  const map: Record<string, BacktestRun[]> = {}
  for (const run of runs.value) (map[run.strategy_id] ||= []).push(run)
  return map
})

async function load() {
  try {
    const [s, r] = await Promise.all([
      strategiesApi.list() as unknown as Promise<{ strategies: StrategyRow[] }>,
      backtestApi.runs(50) as unknown as Promise<{ runs: BacktestRun[] }>,
    ])
    strategies.value = s.strategies || []
    runs.value = r.runs || []
    if (!strategyId.value && strategies.value.length) {
      strategyId.value = strategies.value[0].strategy_id
    }
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Failed to load backtests', 'error')
  }
}

async function pollJob() {
  try {
    const res = (await backtestApi.jobs(1)) as any
    const job = (res.jobs || [])[0]
    const wasActive = !!activeJob.value
    activeJob.value = job && (job.status === 'queued' || job.status === 'running') ? job : null
    if (wasActive && !activeJob.value) {
      await load()
      if (strategyRuns.value.length) await openRun(strategyRuns.value[0].run_id)
    }
  } catch {
    /* transient */
  }
}

async function startRun() {
  if (!strategyId.value) {
    addToast('Pick a strategy first', 'error')
    return
  }
  running.value = true
  try {
    await backtestApi.run({
      strategy_id: strategyId.value,
      start_date: startDate.value,
      end_date: endDate.value,
      initial_cash: initialCash.value,
    })
    addToast('Backtest queued', 'success')
    await pollJob()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not queue the backtest', 'error')
  } finally {
    running.value = false
  }
}

async function selectStrategy(id: string) {
  strategyId.value = id
  const latest = strategyRuns.value[0]
  if (latest) {
    await openRun(latest.run_id)
  } else {
    detail.value = null
    openRunId.value = ''
  }
}

async function openRun(runId: string) {
  openRunId.value = runId
  loadingRun.value = true
  try {
    const res: any = await backtestApi.get(runId)
    detail.value = res
    await nextTick()
    render(res)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not load the run', 'error')
  } finally {
    loadingRun.value = false
  }
}

function render(data: any) {
  if (!chartEl.value) return
  if (!chart || chart.getDom() !== chartEl.value) {
    chart?.dispose()
    chart = echarts.init(chartEl.value)
    observer?.disconnect()
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(chartEl.value)
  }
  const equity = data.equity || []
  const dates = equity.map((r: any) => String(r.trade_date).slice(0, 10))
  const values = equity.map((r: any) => Number(r.equity))
  const bench = equity.map((r: any) => Number(r.benchmark))
  const drawdown = equity.map((r: any) => Number(r.drawdown) * 100)

  chart.setOption(
    {
      animation: false,
      backgroundColor: 'transparent',
      grid: [
        { left: 62, right: 18, top: 24, height: '54%' },
        { left: 62, right: 18, top: '72%', height: '20%' },
      ],
      legend: { top: 0, left: 62, itemWidth: 14, itemHeight: 8, textStyle: { fontSize: 10, color: '#6b7280' } },
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#1a1a2e',
        borderWidth: 0,
        textStyle: { color: '#fff', fontSize: 11 },
        axisPointer: { type: 'cross' },
      },
      xAxis: [
        {
          type: 'category',
          data: dates,
          gridIndex: 0,
          axisLabel: { show: false },
          axisTick: { show: false },
          axisLine: { lineStyle: { color: '#e5e7eb' } },
        },
        {
          type: 'category',
          data: dates,
          gridIndex: 1,
          axisLabel: { fontSize: 9, color: '#6b7280' },
          axisTick: { show: false },
          axisLine: { lineStyle: { color: '#e5e7eb' } },
        },
      ],
      yAxis: [
        {
          type: 'value',
          gridIndex: 0,
          scale: true,
          axisLabel: { fontSize: 9, color: '#6b7280' },
          splitLine: { lineStyle: { color: '#f0f2f5' } },
        },
        {
          type: 'value',
          gridIndex: 1,
          axisLabel: { fontSize: 9, color: '#6b7280', formatter: '{value}%' },
          splitLine: { lineStyle: { color: '#f0f2f5' } },
        },
      ],
      series: [
        {
          name: 'Strategy',
          type: 'line',
          data: values,
          showSymbol: false,
          lineStyle: { width: 1.6, color: '#3b82f6' },
          itemStyle: { color: '#3b82f6' },
        },
        {
          name: 'Benchmark',
          type: 'line',
          data: bench,
          showSymbol: false,
          lineStyle: { width: 1.1, color: '#94a3b8', type: 'dashed' },
          itemStyle: { color: '#94a3b8' },
        },
        {
          name: 'Drawdown',
          type: 'line',
          data: drawdown,
          xAxisIndex: 1,
          yAxisIndex: 1,
          showSymbol: false,
          areaStyle: { color: 'rgba(220, 38, 38, 0.16)' },
          lineStyle: { width: 1, color: '#dc2626' },
          itemStyle: { color: '#dc2626' },
        },
      ],
    },
    true,
  )
  // The card may still be laying out when the chart is created.
  requestAnimationFrame(() => chart?.resize())
}

function pct(value: number | undefined) {
  return value === undefined || value === null || Number.isNaN(value) ? '—' : (value * 100).toFixed(2) + '%'
}
function num(value: number | undefined, digits = 2) {
  return value === undefined || value === null || Number.isNaN(value) ? '—' : value.toFixed(digits)
}
function money(value: number | undefined) {
  return value === undefined || value === null ? '—' : Math.round(value).toLocaleString()
}

function onResize() {
  chart?.resize()
}

watchEffect(() => {
  const byStrategy = runsByStrategy.value
  sidebar.publish({
    owner: OWNER,
    title: 'Strategies',
    active: strategyId.value,
    onSelect: (key: string) => { void selectStrategy(key) },
    items: strategies.value.map(row => {
      const list = byStrategy[row.strategy_id] || []
      const latest = list[0]
      const ret = latest?.metrics?.total_return
      return {
        key: row.strategy_id,
        label: row.strategy_name,
        hint: ret === undefined
          ? (list.length ? `${list.length} run${list.length === 1 ? '' : 's'}` : 'no runs')
          : (ret * 100).toFixed(1) + '%',
        tone: ret === undefined ? undefined : ret >= 0 ? 'pos' : 'neg',
        group: row.market,
      }
    }),
  })
})

onMounted(async () => {
  await load()
  if (strategyRuns.value.length) await openRun(strategyRuns.value[0].run_id)
  await pollJob()
  pollTimer = window.setInterval(pollJob, 3000)
  window.addEventListener('resize', onResize)
})

onUnmounted(() => {
  sidebar.clear(OWNER)
  if (pollTimer) window.clearInterval(pollTimer)
  window.removeEventListener('resize', onResize)
  observer?.disconnect()
  observer = null
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Backtest</h2>
        <span class="sub">Daily simulation · lot size, price limits and costs follow the strategy's market</span>
      </div>
    </div>

    <div v-if="strategy" class="card run-bar">
      <div class="strategy-line">
        <div class="strategy-text">
          <div class="strategy-name">{{ strategy.strategy_name }}</div>
          <div class="sub mono">{{ strategy.expression }}</div>
        </div>
        <div class="strategy-meta">
          <span class="badge blue">{{ strategy.market }}</span>
          <span class="badge gray">{{ strategy.universe }}</span>
          <span class="badge gray">{{ strategy.interval }}</span>
        </div>
      </div>
      <div class="run-fields">
        <div class="field">
          <label>Start</label>
          <input v-model="startDate" class="param-input" type="date" />
        </div>
        <div class="field">
          <label>End</label>
          <input v-model="endDate" class="param-input" type="date" />
        </div>
        <div class="field">
          <label>Initial cash</label>
          <input v-model.number="initialCash" class="param-input" type="number" step="100000" />
        </div>
        <button class="btn btn-primary btn-sm" :disabled="running || !!activeJob" @click="startRun">
          Run backtest
        </button>
      </div>
      <div v-if="activeJob" class="job-line">
        <span class="badge blue">{{ activeJob.status }}</span>
        <div class="ic-bar-bg"><div class="ic-bar" :style="{ width: activeJob.progress + '%', background: 'var(--primary)' }"></div></div>
        <span class="sub">{{ activeJob.progress }}% · {{ activeJob.current_factor || '—' }}</span>
      </div>
    </div>

    <div v-if="strategy" class="card" style="margin-bottom:12px">
      <div class="detail-head">
        <div>
          <h3>Runs</h3>
          <span class="sub">{{ strategyRuns.length }} record(s) · newest first</span>
        </div>
      </div>
      <div class="table-scroll">
      <table class="af">
        <thead>
          <tr>
            <th>Period</th><th>Status</th>
            <th class="num">Return</th><th class="num">Sharpe</th>
            <th class="num">Max DD</th><th class="num">Trades</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="run in strategyRuns"
            :key="run.run_id"
            class="row-click"
            :class="{ selected: run.run_id === openRunId }"
            @click="openRun(run.run_id)"
          >
            <td class="mono" :title="run.name">{{ run.start_date || '—' }} → {{ run.end_date || 'latest' }}</td>
            <td>
              <span class="badge" :class="run.status === 'completed' ? 'green' : run.status === 'failed' ? 'red' : 'amber'">
                {{ run.status }}
              </span>
            </td>
            <td class="num" :class="(run.metrics?.total_return ?? 0) >= 0 ? 'pos' : 'neg'">
              {{ run.metrics?.total_return === undefined ? '—' : pct(run.metrics.total_return) }}
            </td>
            <td class="num">{{ num(run.metrics?.sharpe) }}</td>
            <td class="num">{{ run.metrics?.max_drawdown === undefined ? '—' : pct(run.metrics.max_drawdown) }}</td>
            <td class="num">{{ run.metrics?.trade_count ?? '—' }}</td>
          </tr>
          <tr v-if="!strategyRuns.length">
            <td colspan="6" class="empty">No runs yet — start one above.</td>
          </tr>
        </tbody>
      </table>
      </div>
    </div>

    <div v-else class="card placeholder">
      <p>No strategy selected. Add one in the Strategies module, then come back to run it.</p>
    </div>

    <div v-if="detail" class="metric-grid">
      <div class="card stat-card" :class="metrics.total_return >= 0 ? 'stat-green' : 'stat-red'">
        <div class="stat-value">{{ pct(metrics.total_return) }}</div>
        <div class="stat-label">Total return</div>
      </div>
      <div class="card stat-card stat-blue">
        <div class="stat-value">{{ num(metrics.sharpe) }}</div>
        <div class="stat-label">Sharpe</div>
      </div>
      <div class="card stat-card stat-red">
        <div class="stat-value">{{ pct(metrics.max_drawdown) }}</div>
        <div class="stat-label">Max drawdown</div>
      </div>
      <div class="card stat-card stat-purple">
        <div class="stat-value">{{ pct(metrics.cagr) }}</div>
        <div class="stat-label">CAGR</div>
      </div>
      <div class="card stat-card stat-amber">
        <div class="stat-value">{{ num(metrics.win_rate) }}</div>
        <div class="stat-label">Win rate</div>
      </div>
      <div class="card stat-card">
        <div class="stat-value">{{ num(metrics.alpha) }}</div>
        <div class="stat-label">Alpha (annual)</div>
      </div>
      <div class="card stat-card">
        <div class="stat-value">{{ money(metrics.end_value) }}</div>
        <div class="stat-label">End value</div>
      </div>
      <div class="card stat-card">
        <div class="stat-value">{{ metrics.trade_count || 0 }}</div>
        <div class="stat-label">Trades</div>
      </div>
    </div>

    <div class="card" style="margin-bottom:12px">
      <div class="detail-head">
        <div>
          <h3>{{ detail?.run?.name || 'Equity curve' }}</h3>
          <span class="sub">
            {{ detail?.run?.start_date }} → {{ detail?.run?.end_date || 'latest' }} ·
            benchmark {{ pct(metrics.benchmark_return) }} · excess {{ pct(metrics.excess_return) }}
          </span>
        </div>
        <span class="badge" :class="detail?.run?.status === 'completed' ? 'green' : 'amber'">
          {{ detail?.run?.status }}
        </span>
      </div>
      <div v-if="loadingRun" class="placeholder"><p>Loading run…</p></div>
      <div v-show="!loadingRun" ref="chartEl" class="equity-chart"></div>
    </div>

    <div class="two-col">
      <div class="card">
        <h3>Trades</h3>
        <table class="af">
          <thead><tr><th>Date</th><th>Instrument</th><th>Side</th><th class="num">Shares</th><th class="num">Price</th><th>Status</th></tr></thead>
          <tbody>
            <tr v-for="(t, i) in (detail?.trades || []).slice(0, 60)" :key="i">
              <td class="mono">{{ String(t.trade_date).slice(0, 10) }}</td>
              <td class="mono">{{ t.symbol }}</td>
              <td><span class="badge" :class="t.side === 'buy' ? 'green' : 'red'">{{ t.side }}</span></td>
              <td class="num">{{ t.shares }}</td>
              <td class="num">{{ num(t.price) }}</td>
              <td>
                <span class="badge" :class="t.status === 'filled' ? 'blue' : 'gray'">{{ t.status }}</span>
                <span class="sub-label"> {{ t.reason }}</span>
              </td>
            </tr>
            <tr v-if="!(detail?.trades || []).length">
              <td colspan="6" class="empty">No trades.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.run-bar { padding: 12px; margin-bottom: 12px; }
.strategy-line {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}
.strategy-name { font-size: 14px; font-weight: 600; }
.strategy-text .mono { font-size: 11px; color: var(--text2); margin-top: 2px; }
.strategy-meta { display: flex; gap: 6px; }
table.af { min-width: 520px; }
.table-scroll { overflow-x: auto; }
tr.row-click { cursor: pointer; }
tr.row-click:hover { background: var(--hover, rgba(0,0,0,0.03)); }
tr.row-click.selected { background: var(--selected, rgba(59,130,246,0.08)); }
tr.row-click.selected td { font-weight: 600; }
.run-fields { display: flex; gap: 10px; align-items: flex-end; flex-wrap: wrap; }
.field { min-width: 130px; }
.field label { display: block; font-size: 10px; color: var(--text2); margin-bottom: 2px; }
.param-input {
  width: 100%;
  padding: 4px 6px;
  border: 1px solid var(--border);
  border-radius: 5px;
  font-size: 12px;
  color: var(--text);
  outline: none;
}
.select-sm.wide { width: 100%; }
.job-line { display: flex; align-items: center; gap: 8px; margin-top: 10px; }
.metric-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}
.equity-chart { width: 100%; height: 380px; }
.two-col { display: grid; grid-template-columns: 1fr; gap: 12px; }
.pos { color: var(--green); }
.neg { color: var(--red); }
.sub-label { font-size: 10px; color: var(--text2); }
</style>
