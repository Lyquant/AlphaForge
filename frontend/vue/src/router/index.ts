import { createRouter, createWebHistory } from 'vue-router'
import Factors from '../views/Factors.vue'

const FactorHealth = () => import('../views/FactorHealth.vue')
const Settings = () => import('../views/Settings.vue')
const Data = () => import('../views/Data.vue')
const Indicators = () => import('../views/Indicators.vue')
const Strategies = () => import('../views/Strategies.vue')
const Backtest = () => import('../views/Backtest.vue')
const Trading = () => import('../views/Trading.vue')
const Accounts = () => import('../views/Accounts.vue')

const routes = [
  { path: '/', redirect: '/factors' },
  { path: '/factors', name: 'Factors', component: Factors },
  { path: '/health', name: 'Health', component: FactorHealth },
  { path: '/settings', name: 'Settings', component: Settings },
  { path: '/data', name: 'Data', component: Data },
  { path: '/indicators', name: 'Indicators', component: Indicators },
  { path: '/strategies', name: 'Strategies', component: Strategies },
  { path: '/backtest', name: 'Backtest', component: Backtest },
  { path: '/trading', name: 'Trading', component: Trading },
  { path: '/accounts', name: 'Accounts', component: Accounts },
  { path: '/:pathMatch(.*)*', redirect: '/factors' },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

export default router
