import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  { path: '/login', name: 'Login', component: () => import('../views/Login.vue'), meta: { public: true } },
  { path: '/', redirect: '/factor-registry' },
  { path: '/system', redirect: '/system-health' },
  { path: '/system-health', name: 'SystemHealth', component: () => import('../views/SystemHealth.vue'), meta: { topMenu: '/system' } },
  { path: '/system-settings', name: 'SystemSettings', component: () => import('../views/SystemSettings.vue'), meta: { topMenu: '/system' } },
  { path: '/user-management', name: 'UserManagement', component: () => import('../views/UserManagement.vue'), meta: { topMenu: '/system' } },

  // Factor
  { path: '/factor', redirect: '/factor-registry' },
  { path: '/factor-registry', name: 'FactorRegistry', component: () => import('../views/FactorRegistry.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-strategies', name: 'FactorStrategies', component: () => import('../views/FactorStrategies.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-strategy/:id', name: 'FactorStrategyDetail', component: () => import('../views/StrategyDetail.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor/:factor/backtest', name: 'FactorBacktestDetail', component: () => import('../views/FactorBacktestDetail.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor/:factor', name: 'FactorAnalysis', component: () => import('../views/FactorAnalysis.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-mining', name: 'FactorMining', component: () => import('../views/FactorMining.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-mining/:id', name: 'FactorMiningDetail', component: () => import('../views/FactorMiningDetail.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-screening', name: 'FactorScreening', component: () => import('../views/FactorScreening.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-correlation', name: 'FactorCorrelation', component: () => import('../views/FactorCorrelation.vue'), meta: { topMenu: '/factor' } },
  // Factor Analysis
  { path: '/factor-comparison', name: 'FactorComparison', component: () => import('../views/FactorComparison.vue'), meta: { topMenu: '/factor' } },
  { path: '/fama-macbeth', name: 'FamaMacBethAnalysis', component: () => import('../views/FamaMacBethAnalysis.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-attribution', name: 'FactorAttributionAnalysis', component: () => import('../views/FactorAttributionAnalysis.vue'), meta: { topMenu: '/factor' } },
  { path: '/weight-optimization', name: 'WeightOptimizationAnalysis', component: () => import('../views/WeightOptimizationAnalysis.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-risk', name: 'FactorRiskAnalysis', component: () => import('../views/FactorRiskAnalysis.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-testing', name: 'FactorTesting', component: () => import('../views/FactorTesting.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-combination', name: 'FactorCombination', component: () => import('../views/FactorCombination.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-pools', name: 'FactorPools', component: () => import('../views/FactorPools.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-group-backtest', name: 'FactorGroupBacktest', component: () => import('../views/FactorGroupAnalysis.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-editor', name: 'FactorEditor', component: () => import('../views/FactorEditor.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-portfolio', redirect: '/factor-combination' },
  { path: '/factor-monitoring', name: 'FactorMonitoring', component: () => import('../views/FactorMonitoring.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-notes', name: 'FactorNotes', component: () => import('../views/FactorNotes.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-walk-forward', name: 'WalkForwardValidation', component: () => import('../views/WalkForwardValidation.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-stress-test', name: 'StressTesting', component: () => import('../views/StressTesting.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-stats', name: 'FactorStats', component: () => import('../views/FactorStats.vue'), meta: { topMenu: '/factor' } },
  { path: '/rolling-ic', name: 'RollingICAnalysis', component: () => import('../views/RollingICAnalysis.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-regime-analysis', name: 'RegimeAnalysis', component: () => import('../views/RegimeAnalysis.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-compute-jobs', name: 'FactorComputeJobs', component: () => import('../views/FactorComputeJobs.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-exposure', name: 'FactorExposure', component: () => import('../views/FactorExposure.vue'), meta: { topMenu: '/factor' } },
  { path: '/factor-factory', name: 'StrategyFactory', component: () => import('../views/StrategyFactory.vue'), meta: { topMenu: '/ml' } },

  // Agent / ML
  { path: '/ml', redirect: '/experiments' },
  { path: '/experiments', name: 'Experiments', component: () => import('../views/Experiments.vue'), meta: { topMenu: '/ml' } },
  { path: '/training/:id', name: 'TrainingDetail', component: () => import('../views/TrainingDetail.vue'), meta: { topMenu: '/ml' } },
  { path: '/models', redirect: '/strategies' },
  { path: '/model/:id', name: 'ModelDetail', component: () => import('../views/ModelDetail.vue'), meta: { topMenu: '/ml' } },
  { path: '/pipeline', name: 'Pipeline', component: () => import('../views/Pipeline.vue'), meta: { topMenu: '/tasks' } },
  { path: '/experiment-compare', name: 'ExperimentComparison', component: () => import('../views/ExperimentComparison.vue'), meta: { topMenu: '/ml' } },
  { path: '/training-envs', name: 'TrainingEnvs', component: () => import('../views/TrainingEnvs.vue'), meta: { topMenu: '/ml' } },
  { path: '/ml-strategy', name: 'MLStrategy', component: () => import('../views/StrategyStudio.vue'), meta: { topMenu: '/ml' } },
  { path: '/strategies', name: 'Strategies', component: () => import('../views/Strategies.vue'), meta: { topMenu: '/ml' } },
  { path: '/strategy/:id', name: 'StrategyDetail', component: () => import('../views/StrategyDetail.vue'), meta: { topMenu: '/ml' } },
  { path: '/task/:id', name: 'TaskDetail', component: () => import('../views/TaskDetail.vue'), meta: { topMenu: '/tasks' } },
  { path: '/tasks', name: 'TasksQueue', component: () => import('../views/TasksQueue.vue'), meta: { topMenu: '/tasks' } },
  { path: '/workers', name: 'Workers', component: () => import('../views/Workers.vue'), meta: { topMenu: '/tasks' } },

  // Legacy
  { path: '/monitor', redirect: '/tasks' },
  { path: '/schedule', redirect: '/tasks' },

  // Trading
  { path: '/live-trading', name: 'LiveTrading', component: () => import('../views/LiveTrading.vue'), meta: { topMenu: '/live-trading' } },
  { path: '/live-trading/:id', name: 'LiveTradingDetail', component: () => import('../views/LiveTradingDetail.vue'), meta: { topMenu: '/live-trading' } },
  { path: '/paper-trading', name: 'PaperTrading', component: () => import('../views/PaperTrading.vue'), meta: { topMenu: '/paper-trading' } },
  { path: '/paper-trading-manage', name: 'PaperTradingManage', component: () => import('../views/PaperTradingManage.vue'), meta: { topMenu: '/paper-trading' } },
  { path: '/paper-trading/:id', name: 'PaperAccountDetail', component: () => import('../views/PaperAccountDetail.vue'), meta: { topMenu: '/paper-trading' } },
  { path: '/my-strategies', name: 'MyStrategies', component: () => import('../views/MyStrategies.vue'), meta: { topMenu: '/live-trading' } },
  { path: '/strategy-deploy', name: 'StrategyDeploy', component: () => import('../views/StrategyDeploy.vue'), meta: { topMenu: '/live-trading' } },

  { path: '/fundamental-data', name: 'FundamentalData', component: () => import('../views/FundamentalData.vue'), meta: { topMenu: '/data' } },

  // Data
  { path: '/data', redirect: '/data-overview' },
  { path: '/data-overview', name: 'DataOverview', component: () => import('../views/DataOverview.vue'), meta: { topMenu: '/data' } },
  { path: '/data-overview/:symbol', name: 'StockDetail', component: () => import('../views/StockDetail.vue'), meta: { topMenu: '/data' } },
  { path: '/data-overview/:symbol/financial', name: 'StockFinancial', component: () => import('../views/FinancialOverview.vue'), meta: { topMenu: '/data' } },
  { path: '/financial', name: 'FinancialOverview', component: () => import('../views/FinancialOverview.vue'), meta: { topMenu: '/data' } },
  { path: '/data-settings', name: 'DataSettings', component: () => import('../views/DataSettings.vue'), meta: { topMenu: '/data' } },
  { path: '/data-history', name: 'DataHistory', component: () => import('../views/DataHistory.vue'), meta: { topMenu: '/data' } },
  { path: '/data-pools', name: 'StockPools', component: () => import('../views/StockPool.vue'), meta: { topMenu: '/data' } },
  { path: '/data-pools/:id', name: 'StockPoolDetail', component: () => import('../views/StockPoolDetail.vue'), meta: { topMenu: '/data' } },
]

function getTopMenu(path: string): string {
  if (path === '/factor-factory') return '/ml'
  if (path.startsWith('/factor')) return '/factor'
  if (path.startsWith('/data')) return '/data'
  if (path.startsWith('/live-trading') || path.startsWith('/strategy-') || path === '/my-strategies') return '/live-trading'
  if (path.startsWith('/paper-trading')) return '/paper-trading'
  if (path === '/ml' || path === '/experiments' || path === '/models' || path.startsWith('/model/') || path.startsWith('/training') || path.startsWith('/strategies') || path.startsWith('/strategy/') || path.startsWith('/experiment') || path.startsWith('/ml-')) return '/ml'
  if (path.startsWith('/task/') || path === '/tasks' || path === '/workers' || path.startsWith('/monitor') || path.startsWith('/schedule') || path.startsWith('/pipeline')) return '/tasks'
  if (path === '/system-health' || path === '/system-settings' || path === '/user-management') return '/system'
  if (path === '/system') return '/system'
  return '/factor'
}

const router = createRouter({
  history: createWebHistory(),
  routes,
})

let authCheckInProgress = false

router.beforeEach(async (to) => {
  if (to.meta.public) return true
  if (authCheckInProgress) return true

  authCheckInProgress = true
  try {
    const { useAuthStore } = await import('../stores/auth')
    const authStore = useAuthStore()
    await authStore.fetchUser()
    if (!authStore.isLoggedIn) {
      return { path: '/login', query: { redirect: to.fullPath } }
    }
  } finally {
    authCheckInProgress = false
  }
  return true
})

export { getTopMenu }
export default router
