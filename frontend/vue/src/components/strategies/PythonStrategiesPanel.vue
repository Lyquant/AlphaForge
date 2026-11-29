<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import AfModal from '../AfModal.vue'
import { t } from '../../i18n'
import { strategyScriptsApi } from '../../services/strategies'
import type { ScriptRow } from '../../services/indicators'
import { useToast } from '../../stores/toast'

const { addToast } = useToast()

function pct(value: any) {
  return value === undefined || value === null ? '—' : `${(Number(value) * 100).toFixed(2)}%`
}

const PY_TEMPLATE = `def initialize(context):
    context.set_universe(["600000.SH", "600036.SH", "000001.SZ", "000651.SZ", "601318.SH"])
    context.subscribe(frequency="1d", fields=["close"])
    context.set_warmup(20)
    context.params.setdefault("lookback", 20)
    context.params.setdefault("top_n", 3)


def handle_data(context, data):
    lookback = int(context.params.get("lookback", 20))
    top_n = int(context.params.get("top_n", 3))
    close = get_history(lookback + 1, field="close")
    if close is None or close.empty or len(close) <= lookback:
        return
    scores = close.iloc[-1] / close.iloc[-1 - lookback] - 1.0
    chosen = scores.dropna().sort_values(ascending=False).head(top_n)
    if chosen.empty:
        return
    weight = 1.0 / len(chosen)
    for symbol in chosen.index:
        order_target_percent(symbol, weight, reason="momentum")
    for symbol in close.columns:
        if symbol not in chosen.index:
            order_target_percent(symbol, 0.0, reason="momentum exit")
`

const pyOpen = ref(false)
const pyEditing = ref<string | null>(null)
const pyKey = ref('')
const pyName = ref('')
const pyAuthor = ref('')
const pySource = ref('')
// What the registry currently holds. Validate/Activate/Backtest all run against
// the saved source, so an edited buffer must be saved first or the user gets a
// verdict (and a live deployment) for code that is not on screen.
const pySavedSource = ref('')
const pyDirty = computed(() => pySource.value !== pySavedSource.value)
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
  pySavedSource.value = ''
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
    pySavedSource.value = detail.source || ''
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
    pySavedSource.value = pySource.value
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
  const key = pyEditing.value
  if (!key) return
  if (pyDirty.value) {
    addToast(t('Save the script first — Validate runs the saved source, not the editor.'), 'error')
    return
  }
  pyBusy.value = true
  pyError.value = ''
  try {
    const res = (await strategyScriptsApi.validate(key)) as any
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
  if (pyDirty.value) {
    addToast(t('Save the script first — Activate publishes the saved source.'), 'error')
    return
  }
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
  const key = pyEditing.value
  if (!key) return
  if (pyDirty.value) {
    addToast(t('Save the script first — the backtest runs the saved source.'), 'error')
    return
  }
  pyBusy.value = true
  pyError.value = ''
  pyBacktest.value = null
  try {
    pyBacktest.value = (await strategyScriptsApi.backtest(key, {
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


onMounted(() => {
  void loadPyScripts()
})
</script>

<template>
  <button class="btn btn-sm" @click="newPy">{{ t('Python strategy') }}</button>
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

</template>

<style scoped>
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
