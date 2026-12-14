<script setup lang="ts">
import { computed, onMounted, onUnmounted, useSlots, watch } from 'vue'
import { useWorkbenchFrame } from '../composables/useWorkbenchFrame'
import { useDrawerStore } from '../stores/drawer'

useWorkbenchFrame()

const props = withDefaults(
  defineProps<{
    browserLabel?: string
    /** Set false to leave the drawer to something else (a session's assistant). */
    browser?: boolean
    fill?: boolean
    flush?: boolean
  }>(),
  {
    browserLabel: 'List',
    browser: true,
    fill: true,
    flush: false,
  },
)

const slots = useSlots()
const hasBrowser = computed(() => props.browser && Boolean(slots.browser))
const drawer = useDrawerStore()

// The list lives in the shell drawer, not in the page: the page keeps owning
// its data and rendering, the teleport moves the markup into the middle column.
// A page whose drawer is filled by a child (the per-tab assistant) passes no
// browser slot, and this layout must then leave that title alone.
let registered = false

function register() {
  if (hasBrowser.value) {
    drawer.setList(props.browserLabel)
    registered = true
  } else if (registered) {
    drawer.clearList()
    registered = false
  }
}

onMounted(register)
watch([() => props.browserLabel, () => props.browser], register)
onUnmounted(() => {
  // Only clear the title this layout registered; a newer page may already own it.
  if (registered && drawer.listTitle === props.browserLabel) drawer.clearList()
})
</script>

<template>
  <div
    class="workbench"
    :class="{ 'wb-fill': fill, 'wb-flush': flush }"
  >
    <Teleport v-if="hasBrowser" to="#af-drawer-list">
      <slot name="browser" />
    </Teleport>

    <div v-if="$slots.toolbar" class="wb-toolbar">
      <slot name="toolbar" />
    </div>

    <section class="wb-canvas">
      <slot name="canvas" />
    </section>
  </div>
</template>

<style scoped>
.workbench {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: auto minmax(0, 1fr);
  grid-template-areas:
    "toolbar"
    "canvas";
  gap: 0;
  align-items: stretch;
  min-height: 0;
}
.workbench.wb-fill {
  height: calc(100dvh - var(--modulebar-h));
  min-height: 420px;
}
/* A session page has no shell bar: the artifact header is the column's first
   row, so the workbench simply fills what is left of the content area. */
.content-session .workbench.wb-fill {
  height: 100%;
}
.workbench.wb-flush {
  margin: -16px;
}
.content-session .workbench.wb-flush {
  margin: 0;
}
.wb-toolbar {
  grid-area: toolbar;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 7px 12px;
  background: var(--card);
  border-bottom: 1px solid var(--border);
  min-width: 0;
}
.wb-canvas {
  grid-area: canvas;
  min-width: 0;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px;
}
@media (max-width: 900px) {
  .wb-canvas {
    padding: 8px;
  }
}
</style>
