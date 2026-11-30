<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { t } from '../../i18n'
import CodeEditor from '../CodeEditor.vue'
import type { StrategyBody } from '../../services/strategies'
import { factorPoolsApi } from '../../services/factorPools'

const props = defineProps<{
  form: StrategyBody
  templates: any[]
  validation: any
  validating: boolean
  manifestStale: boolean
  manifestView: any
  saving: boolean
  editing: string | null
  formCurrency: string
  markets: { market: string; label: string }[]
  universes: { value: string; label: string }[]
  intervals: string[]
  setEngine: (engine: 'expression' | 'code' | 'pool') => void
  onMarketChange: (event: Event) => void
  applyTemplate: () => void
  loadContract: () => void
  validateCode: () => void
  validateExpression: () => void
  expressionValidation: any
  save: () => void
  cancel: () => void
}>()

watch(
  () => [props.form.market, props.intervals.length] as const,
  () => {
    if (!props.intervals.length) return
    if (props.intervals.includes(props.form.interval)) return
    props.form.interval = props.intervals.includes('1d') ? '1d' : props.intervals[0]
  },
  { immediate: true },
)

const pools = ref<any[]>([])
const selectedPool = computed(
  () => pools.value.find((pool: any) => pool.pool_id === props.form.factor_pool_id) || null,
)

function onPoolChange() {
  const pool = selectedPool.value
  if (!pool) return
  props.form.market = pool.market
  props.form.universe = pool.universe
  props.form.interval = pool.interval
  props.form.factor_pool_version = pool.current_version
}

onMounted(async () => {
  try {
    const res: any = await factorPoolsApi.list()
    pools.value = res.pools || []
    if (props.form.factor_pool_id && !selectedPool.value) {
      const one: any = await factorPoolsApi.get(props.form.factor_pool_id)
      if (one?.pool) pools.value = [...pools.value, one.pool]
    }
  } catch {
    // The pool selector still lets the user retry by reopening the form.
  }
})

const templateKey = defineModel<string>('templateKey', { required: true })
const paramsText = defineModel<string>('paramsText', { required: true })

function universeLabel(item: { value: string; label: string }) {
  const display = item.label.includes(' — ') ? item.label.split(' — ')[1] : item.label
  const translated = t(display)
  return item.label.includes(' — ') ? `${item.value} — ${translated}` : translated
}

function scheduleLabel(manifest: any): string {
  const schedules = manifest?.schedules || []
  return schedules.length ? schedules.map((item: any) => t(item.kind)).join(', ') : 'handle_data'
}

function inputsLabel(manifest: any): string {
  const parts = [
    ...(manifest?.indicators || []).map((item: any) => item.key),
    ...(manifest?.factors || []),
    ...(manifest?.pools || []).map((item: any) => `${item.id}${item.version ? `@v${item.version}` : ''}`),
  ]
  return parts.length ? parts.join(', ') : '—'
}

// Live recap of the declarative rule. The left column is the editor; this is
// the "what will actually run" pane, so the user can check the combination of
// expression, selection, direction and caps without reading the form back.
const marketLabel = computed(() => {
  const item = props.markets.find((m) => m.market === props.form.market)
  return item ? t(item.label) : props.form.market || '—'
})
const universeLabelText = computed(() => {
  const item = props.universes.find((u) => u.value === props.form.universe)
  return item ? universeLabel(item) : props.form.universe || '—'
})
const rebalanceLabel = computed(() => t(props.form.rebalance || 'weekly'))
const directionLabel = computed(() =>
  props.form.direction === 'lower_is_long' ? t('lower is long') : t('higher is long'),
)
const selectionLabel = computed(() => {
  const selection = props.form.selection
  if (!selection) return '—'
  return selection.mode === 'quantile'
    ? `${t('quantile')} · ${selection.quantile ?? '—'}`
    : `${t('top N')} · ${selection.top_n ?? '—'}`
})
const maxWeightLabel = computed(() => {
  const value = props.form.constraints?.max_weight
  return value == null ? '—' : `${(Number(value) * 100).toFixed(0)}%`
})
</script>

