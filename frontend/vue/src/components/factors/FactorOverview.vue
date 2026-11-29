<script setup lang="ts">
import { computed } from 'vue'
import { t } from '../../i18n'
import { TIERS } from '../../services/factors'

const props = defineProps<{
  selected: string
  detailMeta: any
  analysis: any
  changeLog: any[]
}>()
const emit = defineEmits<{ strategy: []; tier: [tier: string] }>()

const stats = computed(() => props.analysis?.ic_stats || null)
const perf = computed(() => props.analysis?.stats || null)

const spark = computed(() => {
  const series = (props.analysis?.ic_series || []).slice(-120)
  if (series.length < 2) return ''
  const peak = Math.max(...series.map((point: any) => Math.abs(Number(point.ic) || 0)), 1e-9)
  return series
    .map((point: any, index: number) => {
      const x = (index / (series.length - 1)) * 240
      const y = 22 - ((Number(point.ic) || 0) / peak) * 18
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
})

function num(value: unknown, digits = 2) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return Number(value).toFixed(digits)
}

function pct(value: unknown) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return `${(Number(value) * 100).toFixed(1)}%`
}
</script>

<template>
      <div class="card">
        <div v-if="analysis" class="ov-summary">
          <div class="ov-metrics">
            <div class="ov-metric"><span>IC</span><b>{{ num(stats?.ic_mean, 4) }}</b></div>
            <div class="ov-metric"><span>ICIR</span><b>{{ num(stats?.ic_ir, 2) }}</b></div>
            <div class="ov-metric"><span>+IC</span><b>{{ pct(stats?.ic_positive_ratio) }}</b></div>
            <div class="ov-metric"><span>{{ t('t-stat') }}</span><b>{{ num(stats?.t_stat, 2) }}</b></div>
            <div class="ov-metric"><span>{{ t('Long/short annualized') }}</span><b>{{ pct(perf?.ls_annualized) }}</b></div>
            <div class="ov-metric"><span>Sharpe</span><b>{{ num(perf?.ls_sharpe, 2) }}</b></div>
            <div class="ov-metric"><span>{{ t('Max drawdown') }}</span><b>{{ pct(perf?.max_drawdown) }}</b></div>
          </div>
          <div v-if="spark" class="ov-spark">
            <svg viewBox="0 0 240 44" preserveAspectRatio="none" aria-hidden="true">
              <line x1="0" y1="22" x2="240" y2="22" class="ov-zero" />
              <polyline :points="spark" class="ov-line" />
            </svg>
            <span class="ov-spark-label">{{ t('IC history (last 120)') }}</span>
          </div>
        </div>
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
.ov-summary { display: flex; gap: 18px; align-items: stretch; margin-bottom: 12px; flex-wrap: wrap; }
.ov-metrics { display: grid; grid-template-columns: repeat(4, minmax(70px, 1fr)); gap: 8px 14px; flex: 1; min-width: 260px; }
.ov-metric { display: flex; flex-direction: column; gap: 1px; }
.ov-metric span { font-size: 9px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text2); }
.ov-metric b { font-size: 14px; font-weight: 600; }
.ov-spark { width: 200px; min-width: 160px; display: flex; flex-direction: column; gap: 2px; }
.ov-spark svg { width: 100%; height: 44px; }
.ov-zero { stroke: var(--border); stroke-width: 1; }
.ov-line { fill: none; stroke: var(--primary); stroke-width: 1.5; }
.ov-spark-label { font-size: 9px; color: var(--text2); }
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
