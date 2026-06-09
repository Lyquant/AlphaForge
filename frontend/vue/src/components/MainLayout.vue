<script setup lang="ts">
import { ref, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { getTopMenu } from '../router'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const collapsed = ref(false)

// Derive top menu from route meta, with path-prefix fallback
const activeTopMenu = computed(() => {
  const meta = route.meta.topMenu as string | undefined
  return meta || getTopMenu(route.path)
})

async function handleLogout() {
  await authStore.logout()
  router.push('/login')
}

const topMenuItems = [
  { label: 'Dashboard', path: '/' },
  { label: 'Factors', path: '/factor' },
  { label: 'ML', path: '/ml' },
  { label: 'Tasks', path: '/tasks' },
  { label: 'Trading', path: '/trading' },
  { label: 'Data', path: '/data' },
]

interface SidebarSection {
  title: string
  items: Array<{ key: string; label: string; path: string; icon: string }>
}

const sidebarGroups: Record<string, SidebarSection[]> = {
  '/': [
    { title: '', items: [
      { key: 'Overview', label: 'Overview', path: '/', icon: 'overview' },
      { key: 'SystemHealth', label: 'System Health', path: '/system-health', icon: 'health' },
    ] },
  ],
  '/factor': [
    { title: 'Library', items: [
      { key: 'FactorRegistry', label: 'Factor Registry', path: '/factor-registry', icon: 'catalog' },
      { key: 'FactorScreening', label: 'Factor Screening', path: '/factor-screening', icon: 'factors' },
      { key: 'FactorMining', label: 'Factor Mining', path: '/factor-mining', icon: 'mining' },
      { key: 'FactorEditor', label: 'Factor Editor', path: '/factor-editor', icon: 'factory' },
    ] },
    { title: 'Analysis', items: [
      { key: 'FactorComparison', label: 'Factor Comparison', path: '/factor-comparison', icon: 'compare' },
      { key: 'FactorCorrelation', label: 'Correlation Matrix', path: '/factor-correlation', icon: 'data' },
      { key: 'FamaMacBethAnalysis', label: 'Fama-MacBeth', path: '/fama-macbeth', icon: 'config' },
      { key: 'FactorAttributionAnalysis', label: 'Factor Attribution', path: '/factor-attribution', icon: 'compare' },
      { key: 'WeightOptimizationAnalysis', label: 'Weight Optimization', path: '/weight-optimization', icon: 'pipeline' },
      { key: 'FactorRiskAnalysis', label: 'Risk Analysis', path: '/factor-risk', icon: 'shield' },
      { key: 'FactorTesting', label: 'Factor Testing', path: '/factor-testing', icon: 'experiments' },
      { key: 'FactorStats', label: 'Statistical Testing', path: '/factor-stats', icon: 'quality' },
      { key: 'RollingICAnalysis', label: 'Rolling IC', path: '/rolling-ic', icon: 'history' },
      { key: 'RegimeAnalysis', label: 'Market Regime', path: '/factor-regime-analysis', icon: 'overview' },
    ] },
    { title: 'Portfolio', items: [
      { key: 'FactorCombination', label: 'Factor Combination', path: '/factor-combination', icon: 'factory' },
      { key: 'FactorStrategies', label: 'Factor Strategies', path: '/factor-strategies', icon: 'strategies' },
      { key: 'FactorGroupBacktest', label: 'Group Backtest', path: '/factor-group-backtest', icon: 'backtest' },
      { key: 'WalkForwardValidation', label: 'Walk-Forward', path: '/factor-walk-forward', icon: 'backtest' },
      { key: 'StressTesting', label: 'Stress Testing', path: '/factor-stress-test', icon: 'shield' },
    ] },
    { title: 'Production', items: [
      { key: 'FactorMonitoring', label: 'Monitoring', path: '/factor-monitoring', icon: 'health' },
      { key: 'FactorNotes', label: 'Research Notes', path: '/factor-notes', icon: 'workspace' },
      { key: 'FactorPools', label: 'Factor Pools', path: '/factor-pools', icon: 'catalog' },
      { key: 'FactorComputeJobs', label: 'Compute Jobs', path: '/factor-compute-jobs', icon: 'kanban' },
    ] },
  ],
  '/ml': [
    { title: 'Strategy', items: [
      { key: 'MLStrategies', label: 'ML Strategies', path: '/strategies', icon: 'strategies' },
      { key: 'MLModels', label: 'ML Models', path: '/models', icon: 'models' },
      { key: 'MLStrategyBuilder', label: 'ML Strategy Builder', path: '/ml-strategy', icon: 'factory' },
      { key: 'StrategyFactory', label: '🏭 Strategy Factory', path: '/factor-factory', icon: 'factory' },
    ] },
    { title: 'Training', items: [
      { key: 'MLExperiments', label: 'ML Experiments', path: '/experiments', icon: 'experiments' },
      { key: 'MLExperimentComparison', label: 'ML Compare', path: '/experiment-compare', icon: 'compare' },
      { key: 'MLTrainingEnvs', label: 'ML Training Envs', path: '/training-envs', icon: 'env' },
    ] },
  ],
  '/tasks': [
    { title: '', items: [
      { key: 'TasksQueue', label: 'Task Queue', path: '/tasks', icon: 'models' },
      { key: 'Workers', label: 'Workers', path: '/workers', icon: 'env' },
    ] },
  ],
  '/trading': [
    { title: 'live', items: [
      { key: 'LiveTrading', label: 'Live Trading', path: '/live-trading', icon: 'health' },
      { key: 'StrategyDeploy', label: 'Strategy Deploy', path: '/strategy-deploy', icon: 'pipeline' },
    ] },
    { title: 'paper', items: [
      { key: 'PaperTradingManage', label: '📊 Strategy Manager', path: '/paper-trading-manage', icon: 'compare' },
      { key: 'PaperTrading', label: 'Paper Accounts', path: '/paper-trading', icon: 'models' },
    ] },
  ],
  '/data': [
    { title: 'data', items: [
      { key: 'DataOverview', label: 'Data Overview', path: '/data-overview', icon: 'download' },
      { key: 'FundamentalData', label: 'Fundamental Data', path: '/fundamental-data', icon: 'quality' },
      { key: 'FinancialOverview', label: 'Financial Data', path: '/financial', icon: 'data' },
      { key: 'DataSettings', label: 'Settings', path: '/data-settings', icon: 'config' },
      { key: 'DataHistory', label: 'Sync History', path: '/data-history', icon: 'history' },
      { key: 'StockPools', label: 'Stock Pools', path: '/data-pools', icon: 'strategies' },
    ] },
  ],
}

const sidebarSections = computed(() => {
  const parentPath = activeTopMenu.value
  return sidebarGroups[parentPath] || sidebarGroups['/']
})

const sidebarItems = computed(() => {
  return sidebarSections.value.flatMap(s => s.items)
})

const activeKey = computed(() => {
  if (route.path.startsWith('/task/')) return 'TasksQueue'
  if (route.path.startsWith('/training/')) return 'MLExperiments'
  if (route.path.startsWith('/model/')) return 'MLModels'
  if (route.path.startsWith('/strategy/')) return 'MLStrategies'
  if (route.path === '/paper-trading-manage') return 'PaperTradingManage'
  if (route.path === '/paper-trading') return 'PaperTrading'
  if (route.path.startsWith('/live-trading/')) return 'LiveTrading'  // detail highlights parent
  if (route.path === '/workers') return 'Workers'
  if (route.path === '/tasks') return 'TasksQueue'
  if (route.path.startsWith('/monitor') || route.path.startsWith('/schedule') || route.path.startsWith('/pipeline')) return 'TasksQueue'
  // ML pages
  if (route.path === '/ml-strategy') return 'MLStrategyBuilder'
  if (route.path === '/experiment-compare') return 'MLExperimentComparison'
  if (route.path === '/experiments') return 'MLExperiments'
  if (route.path === '/models') return 'MLModels'
  if (route.path === '/strategies') return 'MLStrategies'
  if (route.path === '/training-envs') return 'MLTrainingEnvs'
  // Factor pages — order matters: specific paths before catch-all
  // Factor Analysis pages
  if (route.path === '/fama-macbeth') return 'FamaMacBethAnalysis'
  if (route.path === '/factor-attribution') return 'FactorAttributionAnalysis'
  if (route.path === '/weight-optimization') return 'WeightOptimizationAnalysis'
  if (route.path === '/factor-risk') return 'FactorRiskAnalysis'
  if (route.path === '/factor-testing') return 'FactorTesting'
  if (route.path === '/factor-monitoring') return 'FactorMonitoring'
  if (route.path === '/factor-notes') return 'FactorNotes'
  if (route.path === '/factor-walk-forward') return 'WalkForwardValidation'
  if (route.path === '/factor-stress-test') return 'StressTesting'
  if (route.path === '/factor-stats') return 'FactorStats'
  if (route.path === '/rolling-ic') return 'RollingICAnalysis'
  if (route.path === '/factor-regime-analysis') return 'RegimeAnalysis'
  if (route.path === '/factor-compute-jobs') return 'FactorComputeJobs'
  if (route.path === '/factor-strategies' || route.path.startsWith('/factor-strategy/')) return 'FactorStrategies'
  if (route.path === '/factor-combination') return 'FactorCombination'
  if (route.path === '/factor-group-backtest') return 'FactorGroupBacktest'
  if (route.path === '/factor-pools') return 'FactorPools'
  if (route.path === '/factor-correlation') return 'FactorCorrelation'
  if (route.path === '/factor-comparison') return 'FactorComparison'
  if (route.path === '/factor-screening') return 'FactorScreening'
  if (route.path === '/factor-mining' || route.path.startsWith('/factor-mining/')) {
    return 'FactorMining'  // detail page highlights parent Mining
  }
  if (route.path === '/factor-registry') return 'FactorRegistry'
  if (route.path.startsWith('/factor/')) {
    return 'FactorRegistry'  // /factor/:factor and /factor/:factor/backtest → highlight parent Registry
  }
  if (route.path.startsWith('/data-pools/')) return 'StockPools'
  if (route.path === '/fundamental-data') return 'FundamentalData'
  if (route.path === '/data-overview') return 'DataOverview'
  if (route.path === '/data-settings') return 'DataSettings'
  if (route.path === '/data-history') return 'DataHistory'
  if (route.path === '/financial') return 'FinancialOverview'
  return route.name as string || 'Overview'
})
const activeTopPath = computed(() => activeTopMenu.value)

const breadcrumb = computed(() => {
  const parentPath = activeTopMenu.value
  const top = topMenuItems.find(t => t.path === parentPath)
  const item = sidebarItems.value.find(m => m.key === activeKey.value)
  const topLabel = top ? top.label : 'Dashboard'
  const subLabel = item ? item.label : topLabel
  if (!sidebarItems.value.length) return topLabel
  if (sidebarItems.value.length === 1) return topLabel
  return subLabel === topLabel ? topLabel : `${topLabel} / ${subLabel}`
})

function navigate(path: string) {
  router.push(path)
}
</script>

<template>
  <div class="app-layout">
    <aside class="sidebar" :class="{ collapsed }">
      <div class="sidebar-header">
        <span class="logo">AlphaForge</span>
        <button class="sidebar-toggle" @click="collapsed = !collapsed" :title="collapsed ? 'Expand' : 'Collapse'">
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
            <path d="M2 4h10M2 7h10M2 10h10" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
          </svg>
        </button>
      </div>

      <nav class="sidebar-nav">
        <template v-for="(section, si) in sidebarSections" :key="'section-' + si">
          <div v-if="section.title" class="nav-section-title">{{ section.title }}</div>
          <div
            v-for="item in section.items"
            :key="item.key"
            class="nav-item"
            :class="{ active: item.key === activeKey }"
            @click="navigate(item.path)"
          >
            <span class="nav-icon">
              <svg v-if="item.icon === 'overview'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <rect x="1" y="1" width="5" height="5" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <rect x="8" y="1" width="5" height="5" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <rect x="1" y="8" width="5" height="5" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <rect x="8" y="8" width="5" height="5" rx="1" stroke="currentColor" stroke-width="1.2"/>
            </svg>
            <svg v-else-if="item.icon === 'data'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <ellipse cx="7" cy="4" rx="5" ry="2" stroke="currentColor" stroke-width="1.2"/>
              <path d="M2 4v6c0 1.1 2.2 2 5 2s5-.9 5-2V4" stroke="currentColor" stroke-width="1.2"/>
              <path d="M2 7c0 1.1 2.2 2 5 2s5-.9 5-2" stroke="currentColor" stroke-width="1.2"/>
            </svg>
            <svg v-else-if="item.icon === 'pipeline'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <rect x="1" y="1" width="4" height="4" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <rect x="9" y="1" width="4" height="4" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <rect x="5" y="9" width="4" height="4" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <path d="M3 5v2l2 2M11 5v2l-2 2" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
            </svg>
            <svg v-else-if="item.icon === 'strategies'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <circle cx="7" cy="7" r="5.5" stroke="currentColor" stroke-width="1.2"/>
              <circle cx="7" cy="7" r="2" stroke="currentColor" stroke-width="1.2"/>
            </svg>
            <svg v-else-if="item.icon === 'experiments'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <path d="M9 2L5 10H9L7 14" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>
              <path d="M2 2h10" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
            </svg>
            <svg v-else-if="item.icon === 'factors'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <path d="M7 1v5l3 4H4l3-4V1z" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
              <path d="M3 11h8" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
            </svg>
            <svg v-else-if="item.icon === 'mining'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <path d="M7 2L2 5v6l5 1 5-1V5L7 2z" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
              <circle cx="7" cy="7" r="2" stroke="currentColor" stroke-width="1.2"/>
            </svg>
            <svg v-else-if="item.icon === 'backtest'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <path d="M1 10l4-4 3 2 5-6" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>
              <path d="M10 2h3v3" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
            <svg v-else-if="item.icon === 'models'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <circle cx="2" cy="7" r="1.5" stroke="currentColor" stroke-width="1.2"/>
              <circle cx="7" cy="7" r="1.5" stroke="currentColor" stroke-width="1.2"/>
              <circle cx="12" cy="7" r="1.5" stroke="currentColor" stroke-width="1.2"/>
              <path d="M3.5 7h2M8.5 7h2" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
            </svg>
            <svg v-else-if="item.icon === 'compare'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <rect x="1" y="2" width="5" height="10" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <rect x="8" y="2" width="5" height="10" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <path d="M6 7h2" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
            </svg>
            <svg v-else-if="item.icon === 'workspace'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <rect x="1" y="1" width="12" height="12" rx="2" stroke="currentColor" stroke-width="1.2"/>
              <path d="M1 5h12M5 5v8" stroke="currentColor" stroke-width="1.2"/>
            </svg>
            <svg v-else-if="item.icon === 'factory'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <path d="M1 12V4l3-2 3 2 3-2 3 2v8H1z" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
              <rect x="3" y="7" width="2" height="2" stroke="currentColor" stroke-width="1"/>
              <rect x="6" y="7" width="2" height="2" stroke="currentColor" stroke-width="1"/>
              <rect x="9" y="7" width="2" height="2" stroke="currentColor" stroke-width="1"/>
            </svg>
            <svg v-else-if="item.icon === 'env'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <rect x="1" y="2" width="12" height="10" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <path d="M4 2V1M10 2V1M4 13v1M10 13v1" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
              <rect x="4" y="5" width="6" height="4" rx="0.5" stroke="currentColor" stroke-width="1.2"/>
            </svg>
            <svg v-else-if="item.icon === 'health'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <path d="M7 12S2 8.5 2 5.5C2 3 4 1 7 3c3-2 5 0 5 2.5C12 8.5 7 12 7 12z" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
              <path d="M5 5.5h4M7 3.5v4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
            </svg>
            <svg v-else-if="item.icon === 'catalog'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <rect x="1" y="2" width="12" height="3" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <rect x="1" y="7" width="12" height="3" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <rect x="1" y="12" width="12" height="1" stroke="currentColor" stroke-width="1.2"/>
            </svg>
            <svg v-else-if="item.icon === 'download'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <path d="M7 10v3M4 9l3 3 3-3" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>
              <path d="M2 12v1h10v-1" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
              <path d="M7 1v8" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
            </svg>
            <svg v-else-if="item.icon === 'history'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <circle cx="7" cy="7" r="5.5" stroke="currentColor" stroke-width="1.2"/>
              <path d="M7 4v3.5l2 1" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
            <svg v-else-if="item.icon === 'kanban'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <rect x="1" y="1" width="3.5" height="12" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <rect x="5.25" y="3" width="3.5" height="10" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <rect x="9.5" y="5" width="3.5" height="8" rx="1" stroke="currentColor" stroke-width="1.2"/>
            </svg>
            <svg v-else-if="item.icon === 'shield'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <path d="M7 1l6 2v4c0 3-2.5 5.5-6 6.5C3.5 12.5 1 10 1 7V3l6-2z" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
              <path d="M5 7l1.5 1.5L9 5" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
            <svg v-else-if="item.icon === 'quality'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <path d="M7 1l1.5 3 3.5.5-2.5 2.5.5 3.5L7 9l-3 1.5.5-3.5L2 4.5 5.5 4 7 1z" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
            </svg>
            <svg v-else-if="item.icon === 'storage'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <rect x="1" y="3" width="12" height="8" rx="1" stroke="currentColor" stroke-width="1.2"/>
              <path d="M1 6h12" stroke="currentColor" stroke-width="1.2"/>
              <path d="M4 1v2M10 1v2" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
            </svg>
            <svg v-else-if="item.icon === 'config'" width="14" height="14" viewBox="0 0 14 14" fill="none">
              <circle cx="7" cy="7" r="2" stroke="currentColor" stroke-width="1.2"/>
              <path d="M7 1v2M7 11v2M1 7h2M11 7h2M2.8 2.8l1.4 1.4M9.8 9.8l1.4 1.4M2.8 11.2l1.4-1.4M9.8 4.2l1.4-1.4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
            </svg>
          </span>
          <span class="nav-label">{{ item.label }}</span>
          </div>
        </template>
      </nav>

      <div class="sidebar-footer">AlphaForge</div>
    </aside>

    <div class="main-area">
      <header class="topbar">
        <nav class="top-menu">
          <span
            v-for="item in topMenuItems"
            :key="item.path"
            class="top-menu-item"
            :class="{ active: activeTopPath === item.path }"
            @click="navigate(item.path)"
          >
            {{ item.label }}
          </span>
        </nav>

        <div class="topbar-search">
          <input type="text" placeholder="Search" />
        </div>

        <div class="topbar-user">
          <span class="user-name">{{ authStore.user?.username }}</span>
          <button class="logout-btn" @click="handleLogout" title="Sign out">Sign out</button>
        </div>
      </header>

      <main class="content">
        <div class="page-breadcrumb">{{ breadcrumb }}</div>
        <slot />
      </main>
    </div>
  </div>
</template>
