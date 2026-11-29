import { computed, onUnmounted, ref } from 'vue'

// A workbench owns the whole window frame: its list column runs from the top
// edge to the bottom, and the module bar sits over the canvas only. The shell
// hides its own bar while one is mounted, so the flag is shared here rather
// than threaded through every page.
const depth = ref(0)

export const workbenchActive = computed(() => depth.value > 0)

export function useWorkbenchFrame() {
  depth.value += 1
  onUnmounted(() => {
    depth.value = Math.max(0, depth.value - 1)
  })
}
