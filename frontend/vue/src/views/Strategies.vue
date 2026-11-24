<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watchEffect } from 'vue'
import AfModal from '../components/AfModal.vue'
import { strategyScriptsApi, strategiesApi } from '../services/strategies'
import type { ScriptRow } from '../services/indicators'
import { useMarketsStore } from '../stores/markets'
import type { StrategyBody, StrategyRow } from '../services/strategies'
import { useSidebarStore } from '../stores/sidebar'
import { useToast } from '../stores/toast'

const { addToast } = useToast()
const marketsStore = useMarketsStore()
const sidebar = useSidebarStore()
const OWNER = 'strategies'

const rows = ref<StrategyRow[]>([])
const loading = ref(false)
const saving = ref(false)
const selected = ref<StrategyRow | null>(null)
const showForm = ref(false)
const editing = ref<string | null>(null)

const form = ref<StrategyBody>(blank())

const preview = ref<any>(null)
const previewing = ref(false)

function blank(): StrategyBody {
  return {
    name: '',
    expression: '$close / Ref($close, 20) - 1',
    description: '',
    market: 'cn_a',
    universe: 'stocks',
    interval: '1d',
    direction: 'higher_is_long',
    rebalance: 'weekly',
    selection: { mode: 'top_n', top_n: 20, quantile: 0.2 },
    weighting: 'equal',
    constraints: { max_weight: 0.1, max_holdings: 50, min_amount: 0, skip_limit_moved: true },
    cost_model: { commission_bps: 2.5, min_commission: 5, stamp_duty_bps: 5, slippage_bps: 10 },
  }
}

const selectedId = computed(() => selected.value?.strategy_id || '')

async function load() {
  loading.value = true
  try {
    const res = (await strategiesApi.list()) as any
    rows.value = res.strategies || []
    if (selected.value) {
      selected.value = rows.value.find(r => r.strategy_id === selectedId.value) || null
    }
    if (!selected.value && rows.value.length && !showForm.value) {
      selected.value = rows.value[0]
    }
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Failed to load strategies', 'error')
  } finally {
    loading.value = false
  }
}

function startCreate() {
  editing.value = null
  form.value = blank()
  showForm.value = true
  preview.value = null
}

function startEdit(row: StrategyRow) {
  editing.value = row.strategy_id
  form.value = {
    name: row.strategy_name,
    expression: row.expression,
    description: row.description,
    market: row.market,
    universe: row.universe,
    interval: row.interval,
    direction: row.direction,
    rebalance: row.rebalance,
    selection: { ...row.selection },
    weighting: row.weighting,
    constraints: { ...row.constraints },
    cost_model: { ...row.cost_model },
  }
  showForm.value = true
  preview.value = null
}

async function save() {
  if (!form.value.name.trim()) {
    addToast('Give the strategy a name', 'error')
    return
  }
  saving.value = true
  try {
    const res: any = editing.value
      ? await strategiesApi.update(editing.value, form.value)
      : await strategiesApi.create(form.value)
    const row: StrategyRow = res.strategy
    addToast(editing.value ? 'Strategy updated' : 'Strategy created', 'success')
    showForm.value = false
    await load()
    selected.value = rows.value.find(r => r.strategy_id === row.strategy_id) || null
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not save the strategy', 'error')
  } finally {
    saving.value = false
  }
}

async function remove(row: StrategyRow) {
  if (!window.confirm(`Delete strategy "${row.strategy_name}"?`)) return
  try {
    await strategiesApi.remove(row.strategy_id)
    if (selected.value?.strategy_id === row.strategy_id) selected.value = null
    addToast('Strategy deleted', 'success')
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || 'Could not delete the strategy', 'error')
  }
}

async function runPreview() {
  if (!selected.value) return
  previewing.value = true
  try {
    preview.value = (await strategiesApi.preview(selected.value.strategy_id, { top: 15 })) as any
  } catch (e: any) {
    preview.value = null
    addToast(e?.response?.data?.detail || 'Could not evaluate the strategy', 'error')
  } finally {
    previewing.value = false
  }
}

