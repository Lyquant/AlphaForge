<script setup lang="ts">
defineProps<{
  title: string
  subtitle: string
  status: string
  statusTone: string
  summary: string
  capabilities: string[]
  dependencies: string[]
}>()
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h2>{{ title }}</h2>
        <span class="sub">{{ subtitle }}</span>
      </div>
      <span class="badge" :class="statusTone">{{ status }}</span>
    </div>

    <div class="card plan-card">
      <p class="plan-summary">{{ summary }}</p>

      <div class="plan-grid">
        <div>
          <div class="plan-title">Planned capabilities</div>
          <ul class="plan-list">
            <li v-for="item in capabilities" :key="item">{{ item }}</li>
          </ul>
        </div>
        <div>
          <div class="plan-title">Builds on</div>
          <div class="plan-deps">
            <span v-for="dep in dependencies" :key="dep" class="badge blue">{{ dep }}</span>
          </div>
          <div class="plan-note">
            This module is scaffolded but has no backend yet — the page describes the agreed scope
            so the module map stays honest while the work is sequenced.
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.plan-card { padding: 16px; }
.plan-summary { font-size: 13px; color: var(--text); margin: 0 0 14px; max-width: 70ch; }
.plan-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
  gap: 20px;
}
@media (max-width: 900px) {
  .plan-grid { grid-template-columns: 1fr; }
}
.plan-title {
  font-size: 9px;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--text2);
  margin-bottom: 8px;
}
.plan-list {
  margin: 0;
  padding-left: 16px;
  font-size: 12px;
  color: var(--text);
  line-height: 1.9;
}
.plan-deps { display: flex; gap: 6px; flex-wrap: wrap; }
.plan-note {
  margin-top: 12px;
  font-size: 11px;
  color: var(--text2);
  line-height: 1.6;
}
</style>
