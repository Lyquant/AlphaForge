<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AsyncState from '../AsyncState.vue'
import { t } from '../../i18n'
import { factorsApi } from '../../services/factors'

const props = defineProps<{
  market: string
  universe: string
  interval: string
}>()

const route = useRoute()
const router = useRouter()

const runs = ref<any[]>([])
const total = ref(0)
const loading = ref(false)
const error = ref('')
const factors = ref<any[]>([])
const factorsLoading = ref(false)
const factorsError = ref('')
const showGuide = ref(false)

const selectedKey = computed(() => String(route.query.run || ''))
const selected = computed(() => runs.value.find(r => r.run_key === selectedKey.value) || null)

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res: any = await factorsApi.miningRuns({
      market: props.market,
      universe: props.universe,
      interval: props.interval,
      limit: 100,
    })
    runs.value = res.runs || []
    total.value = res.total || 0
    if (selectedKey.value) await loadFactors(selectedKey.value)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not load mining runs')
  } finally {
    loading.value = false
  }
}

async function loadFactors(runKey: string) {
  const run = runs.value.find(r => r.run_key === runKey)
  if (!run) {
    factors.value = []
    return
  }
  factorsLoading.value = true
  factorsError.value = ''
  try {
    const params: Record<string, any> = {
      market: props.market,
      universe: props.universe,
      limit: 200,
      sort_by: 'ic_mean',
      sort_dir: 'desc',
    }
    if (run.batch_id) params.batch_id = run.batch_id
    else params.source = run.source
    const res: any = await factorsApi.list(params)
    factors.value = res.factors || []
  } catch (e: any) {
    factorsError.value = e?.response?.data?.detail || t('Could not load the mining candidates')
  } finally {
    factorsLoading.value = false
  }
}

function openRun(run: any) {
  void router.replace({ query: { ...route.query, view: 'mining', run: run.run_key } })
}

function closeRun() {
  const query = { ...route.query }
  delete query.run
  void router.replace({ query })
}

function openFactor(name: string) {
  void router.push({
    path: '/factors',
    query: { factor: name, market: props.market, universe: props.universe, interval: props.interval },
  })
}

function fmtPct(value: number | null | undefined) {
  return value == null ? '—' : `${(Number(value) * 100).toFixed(2)}%`
}
function fmtNum(value: number | null | undefined) {
  return value == null ? '—' : Number(value).toFixed(2)
}
function fmtDate(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value).slice(0, 16) : date.toLocaleString()
}

watch(() => route.query.run, async (key) => {
  if (key) await loadFactors(String(key))
  else factors.value = []
})
watch([() => props.market, () => props.universe, () => props.interval], () => { void load() })
onMounted(load)
</script>

