<script setup lang="ts">
import { computed, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { t } from '../i18n'
import {
  moduleForRoute,
  visiblePageKeyForRoute,
  visiblePages,
  type Page,
  type PageSection,
} from '../navigation'
import { iconPaths } from '../navigationIcons'
import { useDrawerStore } from '../stores/drawer'

const route = useRoute()
const router = useRouter()
const drawer = useDrawerStore()

const module = computed(() => moduleForRoute(route))
const pages = computed(() => visiblePages(module.value))
const activeKey = computed(() => visiblePageKeyForRoute(route))
const activePage = computed(() => pages.value.find(page => page.key === activeKey.value) || null)

// Entity modules publish their list into the drawer (teleport). Settings has no
// entity list, so the drawer falls back to its page menu.
const listMode = computed(() => Boolean(drawer.listTitle || drawer.chatTitle))
const menuMode = computed(
  () => !listMode.value && module.value.key === 'Settings' && pages.value.length > 1,
)
const available = computed(() => listMode.value || menuMode.value)
const shown = computed(() => available.value && drawer.open)
const title = computed(() => drawer.listTitle || drawer.chatTitle || module.value.label)
const subtitle = computed(() =>
  drawer.listTitle ? drawer.listSubtitle : drawer.chatSubtitle,
)

/** Section of the active page selected by `?view=`. */
const sectionKey = computed(() => {
  const page = activePage.value
  if (!page?.sections?.length) return ''
  const raw = String(route.query.view || '')
  if (page.key === 'Data') {
    if (!raw || raw === 'overview' || raw === 'sources') return 'overview'
    if (raw === 'catalog') return 'datasets'
  }
  if (page.key === 'Jobs' && !raw) return 'tasks'
  return raw || page.sections[0].key
})

const CONTEXT_KEYS = ['market', 'universe', 'interval', 'mode', 'symbol']

function narrow() {
  return typeof window !== 'undefined' && window.innerWidth <= 900
}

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
  if (narrow()) drawer.setOpen(false)
}

function openSection(page: Page, section: PageSection) {
  void router.push({ path: page.path, query: { view: section.key } })
  if (narrow()) drawer.setOpen(false)
}

let drag: { startX: number; width: number } | null = null

function startResize(event: PointerEvent) {
  event.preventDefault()
  drag = { startX: event.clientX, width: drawer.width }
  window.addEventListener('pointermove', onResizeMove)
  window.addEventListener('pointerup', endResize)
  window.addEventListener('pointercancel', endResize)
  document.body.classList.add('wb-resizing')
}

function onResizeMove(event: PointerEvent) {
  if (!drag) return
  drawer.setWidth(drag.width + (event.clientX - drag.startX))
}

function endResize() {
  if (!drag) return
  drag = null
  window.removeEventListener('pointermove', onResizeMove)
  window.removeEventListener('pointerup', endResize)
  window.removeEventListener('pointercancel', endResize)
  document.body.classList.remove('wb-resizing')
}

onUnmounted(endResize)
</script>

<template>
  <aside
    v-show="shown"
    class="page-drawer"
    :style="{ '--drawer-w': `${drawer.width}px` }"
    :aria-label="t(title)"
  >
    <div class="drawer-head">
      <span class="drawer-title">
        <span class="drawer-title-main">{{ t(title) }}</span>
        <span v-if="subtitle" class="drawer-title-kicker drawer-title-sub">
          {{ subtitle }}
        </span>
      </span>
    </div>

    <nav v-if="menuMode" class="drawer-nav">
      <template v-for="page in pages" :key="page.key">
        <button
          class="drawer-item"
          :class="{ active: page.key === activeKey }"
          @click="openPage(page)"
        >
          <svg width="15" height="15" viewBox="0 0 14 14" fill="none" aria-hidden="true">
            <path
              v-for="(d, i) in iconPaths(page.icon)"
              :key="i"
              :d="d"
              stroke="currentColor"
              stroke-width="1.2"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
          <span>{{ t(page.label) }}</span>
        </button>
        <div v-if="page.key === activeKey && page.sections?.length" class="drawer-sections">
          <button
            v-for="section in page.sections"
            :key="section.key"
            class="drawer-section"
            :class="{ active: section.key === sectionKey }"
            @click="openSection(page, section)"
          >
            {{ t(section.label) }}
          </button>
        </div>
      </template>
    </nav>

    <div id="af-drawer-body" class="drawer-body" v-show="listMode">
      <div id="af-drawer-list" class="drawer-pane-list"></div>
      <div id="af-drawer-chat" class="drawer-pane-chat"></div>
    </div>

    <span class="drawer-resize" :title="t('Resize')" aria-hidden="true" @pointerdown="startResize"></span>
  </aside>
