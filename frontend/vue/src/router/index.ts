import { createRouter, createWebHistory } from 'vue-router'
import Factors from '../views/Factors.vue'

const Markets = () => import('../views/Markets.vue')
const Settings = () => import('../views/Settings.vue')
const Data = () => import('../views/Data.vue')
const AssistantSettings = () => import('../views/AssistantSettings.vue')
const Strategies = () => import('../views/Strategies.vue')
const Backtest = () => import('../views/Backtest.vue')
const StrategyPortfolios = () => import('../views/StrategyPortfolios.vue')
const Trading = () => import('../views/Trading.vue')
const Tasks = () => import('../views/Tasks.vue')
const Accounts = () => import('../views/Accounts.vue')
const MarketRules = () => import('../views/MarketRules.vue')
const NotFound = () => import('../views/NotFound.vue')

const routes = [
  { path: '/', redirect: '/markets' },
  {
    path: '/home',
    redirect: (to) => {
      const view = String(to.query.view || '')
      const moved: Record<string, string> = {
        portfolio: '/trading',
        strategies: '/strategies',
        factors: '/factors',
        jobs: '/settings/jobs',
      }
      return { path: moved[view] || '/markets', query: {} }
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
      if (view === 'watchlist') {
        const query = { ...to.query }
        delete query.view
        return { path: '/markets', query }
      }
      return true
    },
  },
  { path: '/factors', name: 'Factors', component: Factors },
  { path: '/factors/health', redirect: (to) => ({ path: '/factors', query: { ...to.query, tab: 'health' } }) },
  { path: '/settings', name: 'Settings', component: Settings },
  { path: '/settings/data', name: 'Data', component: Data },
  { path: '/settings/assistant', name: 'Assistant', component: AssistantSettings },
  { path: '/settings/connections', name: 'Connections', component: Accounts },
  { path: '/settings/market-rules', name: 'MarketRules', component: MarketRules },
  { path: '/settings/jobs', name: 'Jobs', component: Tasks },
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
      return { path: '/markets', query }
    },
  },
  { path: '/research/factors', redirect: (to) => ({ path: '/factors', query: to.query }) },
  { path: '/research/health', redirect: (to) => ({ path: '/factors', query: { ...to.query, tab: 'health' } }) },
  { path: '/research/indicators', redirect: (to) => ({ path: '/markets', query: to.query }) },
  { path: '/health', redirect: (to) => ({ path: '/factors', query: { ...to.query, tab: 'health' } }) },
  { path: '/strategies', name: 'Strategies', component: Strategies },
  { path: '/strategies/results', name: 'StrategyResults', component: Backtest },
  { path: '/strategies/portfolios', name: 'StrategyPortfolios', component: StrategyPortfolios },
  { path: '/backtest', redirect: (to) => ({ path: '/strategies/results', query: to.query }) },
  { path: '/trading', name: 'Trading', component: Trading },
  { path: '/tasks', redirect: (to) => ({ path: '/settings/jobs', query: to.query }) },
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
