<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import HomeChart from '../home/HomeChart.vue'
import { t } from '../../i18n'
import { factorsApi } from '../../services/factors'
import { factorPoolsApi } from '../../services/factorPools'
import { useToast } from '../../stores/toast'
import type {
  CompareResult,
  CorrelationMatrix,
  OrthogonalizeResult,
  SignificanceRow,
} from '../../types'

const props = defineProps<{ market: string; universe: string; interval: string }>()

const router = useRouter()
const { addToast } = useToast()

const available = ref<{ factor: string; category: string }[]>([])
const selected = ref<string[]>([])
const search = ref('')
const loading = ref(false)
const error = ref('')
const result = ref<CompareResult | null>(null)

const orthoMethod = ref<'sequential' | 'symmetric'>('sequential')
const orthoLoading = ref(false)
const orthoResult = ref<OrthogonalizeResult | null>(null)
const poolCreating = ref(false)

const significance = ref<SignificanceRow[]>([])
const significanceTotal = ref(0)
const significantCount = ref(0)

const MAX_SELECTED = 10

const filtered = computed(() => {
  const query = search.value.trim().toLowerCase()
  return available.value
    .filter((row) => !query
      || row.factor.toLowerCase().includes(query)
      || (row.category || '').toLowerCase().includes(query))
    .slice(0, 100)
})

const selectedRows = computed(() =>
  selected.value.map((name) => available.value.find((row) => row.factor === name) || {
    factor: name,
    category: '',
  }),
)

async function loadFactors() {
  try {
    const res = (await factorsApi.list({
      limit: 500,
      market: props.market,
      universe: props.universe,
      interval: props.interval,
      sort_by: 'factor_name',
      sort_dir: 'asc',
    })) as unknown as { factors?: Array<{ factor: string; category: string }> }
    available.value = (res.factors || []).map((row) => ({
      factor: row.factor,
      category: row.category || '',
    }))
    const known = new Set(available.value.map((row) => row.factor))
    selected.value = selected.value.filter((name) => known.has(name))
  } catch {
    available.value = []
  }
}

async function loadSignificance() {
  try {
    const res = (await factorsApi.significance({
      market: props.market,
      universe: props.universe,
      interval: props.interval,
      limit: 50,
    })) as unknown as {
      factors?: SignificanceRow[]
      total?: number
      significant?: number
    }
    significance.value = res.factors || []
    significanceTotal.value = Number(res.total || 0)
    significantCount.value = Number(res.significant || 0)
  } catch {
    significance.value = []
  }
}

function toggle(name: string) {
  orthoResult.value = null
  if (selected.value.includes(name)) {
    selected.value = selected.value.filter((item) => item !== name)
    return
  }
  if (selected.value.length >= MAX_SELECTED) return
  selected.value = [...selected.value, name]
}

function clearSelection() {
  selected.value = []
  result.value = null
  orthoResult.value = null
  error.value = ''
}

async function runCompare() {
  if (selected.value.length < 2) return
  loading.value = true
  error.value = ''
  try {
    result.value = (await factorsApi.compare({
      factor_names: selected.value,
      market: props.market,
      universe: props.universe,
      interval: props.interval,
    })) as unknown as CompareResult
  } catch (e: unknown) {
    result.value = null
    error.value = (e as any)?.response?.data?.detail || t('Comparison failed')
  } finally {
    loading.value = false
  }
}

const chart = computed(() => {
  const data = result.value
  if (!data || !data.factors.length) return null
  const dates = [...new Set(data.factors.flatMap((row) => row.ic_series.map((point) => point.date)))].sort()
  const series = data.factors.map((row) => {
    const byDate = new Map(row.ic_series.map((point) => [point.date, point.ic]))
    return {
      name: row.factor_name,
      type: 'line',
      showSymbol: false,
      data: dates.map((date) => byDate.get(date) ?? null),
      lineStyle: { width: 1.4 },
    }
  })
  return {
    animation: false,
    grid: { left: 48, right: 16, top: 30, bottom: 28 },
    tooltip: { trigger: 'axis' },
    legend: { top: 0, textStyle: { fontSize: 10 } },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 9, hideOverlap: true } },
    yAxis: { type: 'value', axisLabel: { fontSize: 9 } },
    series,
  }
})

