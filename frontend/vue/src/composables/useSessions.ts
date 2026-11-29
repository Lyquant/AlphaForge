import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { t } from '../i18n'
import { useChartsStore, type ChartTab } from '../stores/charts'
import { useMarketsStore } from '../stores/markets'
import { BROWSE_TAB_ID, useStrategyTabsStore } from '../stores/strategyTabs'
import { canLeaveTab } from './useTabGuard'

/**
 * Open work as sessions.
 *
 * A strategy workbench and a chart are both long-lived pieces of work, so they
 * are listed together in the sidebar instead of as a tab strip over the canvas.
 * The URL stays the source of truth (`?id=` / `?chart=`); these rows are only a
 * view of the two tab stores.
 */
export type SessionKind = 'strategy' | 'chart'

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
  code: 'Source & versions',
  instances: 'Deployments',
  logs: 'Activity',
}

function chartQuery(tab: ChartTab): Record<string, string> {
  const query: Record<string, string> = {
    chart: tab.id,
    market: tab.market,
    interval: tab.interval,
  }
  if (tab.symbol) query.symbol = tab.symbol
  return query
}

export function useSessions() {
  const route = useRoute()
  const router = useRouter()
  const charts = useChartsStore()
  const tabs = useStrategyTabsStore()
  const markets = useMarketsStore()
  charts.init()
  tabs.init()

  // The route decides which session is on screen; a bare `/strategies` still
  // falls back to the stored active tab, exactly as the shell does.
  const activeStrategyId = computed(() =>
    String(route.name || '') === 'Strategies'
      ? String(route.query.id || tabs.activeId || '')
      : '',
  )
  const activeChartId = computed(() =>
    String(route.name || '') === 'Markets'
      ? String(route.query.chart || charts.activeId || '')
      : '',
  )

  const strategyRows = computed<SessionRow[]>(() =>
    tabs.tabs.map((tab) => ({
      key: `strategy:${tab.id}`,
      kind: 'strategy',
      id: tab.id,
      label: tab.id === BROWSE_TAB_ID ? t('Open a strategy') : tab.label || tab.id,
      meta: tab.id === BROWSE_TAB_ID ? t('Browse') : t(DETAIL_LABELS[tab.tab] || 'Overview'),
      agent: tab.origin === 'agent',
      active: tab.id === activeStrategyId.value,
    })),
  )

  const chartRows = computed<SessionRow[]>(() =>
    charts.tabs.map((tab) => ({
      key: `chart:${tab.id}`,
      kind: 'chart',
      id: tab.id,
      label: tab.symbol || t('Chart'),
      meta: [markets.market(tab.market)?.label || tab.market, tab.interval]
        .filter(Boolean)
        .join(' · '),
      agent: false,
      active: tab.id === activeChartId.value,
    })),
  )

  const groups = computed<SessionGroup[]>(() => [
    {
      kind: 'strategy',
      label: t('Strategies'),
      addLabel: t('Open a strategy'),
      rows: strategyRows.value,
    },
    { kind: 'chart', label: t('Charts'), addLabel: t('New chart'), rows: chartRows.value },
  ])

  const total = computed(() => strategyRows.value.length + chartRows.value.length)

  /** The session the canvas is showing, used by the module bar's title. */
  const activeSession = computed<SessionRow | null>(
    () => [...strategyRows.value, ...chartRows.value].find((row) => row.active) || null,
  )

  function open(row: SessionRow) {
    if (row.active || !canLeaveTab()) return
    if (row.kind === 'strategy') {
      const tab = tabs.tabs.find((item) => item.id === row.id)
      if (!tab) return
      tabs.activate(tab.id)
      const query: Record<string, string> = { id: tab.id }
      if (tab.tab) query.tab = tab.tab
      void router.push({ path: '/strategies', query })
      return
    }
    const chart = charts.tabs.find((item) => item.id === row.id)
    if (!chart) return
    charts.activate(chart.id)
    void router.push({ path: '/markets', query: chartQuery(chart) })
  }

  function create(kind: SessionKind) {
    if (!canLeaveTab()) return
    if (kind === 'strategy') {
      // A new session opens on the strategy list; picking a row (or creating a
      // blank strategy) turns that same session into the workbench.
      void router.push({ path: '/strategies', query: { id: BROWSE_TAB_ID } })
      return
    }
    const tab = charts.create()
    void router.push({ path: '/markets', query: chartQuery(tab) })
  }

  /** A chart always keeps one session; a strategy session can all be closed. */
  function canClose(row: SessionRow) {
    return row.kind === 'strategy' || charts.tabs.length > 1
  }

  function close(row: SessionRow) {
    if (!canClose(row) || !canLeaveTab()) return
    if (row.kind === 'strategy') {
      const next = tabs.close(row.id)
      if (row.active) {
        void router.push({ path: '/strategies', query: next ? { id: next } : {} })
      }
      return
    }
    const next = charts.remove(row.id)
    if (!row.active || !next) return
    const chart = charts.tabs.find((item) => item.id === next)
    if (chart) void router.push({ path: '/markets', query: chartQuery(chart) })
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
