<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { t } from '../../i18n'
import { factorsApi } from '../../services/factors'

const props = defineProps<{
  market: string
  interval: string
  universes: string[]
}>()

const router = useRouter()
const universe = ref(props.universes[0] || 'all')
const expression = ref('$close / Ref($close, 20) - 1')
const factorName = ref('')
const direction = ref<'high' | 'low'>('high')
const topN = ref(50)
const minAmount = ref(0)
const factorOptions = ref<Array<{ factor: string; ic_mean: number | null }>>([])
const rows = ref<any[]>([])
const date = ref('')
const total = ref(0)
const universeSize = ref(0)
const loading = ref(false)
const error = ref('')
const ran = ref(false)
const signalBars = computed(() => rows.value.slice(0, 40).map(row => Number(row.value) || 0))
const signalPeak = computed(() => Math.max(...signalBars.value.map(value => Math.abs(value)), 1e-9))

async function loadFactors() {
  try {
    const res: any = await factorsApi.list({
      market: props.market,
      universe: universe.value,
      limit: 200,
      sort_by: 'ic_mean',
      sort_dir: 'desc',
    })
    factorOptions.value = res.factors || []
  } catch {
    factorOptions.value = []
  }
}

async function run() {
  loading.value = true
  error.value = ''
  try {
    const res: any = await factorsApi.screen({
      market: props.market,
      universe: universe.value,
      interval: props.interval,
      expression: factorName.value ? '' : expression.value,
      factor_name: factorName.value,
      direction: direction.value,
      top_n: Number(topN.value) || 50,
      min_amount: Number(minAmount.value) || 0,
    })
    rows.value = res.rows || []
    date.value = res.date || ''
    total.value = res.total || 0
    universeSize.value = res.universe_size || 0
    ran.value = true
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not run the screener')
    rows.value = []
  } finally {
    loading.value = false
  }
}

function openSymbol(symbol: string) {
  void router.push({ path: '/markets', query: { market: props.market, symbol } })
}

function pct(value: number | null | undefined) {
  return value == null ? '—' : `${(Number(value) * 100).toFixed(2)}%`
}
function money(value: number | null | undefined) {
  if (value == null) return '—'
  const n = Number(value)
  if (Math.abs(n) >= 1e9) return `${(n / 1e9).toFixed(2)}B`
  if (Math.abs(n) >= 1e6) return `${(n / 1e6).toFixed(2)}M`
  return n.toFixed(0)
}

watch(() => props.market, () => {
  if (!props.universes.includes(universe.value)) universe.value = props.universes[0] || 'all'
  void loadFactors()
})
watch(universe, () => { factorName.value = ''; void loadFactors() })
onMounted(loadFactors)
</script>

