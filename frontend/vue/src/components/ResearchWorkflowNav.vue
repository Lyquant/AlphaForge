<script setup lang="ts">
/**
 * Research Workflow Navigation Bar
 * Shows the factor research pipeline stages and highlights the current stage.
 * Clickable to navigate between stages.
 */
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()

const stages = [
  { id: 'compute', label: 'Compute', icon: '⚙', path: '/factor-registry' },
  { id: 'screening', label: 'Screening', icon: '🔍', path: '/factor-screening' },
  { id: 'analysis', label: 'Analysis', icon: '📊', path: '/factor-comparison' },
  { id: 'portfolio', label: 'Portfolio', icon: '🔗', path: '/factor-combination' },
  { id: 'validation', label: 'Validation', icon: '🛡️', path: '/factor-risk' },
  { id: 'production', label: 'Production', icon: '🚀', path: '/factor-monitoring' },
]

// Map route path to current stage
const currentStage = computed(() => {
  const path = route.path
  if (path.includes('factor-registry') || path.includes('factor-mining') || path.includes('factor-pools') || path.includes('factor-editor')) return 'compute'
  if (path.includes('factor-screening')) return 'screening'
  if (path.includes('factor-analysis') || (path.includes('/factor/') && !path.includes('/backtest'))) return 'analysis'
  if (path.includes('factor-comparison') || path.includes('factor-correlation') || path.includes('fama-macbeth') || path.includes('factor-attribution') || path.includes('weight-optimization') || path.includes('factor-testing') || path.includes('factor-stats') || path.includes('rolling-ic') || path.includes('factor-regime')) return 'analysis'
  if (path.includes('factor-combination') || path.includes('factor-strateg') || path.includes('factor-group-backtest')) return 'portfolio'
  if (path.includes('factor-risk') || path.includes('factor-walk-forward') || path.includes('factor-stress-test')) return 'validation'
  if (path.includes('factor-monitoring') || path.includes('factor-notes') || path.includes('factor-compute')) return 'production'
  if (path.includes('factor')) return 'analysis'
  return ''
})

function goTo(stageId: string) {
  const stage = stages.find(s => s.id === stageId)
  if (stage) router.push(stage.path)
}
</script>

<template>
  <div class="workflow-nav">
    <div
      v-for="(stage, idx) in stages"
      :key="stage.id"
      class="workflow-step"
      :class="{
        active: currentStage === stage.id,
        completed: stages.findIndex(s => s.id === currentStage) > idx,
      }"
      @click="goTo(stage.id)"
    >
      <span class="step-icon">{{ stage.icon }}</span>
      <span class="step-label">{{ stage.label }}</span>
      <span v-if="stages.findIndex(s => s.id === currentStage) > idx" class="step-check">✓</span>
    </div>
    <div class="workflow-connector" v-for="(stage, idx) in stages.slice(0, -1)" :key="`conn-${idx}`"
         :class="{ completed: stages.findIndex(s => s.id === currentStage) > idx }" />
  </div>
</template>

<style scoped>
.workflow-nav {
  display: flex;
  align-items: center;
  gap: 0;
  padding: 8px 12px;
  margin-bottom: 16px;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow-x: auto;
}

.workflow-step {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 12px;
  color: var(--text2);
  white-space: nowrap;
  transition: all 0.15s;
  position: relative;
}
.workflow-step:hover {
  background: var(--hover);
  color: var(--text);
}
.workflow-step.active {
  color: var(--primary);
  background: rgba(64, 158, 255, 0.08);
  font-weight: 600;
}
.workflow-step.completed {
  color: #059669;
}

.step-icon {
  font-size: 14px;
}
.step-label {
  font-size: 11px;
}
.step-check {
  font-size: 10px;
  color: #059669;
}

.workflow-connector {
  width: 20px;
  height: 2px;
  background: var(--border);
  flex-shrink: 0;
}
.workflow-connector.completed {
  background: #059669;
}

@media (max-width: 768px) {
  .step-label { display: none; }
  .workflow-step { padding: 4px 6px; }
  .workflow-connector { width: 12px; }
}
</style>
