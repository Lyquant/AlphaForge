import { computed, onUnmounted, watch } from 'vue'
import { workspaceApi } from '../services/workspace'
import { useChartsStore } from '../stores/charts'
import { useStrategyTabsStore } from '../stores/strategyTabs'

/**
 * Keep the open sessions on the server, not only in this browser.
 *
 * localStorage stays the synchronous cache the stores read on boot; this
 * composable then adopts the project's workspace record (so a desktop shell and
 * the browser show the same session list) and writes changes back, debounced
 * and conditional on `rev` so two windows cannot silently clobber each other.
 */
export function useWorkspaceSync() {
  const tabs = useStrategyTabsStore()
  const charts = useChartsStore()
  tabs.init()
  charts.init()

  let rev = 0
  let lastWritten = ''
  let timer: number | undefined
  let applying = false

  const snapshot = computed(() =>
    JSON.stringify({ strategyTabs: tabs.snapshot(), charts: charts.snapshot() }),
  )

  async function load() {
    try {
      const res: any = await workspaceApi.get()
      rev = Number(res?.rev || 0)
      if (res?.rev && res.state) {
        applying = true
        tabs.hydrate(res.state.strategyTabs)
        charts.hydrate(res.state.charts)
        applying = false
        lastWritten = snapshot.value
      } else {
        // First client on this project: seed the record from the local cache.
        void push()
      }
    } catch {
      // Offline or unauthenticated: the local cache is the workspace.
    }
  }

  async function write(body: string, currentRev: number) {
    const res: any = await workspaceApi.put(JSON.parse(body), currentRev)
    rev = Number(res?.rev || currentRev + 1)
    lastWritten = body
  }

  async function push() {
    if (applying) return
    const body = snapshot.value
    if (body === lastWritten) return
    try {
      await write(body, rev)
    } catch (error: any) {
      if (error?.response?.status !== 409) return
      // Another window wrote first; take its rev and try once more.
      try {
        const fresh: any = await workspaceApi.get()
        rev = Number(fresh?.rev || 0)
        await write(body, rev)
      } catch {
        // Keep the local state; the next change retries.
      }
    }
  }

  watch(snapshot, () => {
    if (applying) return
    if (timer) window.clearTimeout(timer)
    timer = window.setTimeout(() => void push(), 600)
  })

  onUnmounted(() => {
    if (timer) window.clearTimeout(timer)
  })

  void load()
}
