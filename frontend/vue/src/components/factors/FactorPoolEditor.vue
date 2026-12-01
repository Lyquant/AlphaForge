<script setup lang="ts">
import { onMounted, ref } from 'vue'
import AfModal from '../AfModal.vue'
import MarketPicker from '../MarketPicker.vue'
import { t } from '../../i18n'
import { factorsApi } from '../../services/factors'
import {
  factorPoolsApi,
  type FactorPool,
  type PoolDirection,
  type PoolMember,
  type PoolNormalization,
  type PoolTransform,
  type PoolWeighting,
} from '../../services/factorPools'
import { useToast } from '../../stores/toast'

const props = defineProps<{ pool?: FactorPool | null }>()
const emit = defineEmits<{ close: []; saved: [pool: FactorPool] }>()
const { addToast } = useToast()

const name = ref(props.pool?.name || '')
const description = ref(props.pool?.description || '')
const market = ref(props.pool?.market || 'cn_a')
const universe = ref(props.pool?.universe || 'all')
const interval = ref(props.pool?.interval || '1d')
const weighting = ref<PoolWeighting>(props.pool?.weighting || 'equal')
const normalization = ref<PoolNormalization>(props.pool?.normalization || 'cs_zscore')
const transform = ref<PoolTransform>(props.pool?.transform || 'none')
const members = ref<PoolMember[]>(
  (props.pool?.members || []).map((member) => ({
    factor_name: member.factor_name,
    weight: Number(member.weight ?? 1),
    direction: (member.direction || 'higher_is_long') as PoolDirection,
  })),
)
const search = ref('')
const candidates = ref<any[]>([])
const saving = ref(false)

async function searchFactors() {
  try {
    const res: any = await factorsApi.list({ q: search.value.trim(), limit: 30 })
    const chosen = new Set(members.value.map((member) => member.factor_name))
    candidates.value = (res.factors || []).filter((row: any) => !chosen.has(row.factor))
  } catch {
    candidates.value = []
  }
}

function addFactor(row: any) {
  members.value.push({
    factor_name: String(row.factor),
    weight: 1,
    direction: 'higher_is_long',
  })
  search.value = ''
  candidates.value = []
}

function removeFactor(factorName: string) {
  members.value = members.value.filter((member) => member.factor_name !== factorName)
}

async function save() {
  if (!name.value.trim() || !members.value.length || saving.value) return
  saving.value = true
  try {
    const body = {
      name: name.value.trim(),
      description: description.value,
      market: market.value,
      universe: universe.value,
      interval: interval.value,
      weighting: weighting.value,
      normalization: normalization.value,
      transform: transform.value,
      members: members.value.map((member) => ({
        factor_name: member.factor_name,
        weight: Number(member.weight) || 0,
        direction: member.direction,
      })),
    }
    const res: any = props.pool
      ? await factorPoolsApi.update(props.pool.pool_id, body)
      : await factorPoolsApi.create(body)
    emit('saved', res.pool as FactorPool)
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not save the factor pool'), 'error')
  } finally {
    saving.value = false
  }
}

onMounted(searchFactors)
</script>

