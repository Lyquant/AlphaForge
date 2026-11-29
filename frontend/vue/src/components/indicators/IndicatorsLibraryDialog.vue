<script setup lang="ts">
import { computed, ref } from 'vue'
import AfModal from '../AfModal.vue'
import { t } from '../../i18n'
import type { IndicatorDef } from '../../types'

const props = defineProps<{
  catalog: IndicatorDef[]
  categories: { key: string; label: string }[]
  activeKeys: string[]
  customTotal: number
  initialTab?: 'all' | 'indicators' | 'custom'
}>()

const emit = defineEmits<{
  close: []
  addIndicator: [key: string]
  createCustom: []
  manageIndicators: []
  openTradingView: []
}>()

const FAV_KEY = 'alphaforge.indicators.favorites'
const RECENT_KEY = 'alphaforge.indicators.recent'

function loadList(key: string): string[] {
  try {
    const raw = JSON.parse(localStorage.getItem(key) || '[]')
    return Array.isArray(raw) ? raw.filter((item) => typeof item === 'string') : []
  } catch {
    return []
  }
}

function saveList(key: string, value: string[]) {
  try {
    localStorage.setItem(key, JSON.stringify(value.slice(0, 24)))
  } catch {
    /* storage can be unavailable */
  }
}

const tab = ref<'all' | 'indicators' | 'custom'>(props.initialTab || 'all')
const query = ref('')
const category = ref('')
const favorites = ref<string[]>(loadList(FAV_KEY))
const recents = ref<string[]>(loadList(RECENT_KEY))

const categoryOptions = computed(() => {
  const seen = new Map<string, string>()
  for (const item of props.catalog) {
    if (seen.has(item.category)) continue
    const row = props.categories.find((entry) => entry.key === item.category)
    seen.set(item.category, row?.label || item.category)
  }
  return [...seen.entries()].map(([key, label]) => ({ key, label }))
})

function categoryLabel(key: string) {
  if (!key) return t('All')
  return props.categories.find((entry) => entry.key === key)?.label || key
}

function isCustom(item: IndicatorDef) {
  return Boolean(item.custom) || item.source === 'python' || item.key.startsWith('custom:')
}

const filtered = computed(() => {
  const needle = query.value.trim().toLowerCase()
  return props.catalog
    .filter((item) => {
      if (tab.value === 'custom' && !isCustom(item)) return false
      if (tab.value === 'indicators' && isCustom(item)) return false
      if (category.value && item.category !== category.value) return false
      if (!needle) return true
      return [item.label, item.key, item.description, item.formula, item.category]
        .join(' ')
        .toLowerCase()
        .includes(needle)
    })
    .sort((a, b) => {
      const fav = Number(favorites.value.includes(b.key)) - Number(favorites.value.includes(a.key))
      if (fav) return fav
      return `${a.category}:${a.label}`.localeCompare(`${b.category}:${b.label}`)
    })
})

const recentDefs = computed(() =>
  recents.value
    .map((key) => props.catalog.find((item) => item.key === key))
    .filter((item): item is IndicatorDef => Boolean(item))
    .slice(0, 8),
)

function countActive(key: string) {
  return props.activeKeys.filter((item) => item === key).length
}

function addIndicator(key: string) {
  emit('addIndicator', key)
  recents.value = [key, ...recents.value.filter((item) => item !== key)].slice(0, 12)
  saveList(RECENT_KEY, recents.value)
}

function toggleFavorite(key: string) {
  favorites.value = favorites.value.includes(key)
    ? favorites.value.filter((item) => item !== key)
    : [...favorites.value, key]
  saveList(FAV_KEY, favorites.value)
}

</script>

