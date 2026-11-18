<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watchEffect } from 'vue'
import { strategiesApi } from '../services/strategies'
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
</style>
