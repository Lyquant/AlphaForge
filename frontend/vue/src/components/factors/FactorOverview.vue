<script setup lang="ts">
import { t } from '../../i18n'
import { TIERS } from '../../services/factors'

defineProps<{
  selected: string
  detailMeta: any
  analysis: any
  changeLog: any[]
}>()
const emit = defineEmits<{ strategy: []; tier: [tier: string] }>()
</script>

<template>
      <div class="card">
        <div class="detail-head">
          <span class="detail-name">{{ selected }}</span>
          <span class="badge gray">{{ analysis?.category || detailMeta?.category || '—' }}</span>
          <button class="btn btn-sm" @click="emit('strategy')">{{ t('Create strategy') }}</button>
        </div>
        <div class="expr">{{ detailMeta?.expression || analysis?.formula || detailMeta?.formula || '—' }}</div>
        <div v-if="detailMeta" class="meta-strip">
          <span><b>{{ t('author:') }}</b> {{ detailMeta.author || '—' }}</span>
          <span><b>{{ t('direction:') }}</b> {{ t(detailMeta.expected_direction === 'lower_is_long' ? 'lower is long' : 'higher is long') }}</span>
          <span><b>{{ t('forward:') }}</b> {{ t('{n}d', { n: detailMeta.forward_period || 1 }) }}</span>
          <span><b>{{ t('rebalance:') }}</b> {{ t(detailMeta.rebalance_frequency || 'daily') }}</span>
          <span><b>{{ t('cost:') }}</b> {{ t(detailMeta.computation_cost_hint || 'low') }}</span>
          <span><b>{{ t('license:') }}</b> {{ t(detailMeta.license || 'internal') }}</span>
          <span v-if="detailMeta.tags?.length"><b>{{ t('tags:') }}</b> {{ detailMeta.tags.join(', ') }}</span>
          <span class="tier-control">
            <b>{{ t('Tier') }}:</b>
            <select :value="detailMeta.tier" class="select-sm" @change="emit('tier', ($event.target as HTMLSelectElement).value)">
              <option v-for="tier in TIERS" :key="tier.value" :value="tier.value">{{ t(tier.label) }}</option>
            </select>
          </span>
        </div>
        <div v-if="detailMeta?.theoretical_basis" class="basis">
          <b>{{ t('Theoretical basis:') }}</b> {{ detailMeta.theoretical_basis }}
        </div>
        <div v-if="detailMeta?.reference" class="basis">
          <b>{{ t('Reference:') }}</b> {{ detailMeta.reference }}
        </div>
      </div>
</template>

<style scoped>
.detail-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.detail-name { font-size: 16px; font-weight: 700; }
.expr { margin: 10px 0 8px; padding: 8px 10px; background: var(--hover); border-radius: 6px; font-family: var(--mono); font-size: 13px; }
.meta-strip { display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: 11px; color: var(--text2); }
.meta-strip b { color: var(--text); font-weight: 600; }
.tier-control { display: inline-flex; align-items: center; gap: 4px; }
.basis { margin-top: 8px; font-size: 12px; color: var(--text2); line-height: 1.5; }
.timeline ul { margin: 4px 0 0; padding-left: 16px; }
.timeline li { display: flex; gap: 8px; flex-wrap: wrap; font-size: 11px; margin-bottom: 3px; }
.ev-type { font-weight: 600; color: var(--text); }
.ev-when, .ev-notes { color: var(--text2); }
</style>