function heatmapOptions(correlation: CorrelationMatrix | null | undefined) {
  if (!correlation) return null
  const names = correlation.factor_names
  const cells: Array<[number, number, number | null]> = []
  correlation.matrix.forEach((row, y) => row.forEach((value, x) => cells.push([x, y, value])))
  return {
    animation: false,
    grid: { left: 110, right: 20, top: 16, bottom: 64 },
    tooltip: { position: 'top' },
    xAxis: { type: 'category', data: names, axisLabel: { fontSize: 9, rotate: 25 } },
    yAxis: { type: 'category', data: names, axisLabel: { fontSize: 9 } },
    visualMap: {
      min: -1,
      max: 1,
      calculable: true,
      orient: 'horizontal',
      left: 'center',
      bottom: 0,
      textStyle: { fontSize: 9 },
      inRange: { color: ['#2563eb', '#f8fafc', '#dc2626'] },
    },
    series: [{
      type: 'heatmap',
      data: cells,
      label: {
        show: true,
        fontSize: 9,
        formatter: (point: any) => (point.value[2] == null ? '—' : Number(point.value[2]).toFixed(2)),
      },
    }],
  }
}

const heatmap = computed(() => heatmapOptions(result.value?.correlation))
const orthoHeatmap = computed(() => heatmapOptions(orthoResult.value?.correlation_after))

async function runOrthogonalize() {
  if (selected.value.length < 2) return
  orthoLoading.value = true
  error.value = ''
  try {
    orthoResult.value = (await factorsApi.orthogonalize({
      factor_names: selected.value,
      market: props.market,
      universe: props.universe,
      interval: props.interval,
      method: orthoMethod.value,
    })) as unknown as OrthogonalizeResult
  } catch (e: unknown) {
    orthoResult.value = null
    error.value = (e as any)?.response?.data?.detail || t('Orthogonalization failed')
  } finally {
    orthoLoading.value = false
  }
}

async function createPool(
  transform: 'none' | 'orthogonalize_sequential' | 'orthogonalize_symmetric' = 'none',
) {
  if (selected.value.length < 2 || poolCreating.value) return
  const name = window.prompt(
    t('Name the factor pool:'),
    `${props.market}_${props.universe}_${props.interval}`,
  )
  if (!name || !name.trim()) return
  poolCreating.value = true
  try {
    const res = (await factorPoolsApi.create({
      name: name.trim(),
      description: t('Created from factor comparison'),
      market: props.market,
      universe: props.universe,
      interval: props.interval,
      weighting: 'equal',
      normalization: 'cs_zscore',
      transform,
      members: selected.value.map((factor) => ({
        factor_name: factor,
        weight: 1,
        direction: 'higher_is_long',
      })),
    })) as unknown as { pool?: { pool_id?: string } }
    addToast(t('Factor pool created'), 'success')
    const poolId = res.pool?.pool_id
    if (poolId) {
      void router.push({ path: '/factors', query: { view: 'pools', pool: poolId } })
    }
  } catch (e: unknown) {
    addToast((e as any)?.response?.data?.detail || t('Could not create the factor pool'), 'error')
  } finally {
    poolCreating.value = false
  }
}

function fmtNum(value: number | null | undefined, digits = 2) {
  return value == null || Number.isNaN(Number(value)) ? '—' : Number(value).toFixed(digits)
}
function fmtPct(value: number | null | undefined, digits = 1) {
  return value == null || Number.isNaN(Number(value)) ? '—' : `${(Number(value) * 100).toFixed(digits)}%`
}
function qClass(value: number | null | undefined) {
  if (value == null) return ''
  return value <= 0.05 ? 'pos' : value <= 0.1 ? 'warn' : ''
}

onMounted(() => {
  void loadFactors()
  void loadSignificance()
})

watch(() => [props.market, props.universe, props.interval], () => {
  result.value = null
  orthoResult.value = null
  void loadFactors()
  void loadSignificance()
})
</script>