function selectStrategy(key: string) {
  const row = rows.value.find(r => r.strategy_id === key)
  if (row) {
    selected.value = row
    showForm.value = false
    preview.value = null
  }
}

function pct(value: number | undefined) {
  return value === undefined || value === null ? '—' : (value * 100).toFixed(2) + '%'
}

const PY_TEMPLATE = `from alphaforge.runtime import strategy, Input

@strategy(
    key="user_momentum",
    label="Momentum Top N",
    market="cn_a",
    universe="csi300",
    rebalance="weekly",
    inputs=[
        Input.int("lookback", "Lookback", 20, 2, 250),
        Input.int("top_n", "Top N", 5, 1, 50),
    ],
    requires=["panel:close"],
    constraints={"max_weight": 0.25, "max_holdings": 5},
)
class Momentum:
    def on_rebalance(self, date, ctx):
        close = ctx.panel("close")
        if len(close) <= self.lookback:
            return {}
        scores = close.iloc[-1] / close.iloc[-1 - self.lookback] - 1.0
        chosen = scores.dropna().sort_values(ascending=False).head(self.top_n)
        ctx.log(f"{date}: " + ", ".join(chosen.index[:3]))
        return ctx.normalize(chosen, max_weight=0.25, max_holdings=5)
`

const pyOpen = ref(false)
const pyEditing = ref<string | null>(null)
const pyKey = ref('')
const pyName = ref('')
const pyAuthor = ref('')
const pySource = ref('')
const pyStatus = ref('draft')
const pyError = ref('')
const pyBusy = ref(false)
const pyScripts = ref<ScriptRow[]>([])
const pyBacktest = ref<any>(null)
const pyStart = ref('')
const pyEnd = ref('')
const pyParams = ref<Record<string, any>>({})
const pyVersions = ref<any[]>([])
const pyRollbackVersion = ref<number | null>(null)

const pySparkline = computed(() => {
  const equity = (pyBacktest.value?.equity || []) as any[]
  if (equity.length < 2) return ''
  const values = equity.map(point => Number(point.equity))
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  return values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * 600
      const y = 74 - ((value - min) / span) * 66
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
})

function pyFormat(value: any) {
  const number = Number(value)
  return Number.isFinite(number) ? number.toFixed(3) : '—'
}

function pyMetric(key: string) {
  return pyBacktest.value?.metrics?.[key]
}

function applyPyParams(schema: any[] | undefined) {
  const next: Record<string, any> = {}
  for (const spec of schema || []) next[spec.name] = spec.default
  pyParams.value = next
}

function formatPythonError(e: any): string {
  const detail = e?.response?.data?.detail
  if (Array.isArray(detail)) return detail.join('; ')
  return typeof detail === 'string' ? detail : e?.message || 'Request failed'
}

async function loadPyVersions(key: string) {
  try {
    const res = (await strategyScriptsApi.versions(key)) as any
    pyVersions.value = res.versions || []
    pyRollbackVersion.value = pyVersions.value[0]?.version ?? null
  } catch {
    pyVersions.value = []
    pyRollbackVersion.value = null
  }
}

async function loadPyScripts() {
  try {
    const res = (await strategyScriptsApi.list()) as any
    pyScripts.value = res.scripts || []
  } catch {
    pyScripts.value = []
  }
}

function newPy() {
  pyEditing.value = null
  pyKey.value = ''
  pyName.value = ''
  pyAuthor.value = ''
  pySource.value = PY_TEMPLATE
  pyStatus.value = 'draft'
  pyError.value = ''
  pyBacktest.value = null
  pyVersions.value = []
  pyRollbackVersion.value = null
  applyPyParams([])
  pyOpen.value = true
}