<template>
  <div class="card screener">
    <div class="detail-head">
      <div>
        <h3>{{ t('Cross-sectional screener') }}</h3>
        <span class="sub">{{ t('Rank the current universe by a factor expression at the latest bar') }}</span>
      </div>
    </div>

    <div class="screener-form">
      <label class="field">
        <span>{{ t('Universe') }}</span>
        <select v-model="universe" class="select-sm">
          <option v-for="u in universes" :key="u" :value="u">{{ u }}</option>
        </select>
      </label>
      <label class="field wide">
        <span>{{ t('Expression') }}</span>
        <input v-model="expression" class="param-input mono" :disabled="!!factorName" />
      </label>
      <label class="field wide">
        <span>{{ t('Or use a registered factor') }}</span>
        <select v-model="factorName" class="select-sm">
          <option value="">{{ t('— expression above —') }}</option>
          <option v-for="f in factorOptions" :key="f.factor" :value="f.factor">
            {{ f.factor }}<template v-if="f.ic_mean != null"> · IC {{ pct(f.ic_mean) }}</template>
          </option>
        </select>
      </label>
      <label class="field">
        <span>{{ t('Direction') }}</span>
        <select v-model="direction" class="select-sm">
          <option value="high">{{ t('Highest first') }}</option>
          <option value="low">{{ t('Lowest first') }}</option>
        </select>
      </label>
      <label class="field">
        <span>{{ t('Top N') }}</span>
        <input v-model.number="topN" class="param-input" type="number" min="1" max="200" />
      </label>
      <label class="field">
        <span>{{ t('Min amount') }}</span>
        <input v-model.number="minAmount" class="param-input" type="number" min="0" step="1000000" />
      </label>
      <button class="btn btn-primary btn-sm" :disabled="loading" @click="run">
        {{ loading ? t('Screening…') : t('Run screen') }}
      </button>
    </div>

    <div v-if="error" class="form-warning">{{ error }}</div>
    <div v-if="ran && !error" class="sub screener-meta">
      {{ date }} · {{ t('{n} shown / {total} eligible · {universe} in universe', {
        n: rows.length, total, universe: universeSize,
      }) }}
      · {{ t('adjusted prices') }}
    </div>

    <div v-if="rows.length" class="signal-strip">
      <div class="signal-strip-head">
        <span class="sub">{{ t('Signal distribution') }} · {{ t('top {n}', { n: Math.min(rows.length, 40) }) }}</span>
      </div>
      <svg :viewBox="`0 0 ${signalBars.length * 7} 60`" preserveAspectRatio="none" aria-hidden="true">
        <line x1="0" y1="30" :x2="signalBars.length * 7" y2="30" class="zero" />
        <rect
          v-for="(value, index) in signalBars"
          :key="index"
          :x="index * 7 + 1"
          :width="5"
          :y="value >= 0 ? 30 - Math.max(1, (Math.abs(value) / signalPeak) * 26) : 30"
          :height="Math.max(1, (Math.abs(value) / signalPeak) * 26)"
          :class="value >= 0 ? 'pos' : 'neg'"
        />
      </svg>
    </div>

    <div class="table-scroll">
      <table class="af">
        <thead>
          <tr>
            <th class="num">{{ t('Rank') }}</th>
            <th>{{ t('Symbol') }}</th>
            <th class="num">{{ t('Signal') }}</th>
            <th class="num">{{ t('Close') }}</th>
            <th class="num">{{ t('Change') }}</th>
            <th class="num">{{ t('Amount') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.symbol" class="row-click" @click="openSymbol(row.symbol)">
            <td class="num">{{ row.rank }}</td>
            <td class="mono">{{ row.symbol }}</td>
            <td class="num" :class="row.value >= 0 ? 'pos' : 'neg'">{{ row.value.toFixed(4) }}</td>
            <td class="num">{{ row.close?.toFixed(2) ?? '—' }}</td>
            <td class="num" :class="(row.pct_chg ?? 0) >= 0 ? 'pos' : 'neg'">{{ row.pct_chg?.toFixed(2) ?? '—' }}%</td>
            <td class="num">{{ money(row.amount) }}</td>
          </tr>
          <tr v-if="ran && !loading && !rows.length"><td colspan="6" class="empty">{{ t('No symbols matched.') }}</td></tr>
          <tr v-if="!ran" class="empty"><td colspan="6">{{ t('Set an expression or factor and run the screen.') }}</td></tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.screener-form { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-end; margin: 10px 0; }
.field { display: flex; flex-direction: column; gap: 3px; font-size: 11px; color: var(--text2); }
.field.wide { min-width: 220px; flex: 1; }
.screener-meta { margin-bottom: 8px; }
.signal-strip { margin: 8px 0 10px; }
.signal-strip-head { margin-bottom: 2px; }
.signal-strip svg { width: 100%; height: 60px; display: block; }
.signal-strip .zero { stroke: var(--border); stroke-width: 1; }
.signal-strip .pos { fill: var(--green); opacity: 0.7; }
.signal-strip .neg { fill: var(--red); opacity: 0.6; }
.row-click { cursor: pointer; }
.row-click:hover { background: var(--hover); }
</style>
