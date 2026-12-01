<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import HomeChart from '../home/HomeChart.vue'
import { t } from '../../i18n'
import { factorPoolsApi } from '../../services/factorPools'
import { useToast } from '../../stores/toast'
import type { FactorPool, PoolEvaluation, PoolOptimization } from '../../services/factorPools'

const props = defineProps<{
  pool: FactorPool
  evaluation: PoolEvaluation | null
  loading: boolean
}>()

const emit = defineEmits<{
  edit: [pool: FactorPool]
  delete: [pool: FactorPool]
  restore: [version: number]
  'create-strategy': []
  refresh: []
}>()

const { addToast } = useToast()
const optimizeOpen = ref(false)
const optimizeMethod = ref<'max_icir' | 'risk_parity'>('max_icir')
const optimizeLoading = ref(false)
const optimization = ref<PoolOptimization | null>(null)
watch(optimizeMethod, () => {
  optimization.value = null
})

async function runOptimize(apply: boolean) {
  if (optimizeLoading.value) return
  optimizeLoading.value = true
  try {
    optimization.value = (await factorPoolsApi.optimize(props.pool.pool_id, {
      method: optimizeMethod.value,
      apply,
    })) as unknown as PoolOptimization
    if (apply) {
      addToast(t('Weights applied as a new pool version'), 'success')
      emit('refresh')
    }
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Weight optimization failed'), 'error')
  } finally {
    optimizeLoading.value = false
  }
}

const metrics = computed<Record<string, number>>(() => props.evaluation?.metrics || {})
const memberRows = computed(() => {
  const evaluated = new Map(
    (props.evaluation?.components || []).map((item: any) => [item.factor_name, item]),
  )
  const members = props.pool.members?.length
    ? props.pool.members
    : [...evaluated.values()].map((item: any) => ({
        factor_name: item.factor_name,
        weight: item.weight,
        direction: item.direction,
      }))
  return members.map((member: any) => {
    const result: any = evaluated.get(member.factor_name)
    return {
      factor_name: member.factor_name,
      weight: result?.weight ?? member.weight ?? 0,
      direction: result?.direction ?? member.direction ?? 'higher_is_long',
      ic_mean: result?.ic_mean ?? null,
      ic_ir: result?.ic_ir ?? null,
      evaluated: Boolean(result),
    }
  })
})

function pct(value: number | null | undefined) {
  return value == null || Number.isNaN(value) ? '—' : `${(Number(value) * 100).toFixed(2)}%`
}
function num(value: number | null | undefined, digits = 2) {
  return value == null || Number.isNaN(value) ? '—' : Number(value).toFixed(digits)
}

const chart = computed(() => {
  const series = props.evaluation?.series || []
  if (series.length < 2) return null
  return {
    animation: false,
    grid: { left: 40, right: 14, top: 18, bottom: 26 },
    tooltip: { trigger: 'axis' },
    legend: { top: 0, textStyle: { fontSize: 10 } },
    xAxis: {
      type: 'category',
      data: series.map((point) => point.date),
      axisLabel: { fontSize: 10 },
    },
    yAxis: {
      type: 'value',
      axisLabel: { fontSize: 10 },
      splitLine: { lineStyle: { color: 'rgba(148,163,184,0.16)' } },
    },
    series: [
      {
        name: 'IC',
        type: 'line',
        data: series.map((point) => point.ic),
        showSymbol: false,
        smooth: true,
        itemStyle: { color: '#3b82f6' },
      },
      {
        name: 'RankIC',
        type: 'line',
        data: series.map((point) => point.rank_ic),
        showSymbol: false,
        smooth: true,
        itemStyle: { color: '#f59e0b' },
      },
    ],
  }
})
</script>