<template>
  <div class="factor-compare">
    <div class="card compare-pick">
      <div class="compare-head">
        <div>
          <h3>{{ t('Compare factors') }}</h3>
          <span class="sub">{{ t('Pick 2–{n} factors, then compare their IC and redundancy.', { n: MAX_SELECTED }) }}</span>
        </div>
        <div class="row-actions">
          <button class="btn btn-xs" :disabled="loading" @click="clearSelection">{{ t('Clear') }}</button>
          <button class="btn btn-xs" :disabled="poolCreating || selected.length < 2" @click="createPool()">
            {{ t('Create pool') }}
          </button>
          <select v-model="orthoMethod" class="select-sm" :disabled="orthoLoading">
            <option value="sequential">{{ t('Sequential') }}</option>
            <option value="symmetric">{{ t('Symmetric') }}</option>
          </select>
          <button class="btn btn-xs" :disabled="orthoLoading || selected.length < 2" @click="runOrthogonalize">
            {{ orthoLoading ? t('Orthogonalizing…') : t('Orthogonalize') }}
          </button>
          <button class="btn btn-xs btn-primary" :disabled="loading || selected.length < 2" @click="runCompare">
            {{ loading ? t('Comparing…') : t('Compare') }}
          </button>
        </div>
      </div>

      <div class="compare-body">
        <div class="compare-list">
          <input v-model="search" class="param-input wide" :placeholder="t('Search factors')" />
          <div class="pick-rows">
            <button
              v-for="row in filtered"
              :key="row.factor"
              class="pick-row"
              :class="{ on: selected.includes(row.factor) }"
              @click="toggle(row.factor)"
            >
              <span class="pick-name">{{ row.factor }}</span>
              <span class="pick-cat">{{ row.category || '—' }}</span>
            </button>
            <div v-if="!filtered.length" class="sub">{{ t('No factors match.') }}</div>
          </div>
        </div>
        <div class="compare-selected">
          <span class="sub-label">{{ t('Selected ({n})', { n: selected.length }) }}</span>
          <div class="chips">
            <button v-for="row in selectedRows" :key="row.factor" class="chip" @click="toggle(row.factor)">
              {{ row.factor }} ×
            </button>
            <span v-if="!selected.length" class="sub">{{ t('Nothing selected yet.') }}</span>
          </div>
        </div>
      </div>
    </div>

    <div v-if="error" class="card err">{{ error }}</div>

    <template v-if="result">
      <div class="card">
        <div class="compare-head">
          <h3>{{ t('Comparison') }}</h3>
          <span class="sub">{{ result.market }} · {{ result.universe }} · {{ result.interval }}</span>
        </div>
        <div class="table-scroll">
          <table class="af">
            <thead>
              <tr>
                <th>{{ t('Factor') }}</th>
                <th>{{ t('Category') }}</th>
                <th class="num">IC</th>
                <th class="num">ICIR</th>
                <th class="num">+IC</th>
                <th class="num">t</th>
                <th class="num">p</th>
                <th class="num">q (BH)</th>
                <th class="num">{{ t('Dates') }}</th>
                <th class="num">v</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in result.factors" :key="row.factor_name">
                <td class="mono">{{ row.factor_name }}</td>
                <td>{{ row.category || '—' }}</td>
                <td class="num" :class="(row.ic_mean ?? 0) >= 0 ? 'pos' : 'neg'">{{ fmtNum(row.ic_mean, 4) }}</td>
                <td class="num">{{ fmtNum(row.ic_ir, 2) }}</td>
                <td class="num">{{ fmtPct(row.ic_positive_ratio) }}</td>
                <td class="num">{{ fmtNum(row.t_stat, 2) }}</td>
                <td class="num">{{ fmtNum(row.p_value, 4) }}</td>
                <td class="num" :class="qClass(row.q_value)">{{ fmtNum(row.q_value, 4) }}</td>
                <td class="num">{{ row.date_count }}</td>
                <td class="num mono">v{{ row.version }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="sub">{{ t('q is Benjamini–Hochberg across the selected factors.') }}</div>
      </div>

      <div class="grid grid-2">
        <div class="card">
          <h3>{{ t('IC over time') }}</h3>
          <HomeChart v-if="chart" :options="chart" height="280px" />
          <div v-else class="placeholder"><p>{{ t('No stored IC series.') }}</p></div>
        </div>
        <div class="card">
          <h3>{{ t('IC correlation') }}</h3>
          <HomeChart v-if="heatmap" :options="heatmap" height="320px" />
          <div v-else class="placeholder"><p>{{ t('No correlation data.') }}</p></div>
        </div>
      </div>
    </template>

    <div v-if="orthoResult" class="card">
      <div class="compare-head">
        <div>
          <h3>{{ t('Orthogonalized factors') }}</h3>
          <span class="sub">
            {{ t(orthoResult.method === 'sequential' ? 'Sequential' : 'Symmetric') }}
            · {{ orthoResult.dates }} {{ t('periods') }} · {{ t('order') }}: {{ orthoResult.order.join(' → ') }}
          </span>
        </div>
        <div class="row-actions">
          <button
            class="btn btn-sm btn-primary"
            :disabled="poolCreating"
            @click="createPool(orthoResult.method === 'sequential' ? 'orthogonalize_sequential' : 'orthogonalize_symmetric')"
          >
            {{ t('Create orthogonalized pool') }}
          </button>
        </div>
      </div>
      <div class="table-scroll">
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Factor') }}</th>
              <th class="num">{{ t('Raw IC') }}</th>
              <th class="num">{{ t('Raw ICIR') }}</th>
              <th class="num">{{ t('Orthogonalized IC') }}</th>
              <th class="num">{{ t('Orthogonalized ICIR') }}</th>
              <th class="num">Δ IC</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in orthoResult.factors" :key="row.factor_name">
              <td class="mono">{{ row.factor_name }}</td>
              <td class="num">{{ fmtNum(row.raw.ic_mean, 4) }}</td>
              <td class="num">{{ fmtNum(row.raw.ic_ir, 2) }}</td>
              <td class="num">{{ fmtNum(row.orthogonalized.ic_mean, 4) }}</td>
              <td class="num">{{ fmtNum(row.orthogonalized.ic_ir, 2) }}</td>
              <td class="num" :class="((row.orthogonalized.ic_mean ?? 0) - (row.raw.ic_mean ?? 0)) >= 0 ? 'pos' : 'neg'">
                {{ fmtNum((row.orthogonalized.ic_mean ?? 0) - (row.raw.ic_mean ?? 0), 4) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="sub">{{ t('Correlation after orthogonalization') }}</div>
      <HomeChart v-if="orthoHeatmap" :options="orthoHeatmap" height="320px" />
    </div>

    <div class="card">
      <div class="compare-head">
        <div>
          <h3>{{ t('Library significance') }}</h3>
          <span class="sub">
            {{ t('{sig} of {total} factors pass q ≤ 0.05', { sig: significantCount, total: significanceTotal }) }}
          </span>
        </div>
      </div>
      <div v-if="significance.length" class="table-scroll">
        <table class="af">
          <thead>
            <tr><th>{{ t('Factor') }}</th><th class="num">IC</th><th class="num">t</th><th class="num">p</th><th class="num">q</th><th>{{ t('Category') }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in significance" :key="row.factor_name">
              <td class="mono">{{ row.factor_name }}</td>
              <td class="num" :class="row.ic_mean >= 0 ? 'pos' : 'neg'">{{ fmtNum(row.ic_mean, 4) }}</td>
              <td class="num">{{ fmtNum(row.t_stat, 2) }}</td>
              <td class="num">{{ fmtNum(row.p_value, 4) }}</td>
              <td class="num" :class="qClass(row.q_value)">{{ fmtNum(row.q_value, 4) }}</td>
              <td>{{ row.category || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else class="sub">{{ t('No IC metrics for this scope yet.') }}</div>
    </div>
  </div>
</template>

<style scoped>
.factor-compare { display: flex; flex-direction: column; gap: 12px; }
.compare-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.compare-head h3 { margin: 0 0 2px; }
.compare-body { display: grid; grid-template-columns: minmax(220px, 320px) minmax(0, 1fr); gap: 14px; margin-top: 10px; }
.compare-list { display: flex; flex-direction: column; gap: 6px; }
.pick-rows { display: flex; flex-direction: column; gap: 2px; max-height: 240px; overflow: auto; border: 1px solid var(--border); border-radius: 6px; padding: 4px; }
.pick-row { display: flex; align-items: center; gap: 8px; border: 0; background: transparent; color: var(--text); text-align: left; padding: 4px 6px; border-radius: 4px; cursor: pointer; font-size: 11px; }
.pick-row:hover { background: var(--hover); }
.pick-row.on { background: var(--hover); color: var(--primary); }
.pick-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pick-cat { font-size: 9px; color: var(--text2); }
.compare-selected { display: flex; flex-direction: column; gap: 6px; }
.chips { display: flex; flex-wrap: wrap; gap: 4px; }
.chip { border: 1px solid var(--primary); background: transparent; color: var(--primary); border-radius: 99px; padding: 1px 8px; font-size: 10px; cursor: pointer; }
.sub-label { font-size: 9px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text2); }
.err { color: var(--red); }
.warn { color: #b45309; }
@media (max-width: 900px) { .compare-body { grid-template-columns: 1fr; } }
</style>