</template>

<style scoped>
.page-drawer {
  width: var(--drawer-w);
  flex: 0 0 var(--drawer-w);
  height: 100vh;
  min-height: 0;
  display: flex;
  flex-direction: column;
  position: relative;
  background: var(--card);
  border-right: 1px solid var(--border);
}
.drawer-head {
  height: var(--modulebar-h);
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 10px 0 8px;
  border-bottom: 1px solid var(--border);
}
.drawer-title {
  display: flex;
  align-items: baseline;
  gap: 7px;
  min-width: 0;
  overflow: hidden;
}
.drawer-title-kicker {
  flex: none;
  color: var(--text2);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 0.02em;
}
/* The subtitle is context under the title (the strategy or symbol the panel
   belongs to), so it takes the small, muted treatment. */
.drawer-title-sub {
  min-width: 0;
  flex: 1 1 auto;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.drawer-title-main {
  flex: none;
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
/* Same control as the content toggle at the window's top-right. */
.drawer-collapse {
  width: 28px;
  height: 28px;
  flex: none;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text2);
  cursor: pointer;
}
.drawer-collapse:hover { background: var(--hover); color: var(--text); }
.drawer-collapse.active { color: var(--text); }
.drawer-nav {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px;
}
.drawer-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  /* Lists and the assistant transcript never scroll sideways: a long line
     wraps, and a narrow drawer shrinks its controls instead. */
  overflow-x: hidden;
  padding: 10px;
}
/* The entity list and the session's assistant share the drawer: the list is a
   compact explorer on top, the chat takes the rest. A module without a chat
   leaves the whole body to the list. */
.drawer-pane-list {
  flex: 0 0 auto;
  max-height: 50%;
  min-height: 0;
  overflow-y: auto;
}
.drawer-pane-chat {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
}
.drawer-pane-chat:empty { display: none; }
.drawer-body:not(:has(.drawer-pane-chat > *)) .drawer-pane-list {
  flex: 1 1 auto;
  max-height: none;
}
.drawer-pane-chat :deep(.assistant-panel) {
  width: 100%;
  height: 100%;
  margin: 0;
}
.drawer-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text2);
  font-size: 12px;
  text-align: left;
  padding: 7px 10px;
  cursor: pointer;
  white-space: nowrap;
}
.drawer-item:hover { background: var(--hover); color: var(--text); }
.drawer-item.active { background: var(--selected-bg); color: var(--primary); font-weight: 600; }
.drawer-item svg { flex: none; }
.drawer-sections {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: 2px 0 6px;
}
.drawer-section {
  width: 100%;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text2);
  font-size: 11.5px;
  text-align: left;
  padding: 5px 10px 5px 33px;
  cursor: pointer;
  white-space: nowrap;
}
.drawer-section:hover { background: var(--hover); color: var(--text); }
.drawer-section.active { color: var(--primary); font-weight: 600; }
.drawer-resize {
  position: absolute;
  top: 0;
  right: -4px;
  bottom: 0;
  width: 8px;
  z-index: 5;
  cursor: col-resize;
  touch-action: none;
}
.drawer-resize:hover { background: color-mix(in srgb, var(--primary) 18%, transparent); }
@media (max-width: 900px) {
  .page-drawer {
    position: fixed;
    left: var(--rail-w);
    top: 0;
    bottom: 0;
    width: 240px;
    z-index: 70;
    box-shadow: 12px 0 32px rgba(0, 0, 0, 0.18);
  }
  .drawer-resize { display: none; }
}
</style>