<template>
  <div class="detail-head">
    <h3>{{ editing ? t('Edit strategy') : t('New strategy') }}</h3>
    <button class="btn btn-xs" @click="cancel">{{ t('Cancel') }}</button>
  </div>

  <div class="engine-switch">
    <button
      type="button"
      class="engine-btn"
      :class="{ active: form.engine === 'expression' }"
      @click="setEngine('expression')"
    >{{ t('Expression') }}</button>
    <button
      type="button"
      class="engine-btn"
      :class="{ active: form.engine === 'code' }"
      @click="setEngine('code')"
    >{{ t('Python code') }}</button>
    <button
      type="button"
      class="engine-btn"
      :class="{ active: form.engine === 'pool' }"
      @click="setEngine('pool')"
    >{{ t('Factor pool') }}</button>
  </div>

  <div class="workbench" :class="{ 'has-code': form.engine === 'code' }">
    <!-- ── Left: configuration ── -->
    <div class="wb-col wb-config">
      <div class="form-title">{{ t('Basics') }}</div>
      <div class="field"><label>{{ t('Name') }}</label><input v-model="form.name" class="param-input wide" /></div>
      <div class="field"><label>{{ t('Description') }}</label><input v-model="form.description" class="param-input wide" /></div>

      <template v-if="form.engine === 'expression'">
        <div class="field"><label>{{ t('Expression') }}</label><input v-model="form.expression" class="param-input wide mono" /></div>
        <div class="row-actions" style="margin-bottom:6px">
          <button type="button" class="btn btn-sm" @click="validateExpression">{{ t('Validate expression') }}</button>
          <span v-if="expressionValidation?.valid" class="badge green">{{ t('Expression valid') }}</span>
          <span v-else-if="expressionValidation?.errors?.length" class="form-warning" style="margin:0">
            {{ expressionValidation.errors[0].message }}
          </span>
        </div>

        <div class="form-title">{{ t('Universe & schedule') }}</div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Market') }}</label>
            <select v-model="form.market" class="select-sm wide" @change="onMarketChange">
              <option v-for="m in markets" :key="m.market" :value="m.market">
                {{ t(m.label) }}
              </option>
            </select>
          </div>
          <div class="field">
            <label>{{ t('Universe') }}</label>
            <select v-model="form.universe" class="select-sm wide">
              <option v-for="u in universes" :key="u.value" :value="u.value">
                {{ universeLabel(u) }}
              </option>
            </select>
          </div>
          <div class="field">
            <label>{{ t('Interval') }}</label>
            <select v-model="form.interval" class="select-sm wide">
              <option v-for="item in intervals" :key="item" :value="item">{{ item }}</option>
            </select>
          </div>
          <div class="field">
            <label>{{ t('Rebalance') }}</label>
            <select v-model="form.rebalance" class="select-sm wide">
              <option value="daily">{{ t('daily') }}</option>
              <option value="weekly">{{ t('weekly') }}</option>
              <option value="monthly">{{ t('monthly') }}</option>
            </select>
          </div>
          <div class="field">
            <label>{{ t('Benchmark') }}</label>
            <input v-model="form.benchmark" class="param-input mono" :placeholder="t('e.g. 000300.SH (optional)')" />
          </div>
        </div>

        <div class="form-title">{{ t('Selection, direction & weighting') }}</div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Direction') }}</label>
            <select v-model="form.direction" class="select-sm wide">
              <option value="higher_is_long">{{ t('higher is long') }}</option>
              <option value="lower_is_long">{{ t('lower is long') }}</option>
            </select>
          </div>
          <div class="field">
            <label>{{ t('Weighting') }}</label>
            <select v-model="form.weighting" class="select-sm wide">
              <option value="equal">{{ t('equal') }}</option>
              <option value="score">{{ t('score') }}</option>
              <option value="inverse_vol">{{ t('inverse vol') }}</option>
            </select>
          </div>
        </div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Selection') }}</label>
            <select v-model="form.selection!.mode" class="select-sm wide">
              <option value="top_n">{{ t('top N') }}</option>
              <option value="quantile">{{ t('quantile') }}</option>
            </select>
          </div>
          <div class="field" v-if="form.selection!.mode === 'top_n'">
            <label>{{ t('Top N') }}</label>
            <input v-model.number="form.selection!.top_n" class="param-input" type="number" min="1" />
          </div>
          <div class="field" v-else>
            <label>{{ t('Quantile') }}</label>
            <input v-model.number="form.selection!.quantile" class="param-input" type="number" step="0.05" min="0.05" max="1" />
          </div>
        </div>

        <div class="form-title">{{ t('Risk constraints') }}</div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Max weight') }}</label>
            <input v-model.number="form.constraints!.max_weight" class="param-input" type="number" step="0.01" />
          </div>
          <div class="field">
            <label>{{ t('Max holdings') }}</label>
            <input v-model.number="form.constraints!.max_holdings" class="param-input" type="number" min="1" />
          </div>
          <div class="field">
            <label>{{ t('Max sector weight') }}</label>
            <input v-model.number="form.constraints!.max_sector_weight" class="param-input" type="number" step="0.05" min="0.05" max="1" />
          </div>
        </div>

        <div class="field-row">
          <div class="field">
            <label>{{ t('Min amount ({currency})', { currency: formCurrency }) }}</label>
            <input v-model.number="form.constraints!.min_amount" class="param-input" type="number" min="0" />
          </div>
          <div class="field">
            <label>{{ t('Skip limit-moved') }}</label>
            <input v-model="form.constraints!.skip_limit_moved" type="checkbox" />
          </div>
        </div>

        <div class="form-title">{{ t('Cost model (bps)') }}</div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Commission') }}</label>
            <input v-model.number="form.cost_model!.commission_bps" class="param-input" type="number" step="0.5" />
          </div>
          <div class="field">
            <label>{{ t('Min commission') }}</label>
            <input v-model.number="form.cost_model!.min_commission" class="param-input" type="number" step="1" />
          </div>
          <div class="field">
            <label>{{ t('Stamp duty') }}</label>
            <input v-model.number="form.cost_model!.stamp_duty_bps" class="param-input" type="number" step="0.5" />
          </div>
          <div class="field">
            <label>{{ t('Slippage') }}</label>
            <input v-model.number="form.cost_model!.slippage_bps" class="param-input" type="number" step="0.5" />
          </div>
          <div class="field">
            <label>{{ t('Borrow cost (bps/yr)') }}</label>
            <input v-model.number="form.cost_model!.borrow_bps" class="param-input" type="number" step="0.5" min="0" />
          </div>
          <div class="field">
            <label>{{ t('Financing cost (bps/yr)') }}</label>
            <input v-model.number="form.cost_model!.financing_bps" class="param-input" type="number" step="0.5" min="0" />
          </div>
          <div class="field">
            <label>{{ t('Stamp duty on buys too') }}</label>
            <input v-model="form.cost_model!.stamp_duty_both_sides" type="checkbox" />
          </div>
        </div>
      </template>

      <template v-else-if="form.engine === 'code'">
        <div class="form-title">{{ t('Universe & schedule') }}</div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Market') }}</label>
            <select v-model="form.market" class="select-sm wide" @change="onMarketChange">
              <option v-for="m in markets" :key="m.market" :value="m.market">
                {{ t(m.label) }}
              </option>
            </select>
          </div>
          <div class="field">
            <label>{{ t('Universe') }}</label>
            <select v-model="form.universe" class="select-sm wide">
              <option v-for="u in universes" :key="u.value" :value="u.value">
                {{ universeLabel(u) }}
              </option>
            </select>
          </div>
          <div class="field">
            <label>{{ t('Interval') }}</label>
            <select v-model="form.interval" class="select-sm wide">
              <option v-for="item in intervals" :key="item" :value="item">{{ item }}</option>
            </select>
          </div>
          <div class="field">
            <label>{{ t('Benchmark') }}</label>
            <input v-model="form.benchmark" class="param-input mono" :placeholder="t('e.g. 000300.SH (optional)')" />
          </div>
        </div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Max sector weight') }}</label>
            <input v-model.number="form.constraints!.max_sector_weight" class="param-input" type="number" step="0.05" min="0.05" max="1" />
          </div>
        </div>

        <div class="form-title">{{ t('Template & params') }}</div>
        <div class="field">
          <label>{{ t('Template') }}</label>
          <div class="row-actions">
            <select v-model="templateKey" class="select-sm">
              <option value="">{{ t('Choose a template…') }}</option>
              <option v-for="tpl in templates" :key="tpl.key" :value="tpl.key">{{ tpl.name }}</option>
            </select>
            <button type="button" class="btn btn-xs" :disabled="!templateKey" @click="applyTemplate">
              {{ t('Apply') }}
            </button>
            <button type="button" class="btn btn-xs" @click="loadContract">{{ t('API reference') }}</button>
          </div>
        </div>

        <div class="field">
          <label>{{ t('Params (JSON)') }}</label>
          <textarea v-model="paramsText" class="param-input mono" rows="3"></textarea>
        </div>
      </template>

      <template v-else>
        <div class="form-title">{{ t('Factor pool') }}</div>
        <div class="field">
          <label>{{ t('Pool') }}</label>
          <select v-model="form.factor_pool_id" class="select-sm wide" @change="onPoolChange">
            <option value="">{{ t('Choose a pool…') }}</option>
            <option v-for="pool in pools" :key="pool.pool_id" :value="pool.pool_id">
              {{ pool.name }} · {{ pool.market }}/{{ pool.universe }} · v{{ pool.current_version }}
            </option>
          </select>
        </div>
        <div v-if="selectedPool" class="pool-scope mono">
          {{ selectedPool.market }} · {{ selectedPool.universe }} · {{ selectedPool.interval }}
          · v{{ selectedPool.current_version }}
          · {{ t('{n} members', { n: selectedPool.member_count ?? selectedPool.members?.length ?? 0 }) }}
        </div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Rebalance') }}</label>
            <select v-model="form.rebalance" class="select-sm wide">
              <option value="daily">{{ t('daily') }}</option>
              <option value="weekly">{{ t('weekly') }}</option>
              <option value="monthly">{{ t('monthly') }}</option>
            </select>
          </div>
          <div class="field">
            <label>{{ t('Direction') }}</label>
            <select v-model="form.direction" class="select-sm wide">
              <option value="higher_is_long">{{ t('higher is long') }}</option>
              <option value="lower_is_long">{{ t('lower is long') }}</option>
            </select>
          </div>
          <div class="field">
            <label>{{ t('Weighting') }}</label>
            <select v-model="form.weighting" class="select-sm wide">
              <option value="equal">{{ t('equal') }}</option>
              <option value="score">{{ t('score') }}</option>
              <option value="inverse_vol">{{ t('inverse vol') }}</option>
            </select>
          </div>
        </div>
        <div class="form-title">{{ t('Selection & weighting') }}</div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Selection') }}</label>
            <select v-model="form.selection!.mode" class="select-sm wide">
              <option value="top_n">{{ t('top N') }}</option>
              <option value="quantile">{{ t('quantile') }}</option>
            </select>
          </div>
          <div class="field" v-if="form.selection!.mode === 'top_n'">
            <label>{{ t('Top N') }}</label>
            <input v-model.number="form.selection!.top_n" class="param-input" type="number" min="1" />
          </div>
          <div class="field" v-else>
            <label>{{ t('Quantile') }}</label>
            <input v-model.number="form.selection!.quantile" class="param-input" type="number" step="0.05" min="0.05" max="1" />
          </div>
        </div>
        <div class="form-title">{{ t('Risk constraints') }}</div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Max weight') }}</label>
            <input v-model.number="form.constraints!.max_weight" class="param-input" type="number" step="0.01" />
          </div>
          <div class="field">
            <label>{{ t('Max holdings') }}</label>
            <input v-model.number="form.constraints!.max_holdings" class="param-input" type="number" min="1" />
          </div>
          <div class="field">
            <label>{{ t('Max sector weight') }}</label>
            <input v-model.number="form.constraints!.max_sector_weight" class="param-input" type="number" step="0.05" min="0.05" max="1" />
          </div>
        </div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Min amount ({currency})', { currency: formCurrency }) }}</label>
            <input v-model.number="form.constraints!.min_amount" class="param-input" type="number" min="0" />
          </div>
          <div class="field">
            <label>{{ t('Skip limit-moved') }}</label>
            <input v-model="form.constraints!.skip_limit_moved" type="checkbox" />
          </div>
        </div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Allow short') }}</label>
            <input v-model="form.constraints!.allow_short" type="checkbox" />
          </div>
          <div class="field">
            <label>{{ t('Max gross exposure') }}</label>
            <input v-model.number="form.constraints!.max_gross_exposure" class="param-input" type="number" step="0.1" min="0.1" />
          </div>
          <div class="field">
            <label>{{ t('Max short exposure') }}</label>
            <input v-model.number="form.constraints!.max_short_exposure" class="param-input" type="number" step="0.05" min="0" />
          </div>
        </div>
        <div class="form-title">{{ t('Cost model (bps)') }}</div>
        <div class="field-row">
          <div class="field"><label>{{ t('Commission') }}</label><input v-model.number="form.cost_model!.commission_bps" class="param-input" type="number" step="0.5" /></div>
          <div class="field"><label>{{ t('Min commission') }}</label><input v-model.number="form.cost_model!.min_commission" class="param-input" type="number" step="1" /></div>
          <div class="field"><label>{{ t('Stamp duty') }}</label><input v-model.number="form.cost_model!.stamp_duty_bps" class="param-input" type="number" step="0.5" /></div>
          <div class="field"><label>{{ t('Slippage') }}</label><input v-model.number="form.cost_model!.slippage_bps" class="param-input" type="number" step="0.5" /></div>
          <div class="field"><label>{{ t('Borrow cost (bps/yr)') }}</label><input v-model.number="form.cost_model!.borrow_bps" class="param-input" type="number" step="0.5" min="0" /></div>
          <div class="field"><label>{{ t('Financing cost (bps/yr)') }}</label><input v-model.number="form.cost_model!.financing_bps" class="param-input" type="number" step="0.5" min="0" /></div>
          <div class="field"><label>{{ t('Stamp duty on buys too') }}</label><input v-model="form.cost_model!.stamp_duty_both_sides" type="checkbox" /></div>
        </div>
      </template>
    </div>

    <!-- ── Right: code editor + manifest, or the live rule recap ── -->
    <div class="wb-col wb-preview">
      <template v-if="form.engine === 'code'">
        <div class="wb-pane">
          <div class="form-title">{{ t('Python strategy code') }}</div>
          <CodeEditor v-model="form.code" min-height="420px" />

          <div class="row-actions code-actions">
            <button type="button" class="btn btn-sm" :disabled="validating" @click="validateCode">
              {{ validating ? t('Validating…') : t('Validate & compile') }}
            </button>
          </div>

          <div v-if="manifestStale" class="form-warning">
            {{ t('Code or params changed — validate again to refresh the manifest.') }}
          </div>

          <div v-if="validation && validation.errors.length" class="form-error">
            <div v-for="(err, idx) in validation.errors" :key="idx">
              {{ t('line {line}, column {column}: {message}', { line: err.line, column: err.column ?? 0, message: err.message }) }}
            </div>
          </div>

          <div v-if="manifestView" class="manifest-card">
            <div class="form-title">{{ t('Manifest') }}</div>
            <dl class="spec-grid">
              <div><dt>{{ t('Universe') }}</dt><dd>{{ t('{n} names', { n: manifestView.universe.length }) }}</dd></div>
              <div><dt>{{ t('Benchmark') }}</dt><dd>{{ manifestView.benchmark || '—' }}</dd></div>
              <div><dt>{{ t('Fields') }}</dt><dd>{{ manifestView.fields.join(', ') }}</dd></div>
              <div><dt>{{ t('Warmup') }}</dt><dd>{{ manifestView.warmup }}</dd></div>
              <div><dt>{{ t('Schedules') }}</dt><dd>{{ scheduleLabel(manifestView) }}</dd></div>
              <div><dt>{{ t('Inputs') }}</dt><dd class="mono">{{ inputsLabel(manifestView) }}</dd></div>
              <div><dt>{{ t('Code hash') }}</dt><dd class="mono">{{ manifestView.codeHash.slice(0, 18) }}…</dd></div>
            </dl>
            <div class="sub-label mono">{{ manifestView.universe.slice(0, 8).join(', ') }}</div>
            <div v-if="validation?.warnings.length" class="form-warning">
              {{ validation?.warnings.join(' · ') }}
            </div>
          </div>
        </div>
      </template>

      <template v-else-if="form.engine === 'expression'">
        <div class="wb-pane">
          <div class="form-title">{{ t('Rule preview') }}</div>
          <div class="expr-chip mono">{{ form.expression || t('No expression yet') }}</div>
          <dl class="spec-grid preview-grid">
            <div><dt>{{ t('Market') }}</dt><dd>{{ marketLabel }}</dd></div>
            <div><dt>{{ t('Universe') }}</dt><dd>{{ universeLabelText }}</dd></div>
            <div><dt>{{ t('Rebalance') }}</dt><dd>{{ rebalanceLabel }}</dd></div>
            <div><dt>{{ t('Direction') }}</dt><dd>{{ directionLabel }}</dd></div>
            <div><dt>{{ t('Selection') }}</dt><dd>{{ selectionLabel }}</dd></div>
            <div><dt>{{ t('Weighting') }}</dt><dd>{{ t(form.weighting || 'equal') }}</dd></div>
            <div><dt>{{ t('Max weight') }}</dt><dd>{{ maxWeightLabel }}</dd></div>
            <div><dt>{{ t('Max holdings') }}</dt><dd>{{ form.constraints?.max_holdings ?? '—' }}</dd></div>
          </dl>
          <p class="wb-note">{{ t('Signals are read at the close of a rebalance day and orders execute at the next open.') }}</p>
        </div>
      </template>

      <template v-else>
        <div class="wb-pane">
          <div class="form-title">{{ t('Factor pool') }}</div>
          <div v-if="selectedPool" class="pool-recap">
            <strong>{{ selectedPool.name }}</strong>
            <div class="sub">{{ selectedPool.market }} · {{ selectedPool.universe }} · {{ selectedPool.interval }}</div>
            <div class="sub">
              {{ t('{n} members', { n: selectedPool.member_count ?? selectedPool.members?.length ?? 0 }) }}
              · v{{ selectedPool.current_version }}
            </div>
            <p class="wb-note">{{ t('The pool defines the universe; selection, weighting and costs are applied on its combined signal.') }}</p>
          </div>
          <p v-else class="wb-note">{{ t('Choose a pool to see its scope.') }}</p>
        </div>
      </template>
    </div>
  </div>

  <div class="form-footer">
    <button class="btn btn-primary btn-sm" :disabled="saving" @click="save">
      {{ saving ? t('Saving…') : editing ? t('Update') : t('Create') }}
    </button>
  </div>