async function editPy(row: ScriptRow) {
  try {
    const detail = (await strategyScriptsApi.get(row.script_key)) as any
    pyEditing.value = detail.script_key
    pyKey.value = detail.script_key
    pyName.value = detail.name || ''
    pyAuthor.value = detail.author || ''
    pySource.value = detail.source || ''
    pyStatus.value = detail.status || 'draft'
    pyError.value = detail.error || ''
    pyBacktest.value = null
    applyPyParams(detail.inputs_schema)
    await loadPyVersions(detail.script_key)
    pyOpen.value = true
  } catch (e: any) {
    addToast(formatPythonError(e), 'error')
  }
}

async function savePy(): Promise<boolean> {
  pyBusy.value = true
  pyError.value = ''
  try {
    if (pyEditing.value) {
      await strategyScriptsApi.update(pyEditing.value, {
        source: pySource.value,
        author: pyAuthor.value,
      })
    } else {
      const key = pyKey.value.trim().toLowerCase()
      const created = (await strategyScriptsApi.create({
        key,
        name: pyName.value || key,
        source: pySource.value,
        author: pyAuthor.value,
      })) as any
      pyEditing.value = created.script_key
      pyKey.value = created.script_key
    }
    await loadPyScripts()
    const row = pyScripts.value.find(item => item.script_key === pyEditing.value)
    pyStatus.value = row?.status || 'draft'
    applyPyParams(row?.inputs_schema)
    addToast('Strategy saved', 'success')
    return true
  } catch (e: any) {
    pyError.value = formatPythonError(e)
    addToast(pyError.value, 'error')
    return false
  } finally {
    pyBusy.value = false
  }
}

async function validatePy() {
  if (!pyEditing.value && !(await savePy())) return
  if (!pyEditing.value) return
  pyBusy.value = true
  pyError.value = ''
  try {
    const res = (await strategyScriptsApi.validate(pyEditing.value)) as any
    pyStatus.value = res.status || 'validated'
    pyError.value = res.error || ''
    applyPyParams(res.inputs_schema)
    await loadPyScripts()
    addToast('Validated', 'success')
  } catch (e: any) {
    pyError.value = formatPythonError(e)
    addToast(pyError.value, 'error')
  } finally {
    pyBusy.value = false
  }
}

async function activatePy() {
  if (!pyEditing.value) return
  pyBusy.value = true
  try {
    const res = (await strategyScriptsApi.activate(pyEditing.value)) as any
    pyStatus.value = res.status || 'active'
    await loadPyScripts()
    addToast('Activated', 'success')
  } catch (e: any) {
    pyError.value = formatPythonError(e)
    addToast(pyError.value, 'error')
  } finally {
    pyBusy.value = false
  }
}

async function disablePy() {
  if (!pyEditing.value) return
  pyBusy.value = true
  try {
    const res = (await strategyScriptsApi.disable(pyEditing.value)) as any
    pyStatus.value = res.status || 'disabled'
    await loadPyScripts()
    addToast('Disabled', 'success')
  } catch (e: any) {
    pyError.value = formatPythonError(e)
    addToast(pyError.value, 'error')
  } finally {
    pyBusy.value = false
  }
}

async function rollbackPy() {
  if (!pyEditing.value || pyRollbackVersion.value === null) return
  pyBusy.value = true
  try {
    const res = (await strategyScriptsApi.rollback(pyEditing.value, pyRollbackVersion.value)) as any
    pyStatus.value = res.status || 'draft'
    pySource.value = res.source || pySource.value
    pyError.value = ''
    await Promise.all([loadPyVersions(pyEditing.value), loadPyScripts()])
    addToast(`Rolled back to v${pyRollbackVersion.value}`, 'success')
  } catch (e: any) {
    pyError.value = formatPythonError(e)
    addToast(pyError.value, 'error')
  } finally {
    pyBusy.value = false
  }
}

async function deletePy() {
  if (!pyEditing.value) return
  if (!window.confirm(`Delete ${pyEditing.value} and all its versions?`)) return
  pyBusy.value = true
  try {
    await strategyScriptsApi.remove(pyEditing.value)
    pyEditing.value = null
    pyOpen.value = false
    await loadPyScripts()
    addToast('Deleted', 'success')
  } catch (e: any) {
    pyError.value = formatPythonError(e)
    addToast(pyError.value, 'error')
  } finally {
    pyBusy.value = false
  }
}

