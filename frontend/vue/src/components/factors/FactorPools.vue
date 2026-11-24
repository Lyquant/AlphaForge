<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AsyncState from '../AsyncState.vue'
import FactorPoolDetail from './FactorPoolDetail.vue'
import FactorPoolEditor from './FactorPoolEditor.vue'
import { t } from '../../i18n'
import {
  factorPoolsApi,
  type FactorPool,
  type PoolEvaluation,
} from '../../services/factorPools'
import { useToast } from '../../stores/toast'

const route = useRoute()
const router = useRouter()
const { addToast } = useToast()

const pools = ref<FactorPool[]>([])
const loading = ref(false)
const error = ref('')
const editorOpen = ref(false)
const editing = ref<FactorPool | null>(null)
const detail = ref<FactorPool | null>(null)
const evaluation = ref<PoolEvaluation | null>(null)
const detailLoading = ref(false)

const selectedId = computed(() => String(route.query.pool || ''))

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res: any = await factorPoolsApi.list()
    pools.value = res.pools || []
  } catch (e: any) {
    error.value = e?.response?.data?.detail || t('Could not load factor pools')
  } finally {
    loading.value = false
  }
}

async function loadDetail(id: string) {
  if (!id) {
    detail.value = null
    evaluation.value = null
    return
  }
  detailLoading.value = true
  detail.value = null
  evaluation.value = null
  try {
    const res: any = await factorPoolsApi.get(id)
    detail.value = res.pool as FactorPool
    try {
      evaluation.value = (await factorPoolsApi.evaluate(id, {})) as unknown as PoolEvaluation
    } catch {
      // Metrics are diagnostic; the member list still renders.
    }
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load the factor pool'), 'error')
    closeDetail()
  } finally {
    detailLoading.value = false
  }
}

function openDetail(pool: FactorPool) {
  void router.replace({ query: { ...route.query, pool: pool.pool_id } })
}

function closeDetail() {
  const query = { ...route.query }
  delete query.pool
  void router.replace({ query })
}

function openCreate() {
  editing.value = null
  editorOpen.value = true
}

async function openEdit(pool: FactorPool) {
  try {
    const res: any = await factorPoolsApi.get(pool.pool_id)
    editing.value = res.pool as FactorPool
    editorOpen.value = true
  } catch {
    editing.value = pool
    editorOpen.value = true
  }
}

async function saved(pool: FactorPool) {
  editorOpen.value = false
  editing.value = null
  await load()
  openDetail(pool)
}

async function remove(pool: FactorPool) {
  if (!window.confirm(t('Delete the factor pool "{name}"?', { name: pool.name }))) return
  try {
    await factorPoolsApi.remove(pool.pool_id)
    closeDetail()
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not delete the factor pool'), 'error')
  }
}

async function restore(version: number) {
  if (!detail.value) return
  try {
    await factorPoolsApi.restore(detail.value.pool_id, version)
    await loadDetail(detail.value.pool_id)
    await load()
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not restore the version'), 'error')
  }
}

function createStrategy() {
  if (!detail.value) return
  void router.push({ path: '/strategies', query: { view: 'new', pool: detail.value.pool_id } })
}

function formatDate(value?: string) {
  if (!value) return '—'
  return String(value).slice(0, 19).replace('T', ' ')
}

function fmtPct(value?: number | null) {
  return value == null ? '—' : `${(value * 100).toFixed(2)}%`
}

function fmtNum(value?: number | null, digits = 2) {
  return value == null ? '—' : Number(value).toFixed(digits)
}

watch(selectedId, (id) => { void loadDetail(id) }, { immediate: true })
onMounted(load)
</script>

<template>
  <div>
    <div v-if="selectedId && detail">
      <FactorPoolDetail
        :pool="detail"
        :evaluation="evaluation"
        :loading="detailLoading"
        @close="closeDetail"
        @edit="openEdit"
        @delete="remove"
        @restore="restore"
        @create-strategy="createStrategy"
      />
    </div>
    <div v-else-if="selectedId && detailLoading" class="placeholder">
      <p>{{ t('Loading the factor pool…') }}</p>
    </div>

    <div v-else class="card">
      <div class="detail-head">
        <span class="sub">{{ t('A factor set bound to one market and universe') }}</span>
        <button class="btn btn-primary btn-sm" @click="openCreate">+ {{ t('New pool') }}</button>
      </div>

      <div class="sub pool-metric-note">{{ t('List metrics are member-weighted; open a pool for its combined IC after normalization and weights.') }}</div>

      <AsyncState
        :loading="loading"
        :error="error"
        :empty="!loading && !pools.length"
        :empty-text="t('No factor pools yet.')"
        :retry="load"
      >
        <div class="table-scroll">
          <table class="af">
            <thead>
              <tr>
                <th>{{ t('Name') }}</th>
                <th class="col-optional">{{ t('Scope') }}</th>
                <th class="num">{{ t('Members') }}</th>
                <th class="num">{{ t('Member IC') }}</th>
                <th class="num">{{ t('ICIR') }}</th>
                <th class="num">{{ t('Pos Ratio') }}</th>
                <th class="num">{{ t('Days') }}</th>
                <th class="num col-optional">{{ t('Version') }}</th>
                <th class="col-optional">{{ t('Updated') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="pool in pools" :key="pool.pool_id" class="row-click" @click="openDetail(pool)">
                <td>
                  <div>{{ pool.name }}</div>
                  <div class="sub">{{ pool.description || '—' }}</div>
                </td>
                <td class="mono col-optional">{{ pool.market }} · {{ pool.universe }} · {{ pool.interval }}</td>
                <td class="num">
                  {{ pool.enabled_count ?? pool.member_count ?? 0 }}
                  <span v-if="pool.member_count && pool.enabled_count !== pool.member_count" class="sub">/ {{ pool.member_count }}</span>
                </td>
                <td class="num" :class="(pool.member_ic_mean ?? 0) >= 0 ? 'pos' : 'neg'" :title="t('Weighted member IC; combined pool IC is in the detail view')">{{ fmtNum(pool.member_ic_mean, 4) }}</td>
                <td class="num">{{ fmtNum(pool.member_ic_ir, 4) }}</td>
                <td class="num">{{ fmtPct(pool.member_ic_positive_ratio) }}</td>
                <td class="num">{{ pool.member_ic_days ?? '—' }}</td>
                <td class="num col-optional">v{{ pool.current_version }}</td>
                <td class="mono col-optional">{{ formatDate(pool.updated_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </AsyncState>
    </div>

    <FactorPoolEditor
      v-if="editorOpen"
      :pool="editing"
      @close="editorOpen = false"
      @saved="saved"
    />
  </div>
</template>

<style scoped>
.row-click { cursor: pointer; }
.pool-metric-note { margin: 2px 0 8px; }
.row-click:hover { background: var(--hover); }
</style>
