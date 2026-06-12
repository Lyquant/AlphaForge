<script setup lang="ts">
/**
 * PageBreadcrumb — smart breadcrumb with "back to source" and "go to next" actions.
 * Shows the navigation path from the page that led here, plus quick-jump actions.
 */
import { computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()

// Navigation map: page → { parent, next steps }
const navMap: Record<string, { label: string; parent?: string; actions?: Array<{ label: string; path: string }> }> = {
  'FactorRegistry': { label: 'Factor Registry', parent: '/factor-screening' },
  'FactorScreening': { label: 'Factor Screening' },
  'FactorAnalysis': { label: 'Factor Analysis', parent: '/factor-screening' },
  'FactorComparison': { label: 'Factor Comparison', parent: '/factor-screening' },
  'FactorCorrelation': { label: 'Correlation Matrix', parent: '/factor-screening' },
  'FamaMacBethAnalysis': { label: 'Fama-MacBeth', parent: '/factor-screening' },
  'FactorAttributionAnalysis': { label: 'Factor Attribution', parent: '/factor-screening' },
  'WeightOptimizationAnalysis': { label: 'Weight Optimization', parent: '/factor-screening' },
  'FactorRiskAnalysis': { label: 'Risk Analysis', parent: '/factor-screening' },
  'FactorTesting': { label: 'Factor Testing', parent: '/factor-screening' },
  'FactorStats': { label: 'Statistical Testing', parent: '/factor-screening' },
  'RollingICAnalysis': { label: 'Rolling IC', parent: '/factor-screening' },
  'RegimeAnalysis': { label: 'Market Regime', parent: '/factor-screening' },
  'FactorCombination': { label: 'Factor Combination', parent: '/factor-screening' },
  'FactorGroupAnalysis': { label: 'Group Backtest', parent: '/factor-screening' },
  'WalkForwardValidation': { label: 'Walk-Forward', parent: '/factor-screening' },
  'StressTesting': { label: 'Stress Testing', parent: '/factor-screening' },
  'FactorMonitoring': { label: 'Monitoring', parent: '/factor-screening' },
  'FactorNotes': { label: 'Research Notes' },
  'FactorPools': { label: 'Factor Pools' },
  'FactorMining': { label: 'Factor Mining' },
  'FactorEditor': { label: 'Factor Editor' },
}

const currentInfo = computed(() => {
  const name = route.name as string
  return navMap[name] || { label: name || route.path }
})

// Read the source page from URL referrer (stored in sessionStorage)
const sourcePage = computed(() => {
  try {
    return sessionStorage.getItem('af-nav-source')
  } catch(_e) { return null }
})

function goBack() {
  if (sourcePage.value) {
    router.push(sourcePage.value)
  } else if (currentInfo.value.parent) {
    router.push(currentInfo.value.parent)
  } else {
    router.back()
  }
}

// Store current page as source for next navigation
function trackNavigation() {
  try {
    sessionStorage.setItem('af-nav-source', route.fullPath)
  } catch(_e) { /* ignore */ }
}

// Track navigation on every route change
onMounted(() => { trackNavigation() })

defineExpose({ trackNavigation })
</script>

<template>
  <div class="page-breadcrumb">
    <div class="breadcrumb-left">
      <button class="breadcrumb-back" @click="goBack" title="Go back to source page">
        ← Back
      </button>
      <span class="breadcrumb-sep">›</span>
      <span class="breadcrumb-current">{{ currentInfo.label }}</span>
      <span v-if="route.query.factors" class="breadcrumb-factors">
        · {{ (route.query.factors as string).split(',').slice(0, 3).join(', ') }}{{ (route.query.factors as string).split(',').length > 3 ? ` +${(route.query.factors as string).split(',').length - 3}` : '' }}
      </span>
      <span v-else-if="route.query.factor" class="breadcrumb-factors">
        · {{ route.query.factor }}
      </span>
    </div>
    <div class="breadcrumb-right">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped>
.page-breadcrumb {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 12px;
  margin-bottom: 12px;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  font-size: 12px;
}

.breadcrumb-left {
  display: flex;
  align-items: center;
  gap: 6px;
}

.breadcrumb-back {
  padding: 2px 8px;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: var(--bg);
  color: var(--text2);
  font-size: 11px;
  cursor: pointer;
  transition: all 0.15s;
}
.breadcrumb-back:hover {
  border-color: var(--primary);
  color: var(--primary);
}

.breadcrumb-sep {
  color: var(--text2);
  opacity: 0.4;
}

.breadcrumb-current {
  font-weight: 600;
  color: var(--text);
}

.breadcrumb-factors {
  font-size: 10px;
  color: var(--text2);
  font-family: var(--mono);
}

.breadcrumb-right {
  display: flex;
  align-items: center;
  gap: 6px;
}
</style>
