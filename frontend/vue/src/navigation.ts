/** Module → submodule menu. The first-level rail and the middle menu both
 *  build from this list, so a new page is declared once. */
export interface PageSection {
  key: string
  label: string
}

export interface Page {
  key: string
  label: string
  path: string
  icon: string
  /** Hidden pages stay routable (deep links, search) but do not appear as
   *  module tabs; the module's first visible page stays highlighted. */
  hidden?: boolean
  /** Optional section heading in the sidebar; pages that share one group are
   *  listed under it instead of running together in a flat list. */
  group?: string
  /** Sub-sections of a page, listed under it in the page drawer and selected
   *  via `?view=<key>`. Use them instead of an in-page tab bar. */
  sections?: PageSection[]
}

export interface Module {
  key: string
  label: string
  path: string
  icon: string
  pages: Page[]
  /** The module's entities are sessions: the sidebar lists the open ones and
   *  the page supplies the content header for the active one (`isSessionRoute`).
   *  The tab data lives in a Pinia store, so the module only declares which
   *  store the session list should read. */
  entityTabs?: 'charts' | 'strategies'
}

export interface RouteLike {
  name?: unknown
  query?: Record<string, unknown>
}

/** The module that owns the current route; the rail highlights it. */
export function moduleForRoute(route: RouteLike): Module {
  const base = String(route.name || '')
  return modules.find(m => m.pages.some(p => p.key.split(':')[0] === base)) || modules[0]
}

/** The page key for the current route, used by the module tab bar.
 *  Detail state (`?id=`, `?tab=`) never changes the module tab: those tabs
 *  live inside the workbench canvas. */
export function pageKeyForRoute(route: RouteLike): string {
  const base = String(route.name || 'Factors')
  // Data uses ?view= for its own dataset tabs; Jobs uses it for tasks/batches;
  // Assistant uses it for agents/models/skills/general.
  if (base === 'Data' || base === 'Jobs' || base === 'Assistant') return base
  let view = String(route.query?.view || '')
  if (!view && base === 'Trading') view = 'operations'
  if (!view && base === 'Settings') view = 'general'
  return view ? `${base}:${view}` : base
}

/** A page whose body is a session workbench (a chart, a strategy). Those pages
 *  bring their own header, so the shell's module bar steps aside — one content
 *  column has exactly one header. Hidden ledgers keep the bar. */
export function isSessionRoute(route: RouteLike): boolean {
  const module = moduleForRoute(route)
  const name = String(route.name || '')
  return Boolean(module.entityTabs) && module.pages.some(p => !p.hidden && p.key === name)
}

/** Tabs a module actually shows; hidden routes remain addressable. */
export function visiblePages(module: Module): Page[] {
  return module.pages.filter(page => !page.hidden)
}

/** The tab to highlight when the current route is a hidden detail page. */
export function visiblePageKeyForRoute(route: RouteLike): string {
  const key = pageKeyForRoute(route)
  const page = modules.flatMap(item => item.pages).find(item => item.key === key)
  if (!page?.hidden) return key
  if (key === 'Trading:orders' || key === 'Trading:audit' || key === 'Trading:plans') return 'Trading:instances'
  const module = moduleForRoute(route)
  return module.pages.find(item => !item.hidden)?.key || key
}

export const modules: Module[] = [
  {
    key: 'Markets',
    label: 'Charts',
    path: '/markets',
    icon: 'indicators',
    entityTabs: 'charts',
    pages: [
      { key: 'Markets', label: 'Chart', path: '/markets', icon: 'indicators' },
    ],
  },
  {
    key: 'Factors',
    label: 'Factors',
    path: '/factors',
    icon: 'factors',
    pages: [
      { key: 'Factors', label: 'Factor library', path: '/factors', icon: 'factors' },
      { key: 'Factors:screen', label: 'Screener', path: '/factors?view=screen', icon: 'factors' },
      { key: 'Factors:compare', label: 'Compare', path: '/factors?view=compare', icon: 'factors' },
      { key: 'Factors:mining', label: 'Mining runs', path: '/factors?view=mining', icon: 'factors' },
      { key: 'Factors:pools', label: 'Factor pools', path: '/factors?view=pools', icon: 'factors' },
    ],
  },
  {
    key: 'Strategies',
    label: 'Strategies',
    path: '/strategies',
    icon: 'strategies',
    entityTabs: 'strategies',
    pages: [
      { key: 'Strategies', label: 'All strategies', path: '/strategies', icon: 'strategies' },
      { key: 'StrategyResults', label: 'All backtests', path: '/strategies/results', icon: 'backtest', hidden: true },
      { key: 'StrategyResults:batches', label: 'Parameter sweeps', path: '/strategies/results?view=batches', icon: 'tasks', hidden: true },
      // Portfolios is reached from the strategy drawer footer, not the module
      // bar: the bar belongs to the open strategies once they are tabs.
      { key: 'StrategyPortfolios', label: 'Portfolios', path: '/strategies/portfolios', icon: 'strategies', hidden: true },
    ],
  },
  {
    key: 'Trading',
    label: 'Trading',
    path: '/trading?view=operations',
    icon: 'trading',
    pages: [
      { key: 'Trading:operations', label: 'Operations', path: '/trading?view=operations', icon: 'trading' },
      { key: 'Trading:instances', label: 'Instances', path: '/trading?view=instances', icon: 'strategies' },
      { key: 'Trading:orders', label: 'Orders', path: '/trading?view=orders', icon: 'backtest', hidden: true },
      { key: 'Trading:plans', label: 'Plans', path: '/trading?view=plans', icon: 'tasks', hidden: true },
      { key: 'Trading:audit', label: 'Activity', path: '/trading?view=audit', icon: 'pulse', hidden: true },
      { key: 'Trading:accounts', label: 'Accounts', path: '/trading?view=accounts', icon: 'accounts' },
    ],
  },
  {
    key: 'Settings',
    label: 'Settings',
    path: '/settings',
    icon: 'config',
    pages: [
      { key: 'Settings:general', label: 'General', path: '/settings?view=general', icon: 'config' },
      { key: 'Settings:factor', label: 'Factor defaults', path: '/settings?view=factor', icon: 'factors' },
      {
        key: 'Data',
        label: 'Data',
        path: '/settings/data',
        icon: 'data',
        sections: [
          { key: 'overview', label: 'Overview' },
          { key: 'datasets', label: 'Datasets' },
          { key: 'realtime', label: 'Realtime sources' },
          { key: 'history', label: 'Historical sources' },
          { key: 'runs', label: 'Sync runs' },
          { key: 'quality', label: 'Data quality' },
          { key: 'coverage', label: 'Instrument coverage' },
        ],
      },
      { key: 'Connections', label: 'Connections', path: '/settings/connections', icon: 'accounts' },
      {
        key: 'MarketRules',
        label: 'Market rules',
        path: '/settings/market-rules',
        icon: 'config',
      },
      { key: 'Assistant', label: 'Assistant', path: '/settings/assistant', icon: 'pulse' },
      {
        key: 'Jobs',
        label: 'Jobs',
        path: '/settings/jobs',
        icon: 'tasks',
        sections: [
          { key: 'tasks', label: 'All tasks' },
          { key: 'batches', label: 'Job batches' },
        ],
      },
      { key: 'Settings:system', label: 'System & Health', path: '/settings?view=system', icon: 'pulse' },
    ],
  },
]
