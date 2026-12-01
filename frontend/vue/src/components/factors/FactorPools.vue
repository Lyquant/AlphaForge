<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import WorkbenchLayout from '../WorkbenchLayout.vue'
import FactorPoolBrowser from './FactorPoolBrowser.vue'
import FactorPoolDetail from './FactorPoolDetail.vue'
import FactorPoolEditor from './FactorPoolEditor.vue'
import { t } from '../../i18n'
import { useLastEntity } from '../../composables'
import {
  factorPoolsApi,
  type FactorPool,
  type PoolEvaluation,
} from '../../services/factorPools'
import { useToast } from '../../stores/toast'

const route = useRoute()
const router = useRouter()
const { addToast } = useToast()
const { last: lastPool, remember: rememberPool, clear: clearLastPool } = useLastEntity('pool')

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
    if (!selectedId.value && pools.value.length) {
      const candidate = [lastPool.value, pools.value[0]?.pool_id].find(
        id => id && pools.value.some(pool => pool.pool_id === id),
      )
      const pool = pools.value.find(item => item.pool_id === candidate)
      if (pool) openDetail(pool)
    }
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
    void closeDetail()
  } finally {
    detailLoading.value = false
  }
}

function openDetail(pool: FactorPool) {
  rememberPool(pool.pool_id)
  if (selectedId.value === pool.pool_id) {
    void loadDetail(pool.pool_id)
    return
  }
  void router.replace({ query: { ...route.query, pool: pool.pool_id } })
}

async function closeDetail() {
  clearLastPool()
  const query = { ...route.query }
  delete query.pool
  await router.replace({ query })
}

function openCreate() {
  editing.value = null
  editorOpen.value = true
}

async function openEdit(pool: FactorPool) {
  try {
    const res: any = await factorPoolsApi.get(pool.pool_id)
    editing.value = res.pool as FactorPool
  } catch {
    editing.value = pool
  }
  editorOpen.value = true
}

async function saved(pool: FactorPool) {
  editorOpen.value = false
  editing.value = null
  await load()
  openDetail(pool)
}

async function refreshDetail() {
  if (!selectedId.value) return
  await load()
  await loadDetail(selectedId.value)
}

async function remove(pool: FactorPool) {
  if (!window.confirm(t('Delete the factor pool "{name}"?', { name: pool.name }))) return
  try {
    await factorPoolsApi.remove(pool.pool_id)
    if (selectedId.value === pool.pool_id) clearLastPool()
    await closeDetail()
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

watch(selectedId, (id) => { void loadDetail(id) }, { immediate: true })
onMounted(load)
</script>

<template>
  <div>
    <WorkbenchLayout
      browser-label="Factor pools"
      flush
    >
      <template #browser>
        <FactorPoolBrowser
          :pools="pools"
          :loading="loading"
          :error="error"
          :selected-id="selectedId"
          @select="openDetail"
          @create="openCreate"
          @retry="load"
        />
      </template>

      <template #canvas>
        <FactorPoolDetail
          v-if="selectedId && detail"
          :pool="detail"
          :evaluation="evaluation"
          :loading="detailLoading"
          @edit="openEdit"
          @delete="remove"
          @restore="restore"
          @create-strategy="createStrategy"
          @refresh="refreshDetail"
        />
        <div v-else-if="selectedId && detailLoading" class="card pool-canvas-empty">
          <div class="placeholder"><p>{{ t('Loading the factor pool…') }}</p></div>
        </div>
        <div v-else class="card pool-canvas-empty">
          <h3>{{ t('Select a factor pool') }}</h3>
          <p class="sub">{{ t('Pick a pool from the list to see its combined IC, members and versions, or create a new one.') }}</p>
          <button class="btn btn-sm btn-primary" @click="openCreate">+ {{ t('New pool') }}</button>
        </div>
      </template>
    </WorkbenchLayout>

    <FactorPoolEditor
      v-if="editorOpen"
      :pool="editing"
      @close="editorOpen = false"
      @saved="saved"
    />
  </div>
</template>

<style scoped>
.pool-canvas-empty { padding: 28px 20px; text-align: center; }
</style>
