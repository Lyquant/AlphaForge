import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { t } from '../i18n'
import { BROWSE_TAB_ID, useStrategyTabsStore } from '../stores/strategyTabs'
import { canLeaveTab } from './useTabGuard'

/**
 * Open work as sessions.
 *
 * A session is a research project: one strategy, one conversation. A chart is
 * an object inside a project (or a page tool on /markets), never a session of
 * its own — otherwise one piece of research would own two chats and two
 * memory scopes.
 */
export type SessionKind = 'strategy'

export interface SessionRow {
  key: string
  kind: SessionKind
  id: string
  label: string
  meta: string
  agent: boolean
  active: boolean
}

export interface SessionGroup {
  kind: SessionKind
  label: string
  addLabel: string
  rows: SessionRow[]
}

const DETAIL_LABELS: Record<string, string> = {
  overview: 'Overview',
  backtest: 'Backtests',
  code: 'Source code',
  instances: 'Deployments',
  logs: 'Activity',
}

export function useSessions() {
  const route = useRoute()
  const router = useRouter()
  const tabs = useStrategyTabsStore()
  tabs.init()

  // The route decides which session is on screen; a bare `/strategies` still
  // falls back to the stored active tab, exactly as the shell does.
  const activeStrategyId = computed(() =>
    String(route.name || '') === 'Strategies'
      ? String(route.query.id || tabs.activeId || '')
      : '',
  )

  const strategyRows = computed<SessionRow[]>(() =>
    tabs.tabs.map((tab) => ({
      key: `strategy:${tab.id}`,
      kind: 'strategy' as const,
      id: tab.id,
      label: tab.id === BROWSE_TAB_ID ? t('Open a strategy') : tab.label || tab.id,
      meta: tab.id === BROWSE_TAB_ID ? t('Browse') : t(DETAIL_LABELS[tab.tab] || 'Overview'),
      agent: tab.origin === 'agent',
      active: tab.id === activeStrategyId.value,
    })),
  )

  const groups = computed<SessionGroup[]>(() => [
    {
      kind: 'strategy',
      label: t('Strategies'),
      addLabel: t('Open a strategy'),
      rows: strategyRows.value,
    },
  ])

  const total = computed(() => strategyRows.value.length)

  /** The session the canvas is showing, used by the module bar's title. */
  const activeSession = computed<SessionRow | null>(
    () => strategyRows.value.find((row) => row.active) || null,
  )

  function open(row: SessionRow) {
    if (row.active || !canLeaveTab()) return
    const tab = tabs.tabs.find((item) => item.id === row.id)
    if (!tab) return
    tabs.activate(tab.id)
    const query: Record<string, string> = { id: tab.id }
    if (tab.tab) query.tab = tab.tab
    void router.push({ path: '/strategies', query })
  }

  function create() {
    if (!canLeaveTab()) return
    // A new session opens on the strategy list; picking a row (or creating a
    // blank strategy) turns that same session into the workbench.
    void router.push({ path: '/strategies', query: { id: BROWSE_TAB_ID } })
  }

  /** A strategy session can always be closed; the shell returns to the list. */
  function canClose(_row: SessionRow) {
    return true
  }

  function close(row: SessionRow) {
    if (!canLeaveTab()) return
    const next = tabs.close(row.id)
    if (row.active) {
      void router.push({ path: '/strategies', query: next ? { id: next } : {} })
    }
  }

  return {
    groups,
    total,
    activeSession,
    open,
    create,
    close,
    canClose,
  }
}