async function runPyBacktest() {
  if (!pyEditing.value && !(await savePy())) return
  if (!pyEditing.value) return
  pyBusy.value = true
  pyError.value = ''
  pyBacktest.value = null
  try {
    pyBacktest.value = (await strategyScriptsApi.backtest(pyEditing.value, {
      start: pyStart.value || undefined,
      end: pyEnd.value || undefined,
      initial_cash: 1_000_000,
      params: pyParams.value,
    })) as any
    const row = pyScripts.value.find(item => item.script_key === pyEditing.value)
    if (row) applyPyParams(row.inputs_schema)
  } catch (e: any) {
    pyError.value = formatPythonError(e)
    addToast(pyError.value, 'error')
  } finally {
    pyBusy.value = false
  }
}

watchEffect(() => {
  sidebar.publish({
    owner: OWNER,
    title: 'Strategies',
    active: selectedId.value,
    onSelect: selectStrategy,
    items: rows.value.map(row => ({
      key: row.strategy_id,
      label: row.strategy_name,
      hint: row.market,
      group: row.market,
    })),
  })
})

onMounted(async () => {
  await marketsStore.load()
  await load()
  await loadPyScripts()
})
onUnmounted(() => sidebar.clear(OWNER))
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>Strategies</h2>
        <span class="sub">Factor or indicator expression → position rule · shared by backtest and trading</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-sm" @click="newPy">Python</button>
        <button class="btn btn-primary btn-sm" @click="startCreate">New strategy</button>
      </div>
    </div>

    <div class="strategy-layout">
      <div class="card strategy-side">
        <template v-if="showForm">
          <div class="detail-head">
            <h3>{{ editing ? 'Edit strategy' : 'New strategy' }}</h3>
            <button class="btn btn-xs" @click="showForm = false">Cancel</button>
          </div>

          <div class="field"><label>Name</label><input v-model="form.name" class="param-input wide" /></div>
          <div class="field"><label>Expression</label><input v-model="form.expression" class="param-input wide mono" /></div>
          <div class="field"><label>Description</label><input v-model="form.description" class="param-input wide" /></div>

          <div class="field-row">
            <div class="field">
              <label>Market</label>
              <select v-model="form.market" class="select-sm wide">
                <option v-for="m in marketsStore.markets" :key="m.market" :value="m.market">
                  {{ m.label }}
                </option>
              </select>
            </div>
            <div class="field">
              <label>Rebalance</label>
              <select v-model="form.rebalance" class="select-sm wide">
                <option value="daily">daily</option>
                <option value="weekly">weekly</option>
                <option value="monthly">monthly</option>
              </select>
            </div>
          </div>

          <div class="field-row">
            <div class="field">
              <label>Direction</label>
              <select v-model="form.direction" class="select-sm wide">
                <option value="higher_is_long">higher is long</option>
                <option value="lower_is_long">lower is long</option>
              </select>
            </div>
            <div class="field">
              <label>Weighting</label>
              <select v-model="form.weighting" class="select-sm wide">
                <option value="equal">equal</option>
                <option value="score">score</option>
                <option value="inverse_vol">inverse vol</option>
              </select>
            </div>
          </div>

          <div class="field-row">
            <div class="field">
              <label>Selection</label>
              <select v-model="form.selection!.mode" class="select-sm wide">
                <option value="top_n">top N</option>
                <option value="quantile">quantile</option>
              </select>
            </div>
            <div class="field" v-if="form.selection!.mode === 'top_n'">
              <label>Top N</label>
              <input v-model.number="form.selection!.top_n" class="param-input" type="number" min="1" />
            </div>
            <div class="field" v-else>
              <label>Quantile</label>
              <input v-model.number="form.selection!.quantile" class="param-input" type="number" step="0.05" min="0.05" max="1" />
            </div>
          </div>

          <div class="field-row">
            <div class="field">
              <label>Max weight</label>
              <input v-model.number="form.constraints!.max_weight" class="param-input" type="number" step="0.01" />
            </div>
            <div class="field">
              <label>Max holdings</label>
              <input v-model.number="form.constraints!.max_holdings" class="param-input" type="number" min="1" />
            </div>
          </div>

          <div class="field-row">
            <div class="field">
              <label>Min amount (CNY)</label>
              <input v-model.number="form.constraints!.min_amount" class="param-input" type="number" min="0" />
            </div>
            <div class="field">
              <label>Skip limit-moved</label>
              <input v-model="form.constraints!.skip_limit_moved" type="checkbox" />
            </div>
          </div>

          <div class="form-title">Cost model (bps)</div>
          <div class="field-row">
            <div class="field">
              <label>Commission</label>
              <input v-model.number="form.cost_model!.commission_bps" class="param-input" type="number" step="0.5" />
            </div>
            <div class="field">
              <label>Stamp duty</label>
              <input v-model.number="form.cost_model!.stamp_duty_bps" class="param-input" type="number" step="0.5" />
            </div>
            <div class="field">
              <label>Slippage</label>
              <input v-model.number="form.cost_model!.slippage_bps" class="param-input" type="number" step="0.5" />
            </div>
          </div>

          <button class="btn btn-primary btn-sm" :disabled="saving" @click="save">
            {{ saving ? 'Saving…' : editing ? 'Update' : 'Create' }}
          </button>
        </template>

        <template v-else-if="selected">
          <div class="detail-head">
            <div>
              <h3>{{ selected.strategy_name }}</h3>
              <span class="sub">{{ selected.description || 'No description' }}</span>
            </div>
            <div class="row-actions">
              <button class="btn btn-sm" :disabled="previewing" @click="runPreview">
                {{ previewing ? 'Evaluating…' : 'Preview holdings' }}
              </button>
              <button class="btn btn-sm" @click="startEdit(selected)">Edit</button>
              <button class="btn btn-sm btn-danger" @click="remove(selected)">Delete</button>
            </div>
          </div>

          <dl class="spec-grid">
            <div><dt>Expression</dt><dd class="mono">{{ selected.expression }}</dd></div>
            <div><dt>Market</dt><dd>{{ selected.market }}</dd></div>
            <div><dt>Universe</dt><dd>{{ selected.universe }}</dd></div>
            <div><dt>Interval</dt><dd>{{ selected.interval }}</dd></div>
            <div><dt>Rebalance</dt><dd>{{ selected.rebalance }}</dd></div>
            <div><dt>Direction</dt><dd>{{ selected.direction }}</dd></div>
            <div><dt>Selection</dt><dd>{{ selected.selection?.mode === 'quantile' ? `quantile ${pct(selected.selection?.quantile)}` : `top ${selected.selection?.top_n}` }}</dd></div>
            <div><dt>Weighting</dt><dd>{{ selected.weighting }}</dd></div>
            <div><dt>Max weight</dt><dd>{{ pct(selected.constraints?.max_weight) }}</dd></div>
            <div><dt>Max holdings</dt><dd>{{ selected.constraints?.max_holdings }}</dd></div>
            <div><dt>Commission</dt><dd>{{ selected.cost_model?.commission_bps }} bps</dd></div>
            <div><dt>Stamp duty</dt><dd>{{ selected.cost_model?.stamp_duty_bps }} bps</dd></div>
            <div><dt>Slippage</dt><dd>{{ selected.cost_model?.slippage_bps }} bps</dd></div>
          </dl>

          <template v-if="preview">
            <div class="form-title">Latest holdings · {{ preview.latest_date || '—' }}</div>
            <table class="af">
              <thead><tr><th>Instrument</th><th class="num">Weight</th></tr></thead>
              <tbody>
                <tr v-for="h in preview.latest_holdings" :key="h.ts_code">
                  <td class="mono">{{ h.ts_code }}</td>
                  <td class="num">{{ pct(h.weight) }}</td>
                </tr>
                <tr v-if="!preview.latest_holdings.length">
                  <td colspan="2" class="empty">No names selected.</td>
                </tr>
              </tbody>
            </table>
          </template>
        </template>

        <div v-else class="placeholder">
          <p>Select a strategy, or create one.</p>
        </div>
      </div>
    </div>

    <AfModal v-if="pyOpen" title="Python strategy" size="lg" @close="pyOpen = false">
      <div class="py-list">
        <button
          v-for="item in pyScripts"
          :key="item.script_key"
          class="py-chip"
          :class="{ selected: pyEditing === item.script_key }"
          @click="editPy(item)"
        >
          {{ item.name }}
          <span class="py-status" :class="item.status">{{ item.status }}</span>
        </button>
      </div>

      <div class="field-row">
        <div class="field">
          <label>Key</label>
          <input
            v-model="pyKey"
            :disabled="!!pyEditing"
            class="param-input wide"
            placeholder="user_my_strategy"
          />
        </div>
        <div class="field">
          <label>Name</label>
          <input v-model="pyName" class="param-input wide" />
        </div>
        <div class="field">
          <label>Author</label>
          <input v-model="pyAuthor" class="param-input wide" />
        </div>
      </div>

      <div class="py-meta">
        <span class="py-status" :class="pyStatus">{{ pyStatus || 'draft' }}</span>
        <span v-if="pyError" class="py-error">{{ pyError }}</span>
      </div>

      <div v-if="pyVersions.length" class="py-version-row">
        <select v-model="pyRollbackVersion" class="select-sm">
          <option v-for="version in pyVersions" :key="version.version" :value="version.version">
            v{{ version.version }} — {{ version.note || 'saved' }}
          </option>
        </select>
        <button
          class="btn btn-sm"
          :disabled="pyBusy || pyRollbackVersion === null"
          @click="rollbackPy"
        >
          Rollback
        </button>
      </div>

      <textarea v-model="pySource" class="py-code mono" spellcheck="false" wrap="off"></textarea>

      <div class="py-backtest-bar">
        <div class="field">
          <label>Start</label>
          <input v-model="pyStart" class="param-input" type="date" />
        </div>
        <div class="field">
          <label>End</label>
          <input v-model="pyEnd" class="param-input" type="date" />
        </div>
        <button class="btn btn-primary btn-sm" :disabled="pyBusy" @click="runPyBacktest">
          {{ pyBusy ? 'Running…' : 'Backtest' }}
        </button>
        <span class="sub">Empty dates use the default two-year window.</span>
      </div>

      <div v-if="pyBacktest" class="py-result">
        <div class="py-metrics">
          <div class="py-metric"><span>Return</span><b>{{ pct(pyMetric('total_return')) }}</b></div>
          <div class="py-metric"><span>CAGR</span><b>{{ pct(pyMetric('cagr')) }}</b></div>
          <div class="py-metric"><span>Sharpe</span><b>{{ pyFormat(pyMetric('sharpe')) }}</b></div>
          <div class="py-metric"><span>Max DD</span><b>{{ pct(pyMetric('max_drawdown')) }}</b></div>
          <div class="py-metric"><span>Trades</span><b>{{ pyFormat(pyMetric('trade_count')) }}</b></div>
        </div>
        <svg class="py-spark" viewBox="0 0 600 80" preserveAspectRatio="none">
          <polyline :points="pySparkline" fill="none" stroke="#3b82f6" stroke-width="1.5" />
        </svg>
        <div class="sub">
          {{ pyBacktest.equity?.length || 0 }} equity points ·
          {{ pyBacktest.trades?.length || 0 }} trades · {{ pyBacktest.market }} /
          {{ pyBacktest.universe }} / {{ pyBacktest.rebalance }}
        </div>
        <div v-if="pyBacktest.logs?.length" class="py-logs mono">
          <div v-for="(line, index) in pyBacktest.logs.slice(-6)" :key="index">{{ line }}</div>
        </div>
      </div>

      <template #footer>
        <button class="btn btn-sm" :disabled="pyBusy" @click="savePy">Save</button>
        <button class="btn btn-sm" :disabled="pyBusy" @click="validatePy">Validate</button>
        <button
          class="btn btn-primary btn-sm"
          :disabled="pyBusy || !pyEditing"
          @click="activatePy"
        >
          Activate
        </button>
        <button class="btn btn-sm" :disabled="pyBusy || !pyEditing" @click="disablePy">
          Disable
        </button>
        <button class="btn btn-sm danger" :disabled="pyBusy || !pyEditing" @click="deletePy">
          Delete
        </button>
      </template>
    </AfModal>
  </div>
