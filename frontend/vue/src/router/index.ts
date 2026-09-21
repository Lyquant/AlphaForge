import { createRouter, createWebHistory } from 'vue-router'

// ── Eagerly loaded (high-traffic pages, always available instantly) ──
import Login from '../views/Login.vue'
import Dashboard from '../views/Dashboard.vue'
import SystemHealth from '../views/SystemHealth.vue'
import SystemSettings from '../views/SystemSettings.vue'
import UserManagement from '../views/UserManagement.vue'
import FactorRegistry from '../views/FactorRegistry.vue'
import FactorScreening from '../views/FactorScreening.vue'
import DataOverview from '../views/DataOverview.vue'
import DataHistory from '../views/DataHistory.vue'
import StockPool from '../views/StockPool.vue'
import StockPoolDetail from '../views/StockPoolDetail.vue'
import FinancialOverview from '../views/FinancialOverview.vue'
import FundamentalData from '../views/FundamentalData.vue'

// ── Lazy loaded (less frequent pages, code-split) ──
const FactorAnalysis = () => import('../views/FactorAnalysis.vue')
const FactorRiskAnalysis = () => import('../views/FactorRiskAnalysis.vue')
const FactorEditor = () => import('../views/FactorEditor.vue')
const FactorMonitoring = () => import('../views/FactorMonitoring.vue')
const WalkForwardValidation = () => import('../views/WalkForwardValidation.vue')
const StressTesting = () => import('../views/StressTesting.vue')
const FactorStats = () => import('../views/FactorStats.vue')
const RollingICAnalysis = () => import('../views/RollingICAnalysis.vue')
const RegimeAnalysis = () => import('../views/RegimeAnalysis.vue')
const FactorComputeJobs = () => import('../views/FactorComputeJobs.vue')
const StockDetail = () => import('../views/StockDetail.vue')

const routes = [
  { path: '/login', name: 'Login', component: Login, meta: { public: true } },
  { path: '/', name: 'Dashboard', component: Dashboard, meta: { topMenu: '' } },
  { path: '/dashboard', redirect: '/' },
  { path: '/system', redirect: '/system-health' },
  { path: '/system-health', name: 'SystemHealth', component: SystemHealth, meta: { topMenu: '/system' } },
  { path: '/system-settings', name: 'SystemSettings', component: SystemSettings, meta: { topMenu: '/system' } },
  { path: '/user-management', name: 'UserManagement', component: UserManagement, meta: { topMenu: '/system' } },

  // Factor
  { path: '/factor', redirect: '/factor-registry' },
  { path: '/factor-registry', name: 'FactorRegistry', component: FactorRegistry, meta: { topMenu: '/factor' } },
  { path: '/factor/:factor', name: 'FactorAnalysis', component: FactorAnalysis, meta: { topMenu: '/factor' } },
  { path: '/factor-screening', name: 'FactorScreening', component: FactorScreening, meta: { topMenu: '/factor' } },
  { path: '/factor-risk', name: 'FactorRiskAnalysis', component: FactorRiskAnalysis, meta: { topMenu: '/factor' } },
  { path: '/factor-editor', name: 'FactorEditor', component: FactorEditor, meta: { topMenu: '/factor' } },
  { path: '/factor-monitoring', name: 'FactorMonitoring', component: FactorMonitoring, meta: { topMenu: '/factor' } },
  { path: '/factor-walk-forward', name: 'WalkForwardValidation', component: WalkForwardValidation, meta: { topMenu: '/factor' } },
  { path: '/factor-stress-test', name: 'StressTesting', component: StressTesting, meta: { topMenu: '/factor' } },
  { path: '/factor-stats', name: 'FactorStats', component: FactorStats, meta: { topMenu: '/factor' } },
  { path: '/rolling-ic', name: 'RollingICAnalysis', component: RollingICAnalysis, meta: { topMenu: '/factor' } },
  { path: '/factor-regime-analysis', name: 'RegimeAnalysis', component: RegimeAnalysis, meta: { topMenu: '/factor' } },
  { path: '/factor-compute-jobs', name: 'FactorComputeJobs', component: FactorComputeJobs, meta: { topMenu: '/factor' } },

  { path: '/fundamental-data', name: 'FundamentalData', component: FundamentalData, meta: { topMenu: '/data' } },

  // Data
  { path: '/data', redirect: '/data-overview' },
  { path: '/data-overview', name: 'DataOverview', component: DataOverview, meta: { topMenu: '/data' } },
  { path: '/data-overview/:symbol', name: 'StockDetail', component: StockDetail, meta: { topMenu: '/data' } },
  { path: '/data-overview/:symbol/financial', name: 'StockFinancial', component: FinancialOverview, meta: { topMenu: '/data' } },
  { path: '/financial', name: 'FinancialOverview', component: FinancialOverview, meta: { topMenu: '/data' } },
  { path: '/data-history', name: 'DataHistory', component: DataHistory, meta: { topMenu: '/data' } },
  { path: '/data-pools', name: 'StockPools', component: StockPool, meta: { topMenu: '/data' } },
  { path: '/data-pools/:id', name: 'StockPoolDetail', component: StockPoolDetail, meta: { topMenu: '/data' } },
]

function getTopMenu(path: string): string {
  if (path.startsWith('/factor')) return '/factor'
  if (path.startsWith('/data') || path === '/financial' || path === '/fundamental-data') return '/data'
  if (path === '/system' || path === '/system-health' || path === '/system-settings' || path === '/user-management') return '/system'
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