</template>

<style scoped>
.field { margin-bottom: 8px; flex: 1; }
.field label { display: block; font-size: 10px; color: var(--text2); margin-bottom: 2px; }
.field-row { display: flex; gap: 8px; }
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
.engine-switch {
  display: inline-flex;
  border: 1px solid var(--border);
  border-radius: 6px;
  overflow: hidden;
  margin: 2px 0 12px;
}
.engine-btn {
  padding: 5px 12px;
  font-size: 11px;
  background: var(--card);
  color: var(--text2);
  border: none;
  cursor: pointer;
}
.engine-btn + .engine-btn { border-left: 1px solid var(--border); }
.engine-btn.active { background: var(--selected-bg); color: var(--primary); font-weight: 600; }
.workbench { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 18px; align-items: start; }
.workbench.has-code { grid-template-columns: minmax(300px, 0.85fr) minmax(0, 1.15fr); }
@media (max-width: 980px) { .workbench { grid-template-columns: 1fr; } }
.wb-col { min-width: 0; }
.wb-pane {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
  background: var(--card);
}
.expr-chip {
  padding: 8px 10px;
  border-radius: 6px;
  background: color-mix(in srgb, var(--primary) 6%, var(--card));
  border: 1px solid var(--border);
  font-size: 12px;
  color: var(--text);
  margin-bottom: 10px;
  overflow-x: auto;
  white-space: nowrap;
}
.preview-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.wb-note { font-size: 11px; color: var(--text2); margin: 8px 0 0; }
.pool-scope { padding: 6px 8px; margin: 4px 0 8px; border: 1px solid var(--border); border-radius: 6px; background: color-mix(in srgb, var(--primary) 5%, transparent); font-size: 11px; color: var(--text2); }
.pool-recap { display: flex; flex-direction: column; gap: 4px; }
.form-footer { display: flex; justify-content: flex-end; margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--border); }
.code-actions { margin: 8px 0; }
.form-error {
  color: var(--red);
  font-size: 11px;
  font-family: var(--mono);
  background: #fef2f2;
  border: 1px solid #fecaca;
  border-radius: 6px;
  padding: 6px 8px;
  margin-bottom: 10px;
  white-space: pre-wrap;
}
.form-warning { color: var(--amber); font-size: 10px; margin-top: 6px; }
.manifest-card {
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--hover);
  padding: 8px 10px;
  margin-bottom: 12px;
}
.manifest-card .spec-grid { margin-bottom: 0; }
.sub-label { font-size: 10px; color: var(--text2); opacity: 0.75; max-width: 30ch; overflow: hidden; text-overflow: ellipsis; }
</style>
