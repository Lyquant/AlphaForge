<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useMarketsStore } from '../stores/markets'
import { marketsApi } from '../services/markets'
import { useToast } from '../stores/toast'
import { t } from '../i18n'

const store = useMarketsStore()
const { addToast } = useToast()

const market = ref('')
const loading = ref(false)
const rows = ref<any[]>([])
const total = ref(0)
const defaults = ref<Record<string, any>>({})
const query = ref('')

type Form = {
  symbol: string
  lot_size: string
  tick_size: string
  price_limit_pct: string
  multiplier: string
  margin_rate: string
  maintenance_margin_rate: string
  t_plus_one: string
  shortable: string
  tradable: string
}

function emptyForm(): Form {
  return {
    symbol: '',
    lot_size: '',
    tick_size: '',
    price_limit_pct: '',
    multiplier: '',
    margin_rate: '',
    maintenance_margin_rate: '',
    t_plus_one: '',
    shortable: '',
    tradable: '',
  }
}

const form = reactive<Form>(emptyForm())
const saving = ref(false)
const editing = ref(false)

const marketLabel = computed(() => {
  const item = store.markets.find(row => row.market === market.value)
  return item ? t(item.label) : market.value
})

const numericFields: Array<keyof Form> = [
  'lot_size',
  'tick_size',
  'price_limit_pct',
  'multiplier',
  'margin_rate',
  'maintenance_margin_rate',
]
const boolFields: Array<keyof Form> = ['t_plus_one', 'shortable', 'tradable']

function payload() {
  const body: Record<string, unknown> = {}
  for (const field of numericFields) {
    const raw = String(form[field] ?? '').trim()
    body[field] = raw === '' ? null : Number(raw)
  }
  for (const field of boolFields) {
    const raw = String(form[field] ?? '')
    body[field] = raw === '' ? null : raw === 'true'
  }
  return body
}

function fill(row: any) {
  form.symbol = String(row.symbol || '')
  for (const field of numericFields) form[field] = row[field] == null ? '' : String(row[field])
  for (const field of boolFields) {
    form[field] = row[field] == null ? '' : row[field] ? 'true' : 'false'
  }
  editing.value = true
}

function reset() {
  Object.assign(form, emptyForm())
  editing.value = false
}

async function load() {
  if (!market.value) return
  loading.value = true
  try {
    const res: any = await marketsApi.rules(market.value, query.value, 200, 0)
    rows.value = res.rows || []
    total.value = Number(res.total || 0)
    defaults.value = res.defaults || {}
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load market rules'), 'error')
  } finally {
    loading.value = false
  }
}

async function save() {
  const symbol = String(form.symbol || '').trim()
  if (!symbol) {
    addToast(t('Enter a symbol (use * for the whole market)'), 'error')
    return
  }
  saving.value = true
  try {
    await marketsApi.saveInstrumentRules(market.value, symbol, payload())
    addToast(t('Rules saved'), 'success')
    reset()
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the rules'), 'error')
  } finally {
    saving.value = false
  }
}

async function remove(symbol: string) {
  if (!window.confirm(t('Delete the override for {symbol}?', { symbol }))) return
  try {
    await marketsApi.deleteInstrumentRules(market.value, symbol)
    addToast(t('Override deleted'), 'success')
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the override'), 'error')
  }
}

function editMarketRow() {
  const star = rows.value.find(row => row.symbol === '*')
  if (star) {
    fill(star)
    return
  }
  Object.assign(form, emptyForm())
  form.symbol = '*'
  for (const field of numericFields) {
    const value = defaults.value[field]
    form[field] = value == null ? '' : String(value)
  }
  for (const field of boolFields) {
    const value = defaults.value[field]
    form[field] = value == null ? '' : value ? 'true' : 'false'
  }
  editing.value = true
}

watch(market, () => {
  reset()
  void load()
})

watch(query, () => {
  void load()
})

onMounted(async () => {
  await store.load()
  market.value = store.markets[0]?.market || store.defaultMarket || 'cn_a'
  await load()
})
</script>

