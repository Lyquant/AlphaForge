import { createRouter, createWebHistory } from 'vue-router'
import Factors from '../views/Factors.vue'

const FactorHealth = () => import('../views/FactorHealth.vue')
const Settings = () => import('../views/Settings.vue')
const Data = () => import('../views/Data.vue')

const routes = [
  { path: '/', redirect: '/factors' },
  { path: '/factors', name: 'Factors', component: Factors },
  { path: '/health', name: 'Health', component: FactorHealth },
  { path: '/settings', name: 'Settings', component: Settings },
  { path: '/data', name: 'Data', component: Data },
  { path: '/:pathMatch(.*)*', redirect: '/factors' },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

export default router