<template>
  <div>
    <div class="detail-head">
      <div>
        <h3>{{ pool.name }}</h3>
        <span class="sub">
          {{ pool.market }} · {{ pool.universe }} · {{ pool.interval }}
          · v{{ pool.current_version }} · {{ t('{n} members', { n: pool.members?.length || 0 }) }}
          <template v-if="pool.transform && pool.transform !== 'none'"> · {{ t(pool.transform) }}</template>
        </span>
      </div>
      <div class="row-actions">
        <button class="btn btn-sm btn-primary" @click="emit('create-strategy')">
          {{ t('Create strategy') }}
        </button>
        <button class="btn btn-sm" @click="optimizeOpen = !optimizeOpen">
          {{ t('Optimize weights') }}
        </button>
        <button class="btn btn-sm" @click="emit('edit', pool)">{{ t('Edit') }}</button>
        <button class="btn btn-sm btn-danger" @click="emit('delete', pool)">{{ t('Delete') }}</button>
      </div>
    </div>

    <div class="stat-row pool-stats">
      <div class="stat-card">
        <div class="stat-label">{{ t('Combined IC') }}</div>
        <div class="stat-value" :class="(metrics.ic_mean ?? 0) >= 0 ? 'pos' : 'neg'">
          {{ num(metrics.ic_mean, 4) }}
        </div>
      </div>
      <div class="stat-card">
        <div class="stat-label">{{ t('ICIR') }}</div>
        <div class="stat-value">{{ num(metrics.ic_ir) }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">{{ t('Positive ratio') }}</div>
        <div class="stat-value">{{ pct(metrics.ic_positive_ratio) }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">{{ t('Coverage') }}</div>
        <div class="stat-value">{{ pct(evaluation?.coverage) }}</div>
      </div>
    </div>

    <div v-if="optimizeOpen" class="card">
      <div class="detail-head">
        <div>
          <h3>{{ t('Optimize weights') }}</h3>
          <span class="sub">{{ t('Weights from the stored IC history of this pool scope.') }}</span>
        </div>
        <div class="row-actions">
          <select v-model="optimizeMethod" class="select-sm" :disabled="optimizeLoading">
            <option value="max_icir">{{ t('Max ICIR') }}</option>
            <option value="risk_parity">{{ t('Risk parity (inverse volatility)') }}</option>
          </select>
          <button class="btn btn-sm" :disabled="optimizeLoading" @click="runOptimize(false)">
            {{ t('Preview') }}
          </button>
          <button
            class="btn btn-sm btn-primary"
            :disabled="optimizeLoading || !optimization"
            @click="runOptimize(true)"
          >
            {{ optimizeLoading ? t('Optimizing…') : t('Apply weights') }}
          </button>
        </div>
      </div>
      <div v-if="optimization" class="table-scroll">
        <table class="af">
          <thead>
            <tr><th>{{ t('Factor') }}</th><th>{{ t('Direction') }}</th><th class="num">{{ t('Weight') }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="member in optimization.members" :key="member.factor_name">
              <td class="mono">{{ member.factor_name }}</td>
              <td>{{ t(member.direction === 'lower_is_long' ? 'lower is long' : 'higher is long') }}</td>
              <td class="num">{{ (member.weight * 100).toFixed(1) }}%</td>
            </tr>
          </tbody>
        </table>
        <div class="sub">
          {{ t('{n} IC dates · {method}', { n: optimization.sample_dates, method: t(optimization.method) }) }}
        </div>
      </div>
      <div v-else class="sub">{{ t('Press Preview to see suggested weights.') }}</div>
    </div>

    <div class="card">
      <div class="detail-head">
        <h3>{{ t('Combined IC over time') }}</h3>
        <span class="sub">{{ t('forward {n}d', { n: evaluation?.forward_period ?? 1 }) }}</span>
      </div>
      <div v-if="loading" class="placeholder"><p>{{ t('Evaluating the pool…') }}</p></div>
      <HomeChart v-else-if="chart" :options="chart" height="280px" />
      <div v-else class="placeholder"><p>{{ t('No IC series yet.') }}</p></div>
    </div>

    <div class="card">
      <div class="detail-head">
        <h3>{{ t('Members') }}</h3>
      </div>
      <div class="table-scroll">
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Factor') }}</th>
              <th class="num">{{ t('Weight') }}</th>
              <th>{{ t('Direction') }}</th>
              <th class="num">{{ t('IC Mean') }}</th>
              <th class="num">{{ t('ICIR') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="member in memberRows" :key="member.factor_name">
              <td class="mono">
                <router-link :to="{ path: '/factors', query: { factor: member.factor_name, market: pool.market, universe: pool.universe, interval: pool.interval } }">
                  {{ member.factor_name }}
                </router-link>
              </td>
              <td class="num">{{ (member.weight * 100).toFixed(1) }}%</td>
              <td>{{ t(member.direction === 'lower_is_long' ? 'lower is long' : 'higher is long') }}</td>
              <td class="num" :class="(member.ic_mean ?? 0) >= 0 ? 'pos' : 'neg'">
                {{ member.evaluated ? num(member.ic_mean, 4) : '—' }}
              </td>
              <td class="num">{{ member.evaluated ? num(member.ic_ir, 4) : '—' }}</td>
            </tr>
            <tr v-if="!memberRows.length">
              <td colspan="5" class="empty">{{ t('No members.') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="detail-head">
        <h3>{{ t('Versions') }}</h3>
      </div>
      <div class="table-scroll">
        <table class="af">
          <thead>
            <tr><th>{{ t('Version') }}</th><th>{{ t('Note') }}</th><th>{{ t('Created') }}</th><th></th></tr>
          </thead>
          <tbody>
            <tr v-for="version in pool.versions || []" :key="version.version">
              <td class="mono">v{{ version.version }}</td>
              <td>{{ version.note || '—' }}</td>
              <td class="mono">{{ version.created_at }}</td>
              <td>
                <button class="btn btn-xs" @click="emit('restore', version.version)">
                  {{ t('Restore') }}
                </button>
              </td>
            </tr>
            <tr v-if="!(pool.versions || []).length">
              <td colspan="4" class="empty">{{ t('No versions yet.') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pool-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 10px; margin-bottom: 12px; }
.pool-stats .stat-card { padding: 10px 12px; }
</style>