<template>
  <div>
    <div v-if="selected" class="card">
      <div class="detail-head">
        <div>
          <button class="back-link" @click="closeRun">{{ t('← Back to mining runs') }}</button>
          <h3 class="mono">{{ selected.batch_id || selected.source }}</h3>
          <span class="sub">
            {{ selected.source || '—' }}
            <template v-if="selected.mined_by"> · {{ selected.mined_by }}</template>
            · {{ t('{n} factors', { n: selected.factor_count }) }}
          </span>
        </div>
        <div class="row-actions">
          <button class="btn btn-sm" :disabled="factorsLoading" @click="loadFactors(selected.run_key)">
            {{ t('Refresh') }}
          </button>
        </div>
      </div>

      <div class="stat-row mining-stats">
        <div class="stat-card"><div class="stat-value">{{ selected.factor_count }}</div><div class="stat-label">{{ t('Factors') }}</div></div>
        <div class="stat-card"><div class="stat-value">{{ selected.computed_count }}</div><div class="stat-label">{{ t('With IC') }}</div></div>
        <div class="stat-card"><div class="stat-value" :class="(selected.mean_ic ?? 0) >= 0 ? 'pos' : 'neg'">{{ fmtPct(selected.mean_ic) }}</div><div class="stat-label">{{ t('Mean IC') }}</div></div>
        <div class="stat-card"><div class="stat-value" :class="(selected.best_ic ?? 0) >= 0 ? 'pos' : 'neg'">{{ fmtPct(selected.best_ic) }}</div><div class="stat-label">{{ t('Best IC') }}</div></div>
        <div class="stat-card"><div class="stat-value">{{ fmtNum(selected.mean_ic_ir) }}</div><div class="stat-label">{{ t('ICIR') }}</div></div>
      </div>

      <AsyncState
        :loading="factorsLoading"
        :error="factorsError"
        :empty="!factorsLoading && !factors.length"
        :empty-text="t('No candidates in this run yet.')"
        :retry="() => loadFactors(selected!.run_key)"
      >
        <div class="table-scroll">
          <table class="af">
            <thead>
              <tr>
                <th>{{ t('Factor') }}</th>
                <th class="num">{{ t('IC Mean') }}</th>
                <th class="num">{{ t('ICIR') }}</th>
                <th class="num">{{ t('Pos Ratio') }}</th>
                <th class="num">{{ t('Days') }}</th>
                <th>{{ t('Status') }}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in factors" :key="row.factor" class="row-click" @click="openFactor(row.factor)">
                <td>
                  <div class="mono">{{ row.factor }}</div>
                  <div class="sub">{{ row.category || '—' }}</div>
                </td>
                <td class="num" :class="(row.ic_mean ?? 0) >= 0 ? 'pos' : 'neg'">{{ fmtPct(row.ic_mean) }}</td>
                <td class="num">{{ fmtNum(row.ic_ir) }}</td>
                <td class="num">{{ fmtPct(row.ic_positive_ratio) }}</td>
                <td class="num">{{ row.date_count ?? '—' }}</td>
                <td><span class="badge" :class="row.status === 'active' ? 'green' : 'gray'">{{ t(row.status) }}</span></td>
                <td class="row-actions"><button class="btn btn-xs" @click.stop="openFactor(row.factor)">{{ t('Open') }}</button></td>
              </tr>
            </tbody>
          </table>
        </div>
      </AsyncState>
    </div>

    <div v-else class="card">
      <div class="detail-head">
        <span class="sub">{{ t('Factor batches pushed by Qlib, AlphaGPT, AlphaGen and other miners') }}</span>
        <div class="row-actions">
          <button class="btn btn-sm" @click="showGuide = !showGuide">{{ t('How to submit') }}</button>
          <button class="btn btn-sm" :disabled="loading" @click="load">{{ t('Refresh') }}</button>
        </div>
      </div>

      <div v-if="showGuide" class="guide">
        <p>{{ t('AlphaForge does not run the search loop; miners push their candidates through the ingest API.') }}</p>
        <pre class="mono">POST /api/factor/batch
{
  "batch_id": "alpha158-2026-11",
  "source": "alpha158",
  "factors": [{"factor_name": "my_factor", "expression": "Mean($close, 20)/$close", "mined_by": "alpha158"}]
}

PUT /api/factor/my_factor/ic
{"market": "cn_a", "universe": "csi300", "ic_mean": 0.021, "ic_series": [...]}</pre>
      </div>

      <AsyncState
        :loading="loading"
        :error="error"
        :empty="!loading && !runs.length"
        :empty-text="t('No mining runs yet. Push a batch with POST /api/factor/batch.')"
        :retry="load"
      >
        <div class="table-scroll">
          <table class="af">
            <thead>
              <tr>
                <th>{{ t('Run / batch') }}</th>
                <th>{{ t('Source') }}</th>
                <th>{{ t('Miner') }}</th>
                <th class="num">{{ t('Factors') }}</th>
                <th class="num">{{ t('With IC') }}</th>
                <th class="num">{{ t('Mean IC') }}</th>
                <th class="num">{{ t('Best IC') }}</th>
                <th class="num">{{ t('ICIR') }}</th>
                <th>{{ t('Last activity') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="run in runs" :key="run.run_key" class="row-click" @click="openRun(run)">
                <td class="mono">{{ run.batch_id || run.source }}</td>
                <td>{{ run.source || '—' }}</td>
                <td>{{ run.mined_by || '—' }}</td>
                <td class="num">{{ run.factor_count }}</td>
                <td class="num">{{ run.computed_count }}</td>
                <td class="num" :class="(run.mean_ic ?? 0) >= 0 ? 'pos' : 'neg'">{{ fmtPct(run.mean_ic) }}</td>
                <td class="num" :class="(run.best_ic ?? 0) >= 0 ? 'pos' : 'neg'">{{ fmtPct(run.best_ic) }}</td>
                <td class="num">{{ fmtNum(run.mean_ic_ir) }}</td>
                <td class="mono">{{ fmtDate(run.last_at) }}</td>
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
.mining-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px; margin: 10px 0 12px; }
.mining-stats .stat-card { padding: 10px 12px; }
.guide { margin: 8px 0 12px; padding: 10px 12px; background: var(--hover); border-radius: 6px; font-size: 12px; }
.guide pre { margin: 8px 0 0; white-space: pre-wrap; font-size: 11px; }
</style>
