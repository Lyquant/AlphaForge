import { createRouter, createWebHashHistory } from 'vue-router'

const routes = [
  { path: '/login', name: 'Login', component: () => import('../views/Login.vue'), meta: { public: true } },
  { path: '/', name: 'Overview', component: () => import('../views/Overview.vue'), meta: { topMenu: '/' } },
  { path: '/system-health', name: 'SystemHealth', component: () => import('../views/SystemHealth.vue'), meta: { topMenu: '/' } },

  // Factor
  { path: '/factor', redirect: '/factor-registry' },
  { path: '/factor-registry', name: 'FactorRegistry', component: () => import('../views/FactorRegistry.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor/:factor', name: 'FactorDetail', component: () => import('../views/FactorDetail.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-workspaces', name: 'FactorWorkspaces', component: () => import('../views/FactorWorkspaces.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-workspaces/:id', name: 'FactorWorkspaceDetail', component: () => import('../views/FactorWorkspaceDetail.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-workspaces/:id/compute', name: 'WorkspaceComputeMonitor', component: () => import('../views/WorkspaceComputeMonitor.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-workspaces/:id/factor/:factor', name: 'FactorWorkspaceAnalysis', component: () => import('../views/FactorWorkspaceAnalysis.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-workspaces/compute', name: 'ComputeMonitor', component: () => import('../views/ComputeMonitor.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-mining', name: 'FactorMining', component: () => import('../views/FactorMining.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-pools', name: 'FactorPools', component: () => import('../views/FactorPools.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-backtest', name: 'FactorBacktest', component: () => import('../views/FactorBacktest.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-backtest/:factor', name: 'FactorBacktestDetail', component: () => import('../views/FactorBacktestDetail.vue'), meta: { topMenu: '/factor' } },

  // Agent / ML
  { path: '/ml', redirect: '/experiments' },
  { path: '/experiments', name: 'Experiments', component: () => import('../views/Experiments.vue'), meta: { topMenu: '/ml' } },
  { path: '/training/:id', name: 'TrainingDetail', component: () => import('../views/TrainingDetail.vue'), meta: { topMenu: '/ml' } },
  { path: '/models', name: 'Models', component: () => import('../views/ModelDetail.vue'), meta: { topMenu: '/ml' } },
  { path: '/model/:id', name: 'ModelDetail', component: () => import('../views/ModelDetail.vue'), meta: { topMenu: '/ml' } },
  { path: '/pipeline', name: 'Pipeline', component: () => import('../views/Pipeline.vue'), meta: { topMenu: '/ml' } },
  { path: '/training-envs', name: 'TrainingEnvs', component: () => import('../views/TrainingEnvs.vue'), meta: { topMenu: '/ml' } },
  { path: '/ml-strategy', name: 'MLStrategy', component: () => import('../views/StrategyStudio.vue'), meta: { topMenu: '/ml' } },
  { path: '/strategies', name: 'Strategies', component: () => import('../views/Strategies.vue'), meta: { topMenu: '/ml' } },
  { path: '/strategy/:id', name: 'StrategyDetail', component: () => import('../views/StrategyDetail.vue'), meta: { topMenu: '/ml' } },
  { path: '/schedule', name: 'Schedule', component: () => import('../views/Schedule.vue'), meta: { topMenu: '/ml' } },
  { path: '/task/:id', name: 'TaskDetail', component: () => import('../views/TaskDetail.vue'), meta: { topMenu: '/ml' } },
  { path: '/monitor', name: 'Monitor', component: () => import('../views/Monitor.vue'), meta: { topMenu: '/ml' } },

  // Trading
  { path: '/trading', redirect: '/live-trading' },
  { path: '/live-trading', name: 'LiveTrading', component: () => import('../views/LiveTrading.vue'), meta: { topMenu: '/trading' } },
  { path: '/live-trading/:id', name: 'LiveTradingDetail', component: () => import('../views/LiveTradingDetail.vue'), meta: { topMenu: '/trading' } },
  { path: '/paper-trading', name: 'PaperTrading', component: () => import('../views/PaperTrading.vue'), meta: { topMenu: '/trading' } },
  { path: '/paper-trading/:id', name: 'PaperAccountDetail', component: () => import('../views/PaperAccountDetail.vue'), meta: { topMenu: '/trading' } },
  { path: '/strategy-deploy', name: 'StrategyDeploy', component: () => import('../views/StrategyDeploy.vue'), meta: { topMenu: '/trading' } },

  // Data
  { path: '/data', redirect: '/data-update' },
  { path: '/data-update', name: 'DataUpdate', component: () => import('../views/DataUpdate.vue'), meta: { topMenu: '/data' } },
  { path: '/data-catalog', name: 'DataCatalog', component: () => import('../views/DataCatalog.vue'), meta: { topMenu: '/data' } },
  { path: '/data-quality', name: 'DataQuality', component: () => import('../views/DataQuality.vue'), meta: { topMenu: '/data' } },
  { path: '/data-storage', name: 'DataStorage', component: () => import('../views/DataStorage.vue'), meta: { topMenu: '/data' } },
  { path: '/data-pools', name: 'StockPools', component: () => import('../views/StockPool.vue'), meta: { topMenu: '/data' } },
  { path: '/data-pools/:id', name: 'StockPoolDetail', component: () => import('../views/StockPoolDetail.vue'), meta: { topMenu: '/data' } },
]

// Derive top-menu from route.meta.topMenu or by path prefix fallback
function getTopMenu(path: string): string {
  if (path.startsWith('/factor')) return '/factor'
  if (path.startsWith('/data')) return '/data'
  if (path.startsWith('/live-trading') || path.startsWith('/paper-trading') || path.startsWith('/strategy-')) return '/trading'
  if (path === '/ml' || path === '/experiments' || path === '/models' || path === '/pipeline' || path.startsWith('/training') || path.startsWith('/model/') || path.startsWith('/strategies') || path.startsWith('/strategy/') || path.startsWith('/schedule') || path.startsWith('/task/') || path.startsWith('/monitor')) return '/ml'
  if (path === '/system-health') return '/'
  return '/'
}

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

router.beforeEach(async (to) => {
  if (to.meta.public) return true

  // Use Pinia store for auth check
  const { useAuthStore } = await import('../stores/auth')
  const authStore = useAuthStore()

  if (!authStore.initialized) {
    await authStore.fetchUser()
  }
  if (!authStore.isLoggedIn) return { path: '/login', query: { redirect: to.fullPath } }
  return true
})

export { getTopMenu }
export default router