<template>
  <AfModal :title="t('Indicators')" size="lg" @close="emit('close')">
    <div class="library-top">
      <input
        v-model="query"
        class="param-input wide"
        :placeholder="t('Search indicators')"
        autofocus
      />
      <div class="library-tabs">
        <button class="tab-btn" :class="{ active: tab === 'all' }" @click="tab = 'all'">
          {{ t('All indicators') }}
        </button>
        <button class="tab-btn" :class="{ active: tab === 'indicators' }" @click="tab = 'indicators'">
          {{ t('Built-in') }}
        </button>
        <button class="tab-btn" :class="{ active: tab === 'custom' }" @click="tab = 'custom'">
          {{ t('My indicators') }}
        </button>
      </div>
    </div>

    <div v-if="!query" class="quick-row">
      <span class="sub">{{ t('Favorites') }}</span>
      <span v-if="!favorites.length" class="sub">—</span>
      <button
        v-for="key in favorites"
        :key="`fav-${key}`"
        class="chip-btn"
        @click="addIndicator(key)"
      >
        ★ {{ catalog.find((item) => item.key === key)?.label || key }}
      </button>
    </div>

    <div v-if="!query && recentDefs.length" class="quick-row">
      <span class="sub">{{ t('Recent') }}</span>
      <button
        v-for="item in recentDefs"
        :key="`recent-${item.key}`"
        class="chip-btn"
        @click="addIndicator(item.key)"
      >
        {{ item.label }}
      </button>
    </div>

    <div class="category-row">
      <button class="chip-btn" :class="{ active: !category }" @click="category = ''">
        {{ t('All') }}
      </button>
      <button
        v-for="item in categoryOptions"
        :key="item.key"
        class="chip-btn"
        :class="{ active: category === item.key }"
        @click="category = category === item.key ? '' : item.key"
      >
        {{ t(item.label) }}
      </button>
    </div>

    <div class="library-body">
      <div v-if="!filtered.length" class="sub">{{ t('Nothing matches this search.') }}</div>
      <div v-for="item in filtered" :key="item.key" class="library-row">
        <button
          class="star"
          :class="{ on: favorites.includes(item.key) }"
          :title="t('Favorite')"
          @click="toggleFavorite(item.key)"
        >
          {{ favorites.includes(item.key) ? '★' : '☆' }}
        </button>
        <div class="row-text">
          <div class="row-title">
            {{ item.label }}
            <span class="badge gray">{{ categoryLabel(item.category) }}</span>
            <span class="badge">{{ item.panel === 'overlay' ? t('Overlay on price') : t('Own panel') }}</span>
            <span v-if="isCustom(item)" class="badge amber">{{ t('Custom') }}</span>
          </div>
          <div class="sub">{{ item.description || item.formula }}</div>
        </div>
        <button class="btn btn-xs" @click="addIndicator(item.key)">
          {{ countActive(item.key) ? t('Add again') : t('Add') }}
          <span v-if="countActive(item.key)" class="sub">×{{ countActive(item.key) }}</span>
        </button>
      </div>
    </div>

    <template #footer>
      <span class="sub">{{ customTotal }} {{ t('custom indicators') }}</span>
      <button class="btn btn-sm" @click="emit('openTradingView')">{{ t('TradingView library') }}</button>
      <button class="btn btn-sm" @click="emit('manageIndicators')">{{ t('Manage indicators') }}</button>
      <button class="btn btn-sm" @click="emit('createCustom')">{{ t('Create custom indicator') }}</button>
      <button class="btn btn-sm" @click="emit('close')">{{ t('Close') }}</button>
    </template>
  </AfModal>
</template>

<style scoped>
.library-top { display: flex; flex-direction: column; gap: 8px; }
.library-tabs { display: flex; gap: 4px; }
.tab-btn { border: none; background: transparent; padding: 4px 10px; border-radius: 5px; font-size: 12px; color: var(--text2); cursor: pointer; }
.tab-btn.active { background: var(--primary); color: #fff; }
.quick-row, .category-row { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-top: 8px; }
.chip-btn { border: 1px solid var(--border); background: transparent; border-radius: 99px; padding: 2px 9px; font-size: 11px; color: var(--text2); cursor: pointer; }
.chip-btn.active, .chip-btn:hover { border-color: var(--primary); color: var(--primary); }
.library-body { margin-top: 8px; display: flex; flex-direction: column; gap: 4px; max-height: 52vh; overflow: auto; }
.library-row { display: flex; align-items: center; gap: 10px; padding: 6px 8px; border-radius: 6px; }
.library-row:hover { background: var(--hover); }
.star { border: none; background: transparent; color: var(--text2); font-size: 15px; cursor: pointer; padding: 0 2px; }
.star.on { color: #f59e0b; }
.row-text { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
.row-title { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 12px; }
</style>
