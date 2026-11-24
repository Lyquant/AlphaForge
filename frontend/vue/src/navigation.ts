/** Module → submodule menu. The first-level rail and the middle menu both
 *  build from this list, so a new page is declared once. */
export interface Page {
  key: string
  label: string
  path: string
  icon: string
  /** Optional section heading in the sidebar; pages that share one group are
   *  listed under it instead of running together in a flat list. */
  group?: string
}

export interface Module {
  key: string
  label: string
  path: string
  icon: string
  pages: Page[]
}

export const modules: Module[] = [
  {
    key: 'Home',
    label: 'Home',
    path: '/home',
    icon: 'home',
    pages: [{ key: 'Home', label: 'Overview', path: '/home', icon: 'home' }],
  },
  {
    key: 'Markets',
    label: 'Markets',
    path: '/markets',
    icon: 'markets',
    pages: [
      { key: 'Markets', label: 'Chart', path: '/markets', icon: 'markets' },
      { key: 'Markets:screener', label: 'Screener', path: '/markets?view=screener', icon: 'factors' },
      { key: 'Markets:watchlist', label: 'Watchlist', path: '/markets?view=watchlist', icon: 'markets' },
      { key: 'Markets:coverage', label: 'Instrument coverage', path: '/markets?view=coverage', icon: 'markets' },
    ],
  },
  {
    key: 'Factors',
    label: 'Factors',
    path: '/factors',
    icon: 'factors',
    pages: [
      { key: 'Factors', label: 'Factor library', path: '/factors', icon: 'factors' },
      { key: 'Factors:mining', label: 'Mining runs', path: '/factors?view=mining', icon: 'factors' },
      { key: 'Factors:pools', label: 'Factor pools', path: '/factors?view=pools', icon: 'factors' },
      { key: 'FactorHealth', label: 'Factor health', path: '/factors/health', icon: 'pulse' },
    ],
  },
  {
    key: 'Strategies',
    label: 'Strategies',
    path: '/strategies',
    icon: 'strategies',
    pages: [
      { key: 'Strategies', label: 'All strategies', path: '/strategies', icon: 'strategies' },
      { key: 'StrategyResults', label: 'All backtests', path: '/strategies/results', icon: 'backtest' },
      { key: 'StrategyResults:batches', label: 'Parameter sweeps', path: '/strategies/results?view=batches', icon: 'tasks' },
      { key: 'StrategyPortfolios', label: 'Portfolios', path: '/strategies/portfolios', icon: 'strategies' },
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
      { key: 'Trading:orders', label: 'Orders', path: '/trading?view=orders', icon: 'backtest' },
      { key: 'Trading:plans', label: 'Plans', path: '/trading?view=plans', icon: 'tasks' },
      { key: 'Trading:audit', label: 'Activity', path: '/trading?view=audit', icon: 'pulse' },
      { key: 'Trading:accounts', label: 'Accounts', path: '/trading?view=accounts', icon: 'accounts' },
    ],
  },
  {
    key: 'Tasks',
    label: 'Tasks',
    path: '/tasks',
    icon: 'tasks',
    pages: [
      { key: 'Tasks', label: 'All tasks', path: '/tasks', icon: 'tasks' },
      { key: 'Tasks:batches', label: 'Job batches', path: '/tasks?view=batches', icon: 'tasks' },
    ],
  },
  {
    key: 'Settings',
    label: 'Settings',
    path: '/settings',
    icon: 'config',
    pages: [
      { key: 'Settings', label: 'General', path: '/settings', icon: 'config' },
      { key: 'Settings:factor', label: 'Factor defaults', path: '/settings?view=factor', icon: 'factors' },
      { key: 'Data', label: 'Data', path: '/settings/data', icon: 'data' },
      { key: 'Connections', label: 'Connections', path: '/settings/connections', icon: 'accounts' },
      { key: 'Settings:system', label: 'System & Health', path: '/settings?view=system', icon: 'pulse' },
    ],
  },
]