</template>

<style scoped>
.strategy-layout { display: block; }
.strategy-side { padding: 14px; max-width: 900px; }
.row-actions { display: flex; gap: 6px; }
.sub-label { font-size: 10px; color: var(--text2); opacity: 0.75; max-width: 30ch; overflow: hidden; text-overflow: ellipsis; }
.field { margin-bottom: 8px; flex: 1; }
.field label { display: block; font-size: 10px; color: var(--text2); margin-bottom: 2px; }
.field-row { display: flex; gap: 8px; }
.param-input {
  width: 100%;
  padding: 4px 6px;
  border: 1px solid var(--border);
  border-radius: 5px;
  font-size: 12px;
  color: var(--text);
  outline: none;
}
.param-input:focus { border-color: var(--primary); }
.param-input.mono { font-family: var(--mono); font-size: 11px; }
.select-sm.wide { width: 100%; }
.form-title {
  font-size: 9px;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text2);
  margin: 12px 0 6px;
}
.spec-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  gap: 8px 14px;
  margin: 0 0 12px;
}
.spec-grid dt { font-size: 9px; text-transform: uppercase; color: var(--text2); }
.spec-grid dd { margin: 2px 0 0; font-size: 12px; }

.py-list { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.py-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px;
  border: 1px solid var(--border);
  border-radius: 99px;
  background: transparent;
  color: var(--text);
  font-size: 11px;
  cursor: pointer;
}
.py-chip.selected { border-color: #3b82f6; color: #1d4ed8; }
.py-status {
  padding: 1px 6px;
  border-radius: 99px;
  font-size: 9px;
  text-transform: uppercase;
  background: #e5e7eb;
  color: #374151;
}
.py-status.active { background: #dcfce7; color: #166534; }
.py-status.validated { background: #dbeafe; color: #1e40af; }
.py-status.draft { background: #fef3c7; color: #92400e; }
.py-status.disabled { background: #f3f4f6; color: #6b7280; }
.py-meta { display: flex; align-items: center; gap: 10px; min-height: 22px; }
.py-version-row { display: flex; align-items: center; gap: 8px; }
.py-version-row select { flex: 1; }
.py-error { color: #b91c1c; font-size: 11px; }
.py-code {
  width: 100%;
  min-height: 300px;
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: #0f172a;
  color: #e2e8f0;
  font-size: 12px;
  line-height: 1.5;
  resize: vertical;
  tab-size: 4;
}
.py-backtest-bar {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  margin-top: 10px;
  flex-wrap: wrap;
}
.py-result {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--border);
}
.py-metrics { display: flex; gap: 16px; flex-wrap: wrap; }
.py-metric { display: flex; flex-direction: column; gap: 2px; }
.py-metric span { font-size: 9px; text-transform: uppercase; color: var(--text2); }
.py-metric b { font-size: 13px; font-family: var(--mono); }
.py-spark {
  width: 100%;
  height: 80px;
  margin-top: 10px;
  background: linear-gradient(180deg, rgba(59,130,246,0.06), transparent);
  border-radius: 6px;
}
.py-logs {
  margin-top: 8px;
  font-size: 10px;
  color: var(--text2);
  max-height: 90px;
  overflow: auto;
}
</style>
