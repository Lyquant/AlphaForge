<script setup lang="ts">
/**
 * AnalysisQuickJump — reusable cross-page navigation bar.
 * Placed at the bottom of analysis result views to let researchers
 * apply the current factor to other analysis types without
 * going back to Screening.
 */
import { useRouter } from 'vue-router'

const props = defineProps<{
  factors: string[]
}>()

const router = useRouter()

const singleLinks = [
  { label: '📉 Rolling IC', path: '/rolling-ic', desc: 'IC stability over time' },
  { label: '🌡️ Regime', path: '/factor-regime-analysis', desc: 'Bull/bear sensitivity' },
  { label: '🛡️ Risk', path: '/factor-risk', desc: 'Costs/WF/VaR/metrics' },
]

function goToSingle(path: string) {
  if (props.factors.length < 1) return
  router.push({ path, query: { factor: props.factors[0] } })
}
</script>

<template>
  <div class="quick-jump" v-if="factors.length > 0">
    <div class="quick-jump-header">
      <span class="header-icon">→</span>
      <span class="header-text">Apply this factor to:</span>
      <span class="factor-tags">
        <span class="tag">{{ factors[0] }}</span>
      </span>
    </div>
    <div class="quick-jump-links">
      <button v-for="link in singleLinks" :key="link.path"
              class="jump-link single"
              :title="link.desc"
              @click="goToSingle(link.path)">
        {{ link.label }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.quick-jump {
  margin-top: 16px;
  padding: 12px 16px;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
}

.quick-jump-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 12px;
}

.header-icon {
  color: var(--primary);
  font-weight: 700;
  font-size: 14px;
}

.header-text {
  color: var(--text2);
  white-space: nowrap;
}

.factor-tags {
  display: flex;
  gap: 4px;
  overflow-x: auto;
  flex: 1;
}

.tag {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 4px;
  background: rgba(64, 158, 255, 0.1);
  color: var(--primary);
  white-space: nowrap;
  font-family: var(--mono);
}

.quick-jump-links {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}

.jump-link {
  padding: 4px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--bg);
  color: var(--text);
  font-size: 11px;
  cursor: pointer;
  transition: all 0.15s;
  white-space: nowrap;
}

.jump-link:hover:not(.disabled) {
  border-color: var(--primary);
  color: var(--primary);
  background: rgba(64, 158, 255, 0.06);
}

.jump-link.single {
  color: var(--text2);
}
</style>