<template>
  <AfModal :title="pool ? t('Edit factor pool') : t('New factor pool')" size="lg" @close="emit('close')">
    <div class="field-row">
      <div class="field">
        <label>{{ t('Name') }}</label>
        <input v-model="name" class="param-input wide" />
      </div>
      <div class="field">
        <label>{{ t('Description') }}</label>
        <input v-model="description" class="param-input wide" />
      </div>
    </div>

    <div class="pool-config">
      <MarketPicker
        v-model:market="market"
        v-model:universe="universe"
        v-model:interval="interval"
      />
      <label class="inline-field">
        <span>{{ t('Weighting') }}</span>
        <select v-model="weighting" class="select-sm">
          <option value="equal">{{ t('equal') }}</option>
          <option value="manual">{{ t('manual') }}</option>
          <option value="ic">{{ t('IC weighted') }}</option>
          <option value="icir">{{ t('ICIR weighted') }}</option>
        </select>
      </label>
      <label class="inline-field">
        <span>{{ t('Normalization') }}</span>
        <select v-model="normalization" class="select-sm">
          <option value="cs_zscore">{{ t('cross-sectional z-score') }}</option>
          <option value="cs_rank">{{ t('cross-sectional rank') }}</option>
          <option value="minmax">{{ t('min-max') }}</option>
        </select>
      </label>
      <label class="inline-field">
        <span>{{ t('Transform') }}</span>
        <select v-model="transform" class="select-sm">
          <option value="none">{{ t('None') }}</option>
          <option value="orthogonalize_sequential">{{ t('Orthogonalize (sequential)') }}</option>
          <option value="orthogonalize_symmetric">{{ t('Orthogonalize (symmetric)') }}</option>
        </select>
      </label>
    </div>

    <div class="members-head">
      <span class="form-title">{{ t('Members') }}</span>
      <span class="sub">{{ members.length }}</span>
    </div>

    <div class="factor-search">
      <input
        v-model="search"
        class="param-input"
        :placeholder="t('Search factors to add…')"
        @input="searchFactors"
      />
      <div v-if="candidates.length" class="candidate-list">
        <button
          v-for="row in candidates"
          :key="row.factor"
          class="candidate"
          @click="addFactor(row)"
        >
          <span class="mono">{{ row.factor }}</span>
          <span class="candidate-expr">{{ row.expression }}</span>
        </button>
      </div>
    </div>

    <table class="af pool-members">
      <thead>
        <tr>
          <th>{{ t('Factor') }}</th>
          <th class="num">{{ t('Weight') }}</th>
          <th>{{ t('Direction') }}</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="member in members" :key="member.factor_name">
          <td class="mono">{{ member.factor_name }}</td>
          <td class="num">
            <input
              v-model.number="member.weight"
              class="param-input weight-input"
              type="number"
              min="0"
              step="0.1"
            />
          </td>
          <td>
            <select v-model="member.direction" class="select-sm">
              <option value="higher_is_long">{{ t('higher is long') }}</option>
              <option value="lower_is_long">{{ t('lower is long') }}</option>
            </select>
          </td>
          <td>
            <button class="btn btn-xs btn-danger" @click="removeFactor(member.factor_name)">×</button>
          </td>
        </tr>
        <tr v-if="!members.length">
          <td colspan="4" class="empty">{{ t('Add at least one factor.') }}</td>
        </tr>
      </tbody>
    </table>

    <template #footer>
      <button class="btn btn-sm" @click="emit('close')">{{ t('Cancel') }}</button>
      <button
        class="btn btn-primary btn-sm"
        :disabled="saving || !name.trim() || !members.length"
        @click="save"
      >
        {{ saving ? t('Saving…') : t('Save pool') }}
      </button>
    </template>
  </AfModal>
</template>

<style scoped>
.field { margin-bottom: 8px; flex: 1; }
.field label { display: block; font-size: 10px; color: var(--text2); margin-bottom: 2px; }
.field-row { display: flex; gap: 8px; }
.pool-config { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin: 10px 0 14px; }
.inline-field { display: inline-flex; align-items: center; gap: 6px; font-size: 11px; color: var(--text2); }
.members-head { display: flex; align-items: center; gap: 8px; }
.factor-search { position: relative; margin-bottom: 8px; }
.factor-search .param-input { width: 100%; }
.candidate-list {
  position: absolute;
  top: calc(100% + 2px);
  left: 0;
  right: 0;
  z-index: 10;
  max-height: 220px;
  overflow-y: auto;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 6px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.18);
}
.candidate {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 6px 8px;
  border: 0;
  background: transparent;
  color: var(--text);
  font-size: 11px;
  text-align: left;
  cursor: pointer;
}
.candidate:hover { background: var(--hover); }
.candidate-expr { color: var(--text2); font-family: var(--mono); font-size: 10px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pool-members { margin-top: 4px; }
.weight-input { width: 90px; }
</style>