<template>
  <div>
    <div class="card">
      <div class="row-actions" style="justify-content: space-between">
        <div>
          <h3 style="margin: 0">{{ t('Market rules') }}</h3>
          <p class="note">
            {{ t('Code defaults come from MarketSpec. Rows here override them per market (symbol *) or per instrument. An empty field inherits the row above it.') }}
          </p>
        </div>
        <select v-model="market" class="select-sm" :aria-label="t('Market')">
          <option v-for="item in store.markets" :key="item.market" :value="item.market">
            {{ t(item.label) }}
          </option>
        </select>
      </div>
    </div>

    <div class="grid grid-2">
      <div class="card">
        <h3>{{ t('Effective market defaults') }} · {{ marketLabel }}</h3>
        <table class="af">
          <tbody>
            <tr v-for="(value, key) in defaults" :key="key">
              <td class="lbl mono">{{ key }}</td>
              <td>{{ value === null || value === undefined ? '—' : value }}</td>
            </tr>
          </tbody>
        </table>
        <div class="row-actions" style="margin-top: 10px">
          <button class="btn btn-sm" @click="editMarketRow">
            {{ t('Edit market-wide override') }}
          </button>
        </div>
      </div>

      <div class="card">
        <h3>{{ editing ? t('Edit override') : t('Add override') }}</h3>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Symbol') }}</label>
            <input v-model="form.symbol" class="param-input mono" :placeholder="t('e.g. 600000.SH or *')" />
          </div>
        </div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Lot size') }}</label>
            <input v-model="form.lot_size" class="param-input" type="number" step="1" :placeholder="t('inherit')" />
          </div>
          <div class="field">
            <label>{{ t('Tick size') }}</label>
            <input v-model="form.tick_size" class="param-input" type="number" step="0.0001" :placeholder="t('inherit')" />
          </div>
          <div class="field">
            <label>{{ t('Price limit') }}</label>
            <input v-model="form.price_limit_pct" class="param-input" type="number" step="0.01" min="0" max="0.99" :placeholder="t('inherit')" />
          </div>
        </div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('Multiplier') }}</label>
            <input v-model="form.multiplier" class="param-input" type="number" step="0.01" :placeholder="t('inherit')" />
          </div>
          <div class="field">
            <label>{{ t('Margin rate') }}</label>
            <input v-model="form.margin_rate" class="param-input" type="number" step="0.01" min="0" max="1" :placeholder="t('inherit')" />
          </div>
          <div class="field">
            <label>{{ t('Maintenance margin') }}</label>
            <input v-model="form.maintenance_margin_rate" class="param-input" type="number" step="0.01" min="0" max="1" :placeholder="t('inherit')" />
          </div>
        </div>
        <div class="field-row">
          <div class="field">
            <label>{{ t('T+1') }}</label>
            <select v-model="form.t_plus_one" class="select-sm">
              <option value="">{{ t('inherit') }}</option>
              <option value="true">{{ t('yes') }}</option>
              <option value="false">{{ t('no') }}</option>
            </select>
          </div>
          <div class="field">
            <label>{{ t('Shortable') }}</label>
            <select v-model="form.shortable" class="select-sm">
              <option value="">{{ t('inherit') }}</option>
              <option value="true">{{ t('yes') }}</option>
              <option value="false">{{ t('no') }}</option>
            </select>
          </div>
          <div class="field">
            <label>{{ t('Tradable') }}</label>
            <select v-model="form.tradable" class="select-sm">
              <option value="">{{ t('inherit') }}</option>
              <option value="true">{{ t('yes') }}</option>
              <option value="false">{{ t('no') }}</option>
            </select>
          </div>
        </div>
        <div class="row-actions" style="margin-top: 10px">
          <button class="btn btn-sm btn-primary" :disabled="saving" @click="save">
            {{ saving ? t('Saving…') : t('Save rules') }}
          </button>
          <button class="btn btn-sm" @click="reset">{{ t('Clear') }}</button>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="row-actions" style="justify-content: space-between; margin-bottom: 8px">
        <h3 style="margin: 0">{{ t('Stored overrides') }} <span class="sub">({{ total }})</span></h3>
        <input v-model="query" class="param-input" style="max-width: 240px" :placeholder="t('Search symbol')" />
      </div>
      <div v-if="loading" class="sub">{{ t('Loading…') }}</div>
      <table v-else class="af">
        <thead>
          <tr>
            <th>{{ t('Symbol') }}</th>
            <th>{{ t('Lot size') }}</th>
            <th>{{ t('Tick size') }}</th>
            <th>{{ t('Price limit') }}</th>
            <th>{{ t('Multiplier') }}</th>
            <th>{{ t('Margin rate') }}</th>
            <th>{{ t('T+1') }}</th>
            <th>{{ t('Shortable') }}</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.symbol">
            <td class="mono">{{ row.symbol }}</td>
            <td>{{ row.lot_size ?? '—' }}</td>
            <td>{{ row.tick_size ?? '—' }}</td>
            <td>{{ row.price_limit_pct ?? '—' }}</td>
            <td>{{ row.multiplier ?? '—' }}</td>
            <td>{{ row.margin_rate ?? '—' }}</td>
            <td>{{ row.t_plus_one == null ? '—' : row.t_plus_one ? t('yes') : t('no') }}</td>
            <td>{{ row.shortable == null ? '—' : row.shortable ? t('yes') : t('no') }}</td>
            <td class="row-actions">
              <button class="btn btn-xs" @click="fill(row)">{{ t('Edit') }}</button>
              <button class="btn btn-xs" @click="remove(row.symbol)">{{ t('Delete') }}</button>
            </td>
          </tr>
          <tr v-if="!rows.length">
            <td colspan="9" class="sub">{{ t('No overrides for this market yet.') }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
