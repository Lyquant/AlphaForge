<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import AfModal from '../AfModal.vue'
import { t } from '../../i18n'
import { indicatorsApi } from '../../services/indicators'
import type {
  TradingViewCatalog,
  TradingViewScript,
  TradingViewScriptMeta,
} from '../../services/indicators'
import { useToast } from '../../stores/toast'

const emit = defineEmits<{
  close: []
  add: [payload: { key: string; name: string; author: string; portKey: string }]
}>()

const { addToast } = useToast()
const catalog = ref<TradingViewCatalog | null>(null)
const loading = ref(false)
const query = ref('')
const activeList = ref('top')
const detail = ref<TradingViewScript | null>(null)
const detailLoading = ref(false)

const lists = computed(() => catalog.value?.lists || [])

const rows = computed<TradingViewScriptMeta[]>(() => {
  const needle = query.value.trim().toLowerCase()
  const list = lists.value.find(item => item.key === activeList.value) || lists.value[0]
  const source = list?.scripts || []
  if (!needle) return source
  return source.filter(item =>
    [item.name, item.author, item.key, item.short_name].join(' ').toLowerCase().includes(needle),
  )
})

async function load() {
  loading.value = true
  try {
    catalog.value = (await indicatorsApi.tradingview()) as unknown as TradingViewCatalog
    if (catalog.value?.lists.length) activeList.value = catalog.value.lists[0].key
  } catch (e: any) {
    addToast(e?.response?.data?.detail || t('Could not load the TradingView library'), 'error')
  } finally {
    loading.value = false
  }
}

async function selectRow(row: TradingViewScriptMeta) {
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = (await indicatorsApi.tradingviewScript(row.key)) as unknown as TradingViewScript
  } catch {
    detail.value = null
  } finally {
    detailLoading.value = false
  }
}

function add(row: TradingViewScriptMeta) {
  if (!row.computable || !row.port_key) return
  emit('add', {
    key: row.key,
    name: row.name,
    author: row.author,
    portKey: row.port_key,
  })
}

onMounted(() => {
  void load()
})
</script>

<template>
  <AfModal :title="t('TradingView library')" size="lg" @close="emit('close')">
    <div class="tv-toolbar">
      <input
        v-model="query"
        class="param-input wide"
        :placeholder="t('Search the captured TradingView scripts')"
      />
      <div class="tv-lists">
        <button
          v-for="list in lists"
          :key="list.key"
          class="chip-btn"
          :class="{ active: activeList === list.key }"
          @click="activeList = list.key"
        >
          {{ list.label }} · {{ list.count }}
        </button>
      </div>
    </div>

    <div v-if="loading" class="sub">{{ t('Loading…') }}</div>
    <div v-else class="tv-body">
      <div class="tv-list">
        <button
          v-for="row in rows"
          :key="row.key"
          class="tv-row"
          :class="{ selected: detail?.key === row.key }"
          @click="selectRow(row)"
        >
          <span class="tv-name">{{ row.name }}</span>
          <span class="tv-author">{{ row.author }}</span>
          <span class="badge" :class="row.computable ? 'green' : 'gray'">
            {{ row.computable ? t('Chartable') : t('Reference') }}
          </span>
        </button>
        <div v-if="!rows.length" class="sub">{{ t('Nothing matches this search.') }}</div>
      </div>

      <div class="tv-detail">
        <div v-if="!detail && !detailLoading" class="sub">
          {{ t('Pick a script to read its Pine source.') }}
        </div>
        <div v-else-if="detailLoading" class="sub">{{ t('Loading…') }}</div>
        <template v-else-if="detail">
          <div class="tv-detail-head">
            <div>
              <div class="tv-title">{{ detail.name }}</div>
              <div class="sub">{{ detail.author }} · {{ detail.lists.join(', ') }}</div>
            </div>
            <button
              v-if="detail.computable && detail.port_key"
              class="btn btn-sm btn-primary"
              @click="add(detail)"
            >
              {{ t('Add to chart') }}
            </button>
            <span v-else class="badge gray">{{ t('Reference only') }}</span>
          </div>
          <pre v-if="detail.pine_source" class="tv-source mono">{{ detail.pine_source }}</pre>
          <div v-else class="sub">{{ t('Only metadata was captured for this built-in script.') }}</div>
        </template>
      </div>
    </div>

    <template #footer>
      <span class="sub">
        {{ t('Captured from TradingView; community scripts are reference-only unless a port exists.') }}
      </span>
      <button class="btn btn-sm" @click="emit('close')">{{ t('Close') }}</button>
    </template>
  </AfModal>
</template>

<style scoped>
.tv-toolbar { display: flex; flex-direction: column; gap: 8px; margin-bottom: 8px; }
.tv-lists { display: flex; flex-wrap: wrap; gap: 6px; }
.chip-btn { border: 1px solid var(--border); background: transparent; border-radius: 99px; padding: 2px 9px; font-size: 11px; color: var(--text2); cursor: pointer; }
.chip-btn.active { border-color: var(--primary); color: var(--primary); }
.tv-body { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr); gap: 10px; max-height: 56vh; }
.tv-list { overflow: auto; display: flex; flex-direction: column; gap: 2px; }
.tv-row { display: flex; align-items: center; gap: 8px; padding: 4px 6px; border: 1px solid transparent; border-radius: 5px; background: transparent; color: var(--text); font-size: 11px; cursor: pointer; text-align: left; }
.tv-row:hover, .tv-row.selected { background: var(--hover); border-color: var(--border); }
.tv-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tv-author { font-size: 10px; color: var(--text2); white-space: nowrap; }
.tv-detail { overflow: auto; border-left: 1px solid var(--border); padding-left: 10px; }
.tv-detail-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; margin-bottom: 6px; }
.tv-title { font-size: 12px; font-weight: 600; }
.tv-source { white-space: pre-wrap; font-size: 10px; line-height: 1.5; background: #0f172a; color: #e2e8f0; padding: 8px; border-radius: 6px; margin: 0; }
</style>
