import { createRouter, createWebHistory } from 'vue-router'
import Factors from '../views/Factors.vue'

const FactorHealth = () => import('../views/FactorHealth.vue')
const Home = () => import('../views/Home.vue')
const Markets = () => import('../views/Markets.vue')
const Settings = () => import('../views/Settings.vue')
const Data = () => import('../views/Data.vue')
const Strategies = () => import('../views/Strategies.vue')
const Backtest = () => import('../views/Backtest.vue')
const StrategyPortfolios = () => import('../views/StrategyPortfolios.vue')
const Trading = () => import('../views/Trading.vue')
const Tasks = () => import('../views/Tasks.vue')
const Accounts = () => import('../views/Accounts.vue')
const NotFound = () => import('../views/NotFound.vue')

const routes = [
  { path: '/', redirect: '/home' },
  {
    path: '/home',
    name: 'Home',
    component: Home,
    beforeEnter: (to) => {
      const view = String(to.query.view || '')
      const moved: Record<string, string> = {
        portfolio: '/trading',
        strategies: '/strategies',
        factors: '/factors',
        jobs: '/tasks',
      }
      return moved[view] || true
    },
  },
  {
    path: '/markets',
    name: 'Markets',
    component: Markets,
    beforeEnter: (to) => {
      const view = String(to.query.view || '')
      if (view === 'screener') {
        return { path: '/factors', query: { ...to.query, view: 'screen' } }
      }
      if (view === 'coverage') {
        return { path: '/settings/data', query: { ...to.query, view: 'coverage' } }
      }
      return true
    },
  },
  { path: '/factors', name: 'Factors', component: Factors },
  { path: '/factors/health', name: 'FactorHealth', component: FactorHealth },
  { path: '/settings', name: 'Settings', component: Settings },
  { path: '/settings/data', name: 'Data', component: Data },
  { path: '/settings/connections', name: 'Connections', component: Accounts },
  { path: '/trading/brokers', redirect: (to) => ({ path: '/settings/connections', query: to.query }) },
  { path: '/data', redirect: (to) => ({ path: '/settings/data', query: to.query }) },
  {
    path: '/indicators',
    redirect: (to) => {
      const query: Record<string, any> = { ...to.query }
      const view = String(query.view || '')
      delete query.view
      if (view === 'alerts') query.panel = 'alerts'
      else if (view === 'library' || view === 'custom') query.panel = 'indicators'
      else if (view === 'watchlist') query.view = 'watchlist'
      return { path: '/markets', query }
    },
  },
  { path: '/research/factors', redirect: (to) => ({ path: '/factors', query: to.query }) },
  { path: '/research/health', redirect: (to) => ({ path: '/factors/health', query: to.query }) },
  { path: '/research/indicators', redirect: (to) => ({ path: '/markets', query: to.query }) },
  { path: '/health', redirect: (to) => ({ path: '/factors/health', query: to.query }) },
  { path: '/strategies', name: 'Strategies', component: Strategies },
  { path: '/strategies/results', name: 'StrategyResults', component: Backtest },
  { path: '/strategies/portfolios', name: 'StrategyPortfolios', component: StrategyPortfolios },
  { path: '/backtest', redirect: (to) => ({ path: '/strategies/results', query: to.query }) },
  { path: '/trading', name: 'Trading', component: Trading },
  { path: '/tasks', name: 'Tasks', component: Tasks },
  { path: '/accounts', redirect: '/settings/connections' },
  { path: '/:pathMatch(.*)*', name: 'NotFound', component: NotFound },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.onError((error: any) => {
  const message = String(error?.message || error)
  if (
    message.includes('Failed to fetch dynamically imported module') ||
    message.includes('Importing a module script failed')
  ) {
    window.location.reload()
  }
})

export default router
