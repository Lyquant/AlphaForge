/**
 * Composable for periodic polling with automatic cleanup.
 *
 * Replaces the 7+ instances of manual setInterval + onMounted/onUnmounted
 * boilerplate across views (Overview, LiveTrading, PaperTrading, SystemHealth,
 * ComputeMonitor, FactorMining, FactorRegistry).
 *
 * Usage:
 *   const { start, stop, isActive } = usePolling(loadData, 15000)
 *   onMounted(() => { loadData(); start() })
 *   onUnmounted(stop)
 */
import { ref, onMounted, onUnmounted } from 'vue'

export function usePolling(
  fn: () => void | Promise<void>,
  intervalMs: number,
  autoStart = false,
) {
  const isActive = ref(false)
  let timer: ReturnType<typeof setInterval> | null = null

  function start() {
    if (isActive.value) return
    isActive.value = true
    timer = setInterval(fn, intervalMs)
  }

  function stop() {
    isActive.value = false
    if (timer) {
      clearInterval(timer)
      timer = null
    }
  }

  function restart() {
    stop()
    start()
  }

  if (autoStart) {
    onMounted(start)
    onUnmounted(stop)
  }

  return { isActive, start, stop, restart }
}
