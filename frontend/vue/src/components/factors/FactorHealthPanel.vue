<script setup lang="ts">
import { t } from '../../i18n'

defineProps<{
  selected: string
  healthRow: any
  healthLoading: boolean
  healthChecking: boolean
  healthIcSeries: any[]
  healthHistory: any[]
  healthAlerts: any[]
}>()
const emit = defineEmits<{ check: []; open: []; ack: [alert: any] }>()

function fmtIC(value: number | null | undefined) {
  return value == null ? '—' : value.toFixed(4)
}
function fmtDrift(value: number | null | undefined) {
  return value == null ? '—' : (value >= 0 ? '+' : '') + value.toFixed(4)
}
function fmtDate(value: string | null | undefined) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString()
}
</script>

<template>
        <div class="card">
          <div class="detail-head">
            <div>
              <h3>{{ t('Factor health') }}</h3>
              <span class="sub">
                {{ healthRow ? `${healthRow.market || '—'} / ${healthRow.universe || '—'}` : t('this market') }}
                · {{ t('{series} IC points · {checks} checks recorded', { series: healthIcSeries.length, checks: healthHistory.length }) }}
                <template v-if="healthIcSeries.length">· {{ t('stored through {date}', { date: healthIcSeries[healthIcSeries.length - 1]?.date || '—' }) }}</template>
              </span>
            </div>
            <div class="row-actions">
              <button class="btn btn-sm" :disabled="healthChecking" @click="emit('check')">
                {{ healthChecking ? t('Checking…') : t('Check now') }}
              </button>
              <button class="btn btn-sm" @click="emit('open')">{{ t('Open in Factor Health') }}</button>
            </div>
          </div>

          <div v-if="healthLoading" class="placeholder"><p>{{ t('Loading health…') }}</p></div>

          <template v-else-if="healthRow">
            <div class="grid grid-4" style="margin-bottom:12px">
              <div class="stat-card">
                <div class="stat-value" :class="healthRow.status === 'healthy' ? 'pos' : healthRow.status === 'critical' ? 'neg' : ''">{{ t(healthRow.status) }}</div>
                <div class="stat-label">{{ t('Status') }}</div>
              </div>
              <div class="stat-card">
                <div class="stat-value">{{ fmtIC(healthRow.windows['20']?.ic_mean) }}</div>
                <div class="stat-label">{{ t('IC · 20d') }}</div>
              </div>
              <div class="stat-card">
                <div class="stat-value">{{ fmtIC(healthRow.windows['60']?.ic_mean) }}</div>
                <div class="stat-label">{{ t('IC · 60d') }}</div>
              </div>
              <div class="stat-card">
                <div class="stat-value" :class="(healthRow.drift['60'] ?? 0) >= 0 ? 'pos' : 'neg'">{{ fmtDrift(healthRow.drift['60']) }}</div>
                <div class="stat-label">{{ t('Drift · 60d') }}</div>
              </div>
            </div>

            <div class="health-grid">
              <div>
                <div class="sub-label">{{ t('IC windows · history {ic}', { ic: fmtIC(healthRow.ic_mean) }) }}</div>
                <div class="table-scroll">
                <table class="af sub-table">
                  <thead><tr><th>{{ t('Window') }}</th><th class="num">{{ t('IC Mean') }}</th><th class="num">{{ t('ICIR') }}</th><th class="num">{{ t('Pos%') }}</th><th class="num">{{ t('Drift') }}</th></tr></thead>
                  <tbody>
                    <tr v-for="w in ['20','60','120']" :key="w">
                      <td>{{ t('{n}d', { n: w }) }}</td>
                      <td class="num">{{ fmtIC(healthRow.windows[w]?.ic_mean) }}</td>
                      <td class="num">{{ fmtIC(healthRow.windows[w]?.icir) }}</td>
                      <td class="num">{{ healthRow.windows[w]?.positive_ratio != null ? (healthRow.windows[w].positive_ratio * 100).toFixed(0) + '%' : '—' }}</td>
                      <td class="num" :class="(healthRow.drift[w] ?? 0) >= 0 ? 'pos' : 'neg'">
                        {{ fmtDrift(healthRow.drift[w]) }}
                        <span v-if="healthRow.sign_flip[w]" class="flip">{{ t('flip') }}</span>
                      </td>
                    </tr>
                  </tbody>
                </table>
                </div>
              </div>
              <div>
                <div class="sub-label">{{ t('IC trend · {n} daily points', { n: healthIcSeries.length }) }}</div>
                <div id="factor-health-chart" class="health-chart"></div>
              </div>
            </div>

            <div class="health-grid" style="margin-top:12px">
              <div>
                <div class="sub-label">{{ t('Check history ({n})', { n: healthHistory.length }) }}</div>
                <div v-if="healthHistory.length" class="table-scroll">
                <table class="af sub-table">
                  <thead><tr><th>{{ t('Checked') }}</th><th class="num">{{ t('Recent IC') }}</th><th class="num">{{ t('Historical') }}</th><th class="num">{{ t('Drift') }}</th><th>{{ t('Status') }}</th><th>{{ t('Alerts') }}</th></tr></thead>
                  <tbody>
                    <tr v-for="h in healthHistory" :key="h.id">
                      <td class="mono">{{ fmtDate(h.check_date) }}</td>
                      <td class="num">{{ fmtIC(h.recent_ic_mean) }}</td>
                      <td class="num">{{ fmtIC(h.historical_ic_mean) }}</td>
                      <td class="num">{{ fmtDrift(h.ic_drift) }}</td>
                      <td><span class="badge" :class="h.status === 'healthy' ? 'green' : h.status === 'critical' ? 'red' : 'amber'">{{ t(h.status) }}</span></td>
                      <td class="alerts-cell">
                        <span v-if="!h.alerts?.length" class="muted">—</span>
                        <span v-for="(a, i) in h.alerts" :key="i" class="alert-chip">{{ a }}</span>
                      </td>
                    </tr>
                  </tbody>
                </table>
                </div>
                <div v-else class="empty-inline">{{ t('No checks yet — press Check now to record one.') }}</div>
              </div>
              <div>
                <div class="sub-label">{{ t('Alerts ({n})', { n: healthAlerts.length }) }}</div>
                <div v-if="healthAlerts.length" class="alerts-list">
                  <div v-for="al in healthAlerts" :key="al.id" class="alert-line">
                    <span class="badge" :class="al.severity === 'critical' ? 'red' : 'amber'">{{ t(al.severity) }}</span>
                    <span>{{ al.message || al.alert_type }}</span>
                    <span class="badge" :class="al.acknowledged ? 'gray' : 'amber'">{{ al.acknowledged ? t('acked') : t('open') }}</span>
                    <button v-if="!al.acknowledged" class="btn btn-xs" @click="emit('ack', al)">{{ t('Acknowledge') }}</button>
                  </div>
                </div>
                <div v-else class="empty-inline">{{ t('No alerts.') }}</div>
              </div>
            </div>
          </template>

          <div v-else class="placeholder"><p>{{ t('No health data for this universe — compute this factor or push an IC series first.') }}</p></div>
        </div>
</template>

<style scoped>
.health-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; }
.health-chart { height: 180px; }
.alerts-list { display: flex; flex-direction: column; gap: 6px; }
.alert-line { display: flex; align-items: center; gap: 6px; font-size: 11px; flex-wrap: wrap; }
.alert-chip { border: 1px solid var(--border); border-radius: 10px; padding: 1px 6px; font-size: 10px; }
.alerts-cell { min-width: 120px; }
.muted { color: var(--text2); }
.flip { color: var(--red); font-size: 10px; margin-left: 4px; }
@media (max-width: 900px) { .health-grid { grid-template-columns: 1fr; } }
</style>
