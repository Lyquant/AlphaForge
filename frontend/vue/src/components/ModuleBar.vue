<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { t } from '../i18n'
import {
  isSessionRoute,
  moduleForRoute,
  visiblePageKeyForRoute,
  visiblePages,
  type Page,
} from '../navigation'
import SidebarToggleIcon from './SidebarToggleIcon.vue'
import { useDrawerStore } from '../stores/drawer'

const route = useRoute()
const router = useRouter()
const drawer = useDrawerStore()

const module = computed(() => moduleForRoute(route))
const pages = computed(() => visiblePages(module.value))
const activeKey = computed(() => visiblePageKeyForRoute(route))
const activePage = computed(() => pages.value.find(page => page.key === activeKey.value) || null)

const isSettings = computed(() => module.value.key === 'Settings')
const showPageTabs = computed(
  () => !isSettings.value && pages.value.length > 1,
)
const drawerAvailable = computed(
  () => Boolean(drawer.listTitle) || (isSettings.value && pages.value.length > 1),
)
const title = computed(() => activePage.value?.label || module.value.label)

// A session page (a chart, a strategy) renders its own header — the artifact's
// name, views and actions — so the shell bar would be a second band saying the
// same thing. Only page modules keep it.
const hidden = computed(() => isSessionRoute(route))

const CONTEXT_KEYS = ['market', 'universe', 'interval', 'mode', 'symbol']

function openPage(page: Page) {
  const [path, search = ''] = page.path.split('?')
  const query: Record<string, string> = {}
  new URLSearchParams(search).forEach((value, key) => {
    query[key] = value
  })
  if (path === route.path) {
    for (const key of CONTEXT_KEYS) {
      if (query[key] === undefined && route.query[key] !== undefined) {
        query[key] = String(route.query[key])
      }
    }
  }
  void router.push({ path, query })
}
</script>

<template>
  <div v-if="!hidden" class="modulebar">
    <button
      v-if="drawerAvailable && !drawer.open"
      class="modulebar-menu"
      :title="t('Show panel')"
      :aria-label="t('Show panel')"
      @click="drawer.toggle()"
    >
      <SidebarToggleIcon />
    </button>

    <span v-if="!showPageTabs" class="modulebar-title">{{ t(title) }}</span>

    <nav v-if="showPageTabs" class="modulebar-tabs" :aria-label="t(module.label)">
      <button
        v-for="page in pages"
        :key="page.key"
        class="modulebar-tab"
        :class="{ active: page.key === activeKey }"
        @click="openPage(page)"
      >
        {{ t(page.label) }}
      </button>
    </nav>
  </div>
</template>

<style scoped>
.modulebar {
  height: var(--modulebar-h);
  flex: 0 0 var(--modulebar-h);
  display: flex;
  align-items: center;
  gap: 10px;
  /* Right side is reserved for the shell's notification/language cluster. */
  padding: 0 100px 0 16px;
  background: var(--card);
  border-bottom: 1px solid var(--border);
  min-width: 0;
}
.modulebar-title {
  display: flex;
  align-items: baseline;
  gap: 7px;
  min-width: 0;
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
  letter-spacing: 0.01em;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.modulebar-menu {
  width: 24px;
  height: 24px;
  flex: none;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--text2);
  cursor: pointer;
}
.modulebar-menu:hover { background: var(--hover); color: var(--text); }
.modulebar-tabs {
  display: flex;
  align-items: stretch;
  gap: 2px;
  height: 100%;
  min-width: 0;
  overflow-x: auto;
  scrollbar-width: none;
}
.modulebar-tabs::-webkit-scrollbar {
  display: none;
}
.modulebar-tab {
  border: none;
  background: transparent;
  color: var(--text2);
  font-size: 12px;
  padding: 0 10px;
  cursor: pointer;
  border-bottom: 2px solid transparent;
  white-space: nowrap;
}
.modulebar-tab:hover {
  color: var(--text);
  background: var(--hover);
}
.modulebar-tab.active {
  color: var(--primary);
  border-bottom-color: var(--primary);
  font-weight: 600;
}
@media (max-width: 768px) {
  .modulebar {
    padding: 0 92px 0 10px;
    gap: 6px;
  }
  .modulebar-title {
    font-size: 11px;
  }
  .modulebar-tab {
    padding: 0 8px;
    font-size: 11px;
  }
}
</style>
