<script setup lang="ts">
import { t } from '../../i18n'
import type { StrategyInstance, StrategyRow } from '../../services/strategies'

defineProps<{
  strategy: StrategyRow
  latestRun: any
  latestMetrics: Record<string, any>
  runningInstances: number
  instances: StrategyInstance[]
  latestVersion: number | null
  versions: any[]
  logs: any[]
  runs: any[]
  preview: any
  previewing: boolean
}>()

const emit = defineEmits<{
  edit: []
  delete: []
  preview: []
  tab: [tab: string]
}>()

function pct(value: number | null | undefined) {
  return value === undefined || value === null ? '—' : `${(value * 100).toFixed(2)}%`
}

function num(value: unknown, digits = 2) {
  return value === undefined || value === null ? '—' : Number(value).toFixed(digits)
}

function when(value: string | null | undefined) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function scheduleLabel(manifest: any): string {
  const schedules = manifest?.schedules || []
  return schedules.length ? schedules.map((item: any) => t(item.kind)).join(', ') : 'handle_data'
}

function inputsLabel(manifest: any): string {
  const parts = [
    ...(manifest?.indicators || []).map((item: any) => item.key),
    ...(manifest?.factors || []),
    ...(manifest?.pools || []).map((item: any) => `${item.id}${item.version ? `@v${item.version}` : ''}`),
  ]
  return parts.length ? parts.join(', ') : '—'
}
</script>

<template>
            <div class="overview-stats">
              <div class="card stat-card" :class="(latestMetrics.total_return ?? 0) >= 0 ? 'stat-green' : 'stat-red'">
                <div class="stat-value">{{ pct(latestMetrics.total_return) }}</div>
                <div class="stat-label">{{ t('Latest return') }}</div>
                <div class="stat-foot">{{ latestRun ? latestRun.name : t('no backtests') }}</div>
              </div>
              <div class="card stat-card stat-blue">
                <div class="stat-value">{{ num(latestMetrics.sharpe) }}</div>
                <div class="stat-label">{{ t('Sharpe') }}</div>
                <div class="stat-foot">{{ latestRun?.end_date || '—' }}</div>
              </div>
              <div class="card stat-card stat-red">
                <div class="stat-value">{{ pct(latestMetrics.max_drawdown) }}</div>
                <div class="stat-label">{{ t('Max drawdown') }}</div>
                <div class="stat-foot">{{ t('from the latest run') }}</div>
              </div>
              <div class="card stat-card">
                <div class="stat-value">{{ runningInstances }} / {{ instances.length }}</div>
                <div class="stat-label">{{ t('Deployments') }}</div>
                <div class="stat-foot">{{ t('running') }}</div>
              </div>
              <div class="card stat-card stat-purple">
                <div class="stat-value">{{ latestVersion ? `v${latestVersion}` : '—' }}</div>
                <div class="stat-label">{{ t('Latest version') }}</div>
                <div class="stat-foot">{{ versions.length }} {{ t('versions') }}</div>
              </div>
            </div>

            <div class="overview-grid">
              <div class="overview-main">
                <div class="card overview-card">
                  <div class="detail-head">
                    <div>
                      <h4>{{ t('Configuration') }}</h4>
                      <span class="sub">{{ strategy.engine === 'code' ? t('Python code') : strategy.engine === 'pool' ? t('Factor pool') : t('Factor expression') }}</span>
                    </div>
                    <button class="btn btn-xs" @click="emit('edit')">{{ t('Edit') }}</button>
                  </div>
                  <dl class="spec-grid compact">
                    <div v-if="strategy.engine === 'code'">
                      <dt>{{ t('Engine') }}</dt><dd><span class="badge purple">{{ t('Python code') }}</span></dd>
                    </div>
                    <div v-else-if="strategy.engine === 'expression'">
                      <dt>{{ t('Expression') }}</dt><dd class="mono">{{ strategy.expression }}</dd>
                    </div>
                    <div v-else>
                      <dt>{{ t('Factor pool') }}</dt>
                      <dd class="mono">
                        {{ strategy.factor_pool_id || '—' }}
                        <span v-if="strategy.factor_pool_version"> · v{{ strategy.factor_pool_version }}</span>
                      </dd>
                    </div>
                    <div><dt>{{ t('Market') }}</dt><dd>{{ strategy.market }}</dd></div>
                    <div><dt>{{ t('Benchmark') }}</dt><dd class="mono">{{ strategy.benchmark || t('equal-weight universe') }}</dd></div>
                    <div><dt>{{ t('Universe') }}</dt><dd>{{ strategy.engine === 'code' ? t('{n} names', { n: (strategy.manifest as any)?.universe?.length || 0 }) : strategy.universe }}</dd></div>
                    <div><dt>{{ t('Interval') }}</dt><dd>{{ strategy.interval }}</dd></div>
                    <div><dt>{{ t('Rebalance') }}</dt><dd>{{ t(strategy.rebalance) }}</dd></div>
                    <div v-if="strategy.engine === 'code'"><dt>{{ t('Benchmark') }}</dt><dd>{{ (strategy.manifest as any)?.benchmark || '—' }}</dd></div>
                    <div v-else><dt>{{ t('Selection') }}</dt><dd>{{ strategy.selection?.mode === 'quantile' ? t('quantile {value}', { value: pct(strategy.selection?.quantile) }) : t('top {n}', { n: strategy.selection?.top_n }) }}</dd></div>
                    <div><dt>{{ t('Weighting') }}</dt><dd>{{ t(strategy.weighting) }}</dd></div>
                    <div v-if="strategy.engine === 'code'"><dt>{{ t('Warmup') }}</dt><dd>{{ (strategy.manifest as any)?.warmup ?? '—' }}</dd></div>
                    <div v-else><dt>{{ t('Direction') }}</dt><dd>{{ strategy.direction === 'lower_is_long' ? t('lower is long') : t('higher is long') }}</dd></div>
                    <div v-if="strategy.engine === 'code'"><dt>{{ t('Schedules') }}</dt><dd>{{ scheduleLabel(strategy.manifest) }}</dd></div>
                    <div v-if="strategy.engine === 'code'"><dt>{{ t('Inputs') }}</dt><dd class="mono">{{ inputsLabel(strategy.manifest) }}</dd></div>
                    <div v-else><dt>{{ t('Max weight') }}</dt><dd>{{ pct(strategy.constraints?.max_weight) }}</dd></div>
                    <div><dt>{{ t('Commission') }}</dt><dd>{{ strategy.cost_model?.commission_bps }} bps</dd></div>
                    <div><dt>{{ t('Slippage') }}</dt><dd>{{ strategy.cost_model?.slippage_bps }} bps</dd></div>
                    <div><dt>{{ t('Stamp duty') }}</dt><dd>{{ strategy.cost_model?.stamp_duty_bps }} bps</dd></div>
                  </dl>
                  <div v-if="strategy.engine === 'code'" class="mono sub" style="margin-top:8px">
                    {{ t('Code hash') }} · {{ (strategy.code_hash || '').slice(0, 18) }}…
                  </div>
                </div>

                <div class="card overview-card">
                  <div class="detail-head">
                    <div>
                      <h4>{{ t('Recent backtests') }}</h4>
                      <span class="sub">{{ t('Latest results for this strategy') }}</span>
                    </div>
                    <button class="btn btn-xs" @click="emit('tab', 'backtest')">{{ t('View all') }}</button>
                  </div>
                  <div class="table-scroll">
                    <table class="af">
                      <thead><tr><th>{{ t('Period') }}</th><th class="num">{{ t('Return') }}</th><th class="num">{{ t('Sharpe') }}</th><th class="num">{{ t('Max DD') }}</th><th>{{ t('Status') }}</th></tr></thead>
                      <tbody>
                        <tr v-for="run in runs.slice(0, 5)" :key="run.run_id">
                          <td class="mono">{{ run.start_date || '—' }} → {{ run.end_date || t('latest') }}</td>
                          <td class="num" :class="(run.metrics?.total_return ?? 0) >= 0 ? 'pos' : 'neg'">{{ pct(run.metrics?.total_return) }}</td>
                          <td class="num">{{ num(run.metrics?.sharpe) }}</td>
                          <td class="num">{{ pct(run.metrics?.max_drawdown) }}</td>
                          <td><span class="badge" :class="run.status === 'completed' ? 'green' : run.status === 'failed' ? 'red' : 'amber'">{{ t(run.status) }}</span></td>
                        </tr>
                        <tr v-if="!runs.length"><td colspan="5" class="empty">{{ t('No backtests yet.') }}</td></tr>
                      </tbody>
                    </table>
                  </div>
                </div>

                <div v-if="preview" id="preview-holdings" class="card overview-card">
                  <div class="detail-head">
                    <div>
                      <h4>{{ t('Latest holdings') }}</h4>
                      <span class="sub">{{ preview.dates?.[0] || '—' }} → {{ preview.latest_date || '—' }} · {{ t('{n} names', { n: preview.latest_holdings?.length || 0 }) }}</span>
                    </div>
                  </div>
                  <div class="table-scroll">
                    <table class="af">
                      <thead><tr><th>{{ t('Instrument') }}</th><th class="num">{{ t('Weight') }}</th></tr></thead>
                      <tbody>
                        <tr v-for="h in preview.latest_holdings" :key="h.ts_code">
                          <td class="mono">{{ h.ts_code }}</td>
                          <td class="num">{{ pct(h.weight) }}</td>
                        </tr>
                        <tr v-if="!preview.latest_holdings.length"><td colspan="2" class="empty">{{ t('No names strategy.') }}</td></tr>
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>

              <aside class="overview-side">
                <div class="card overview-card">
                  <div class="detail-head">
                    <h4>{{ t('Deployments') }}</h4>
                    <button class="btn btn-xs" @click="emit('tab', 'instances')">{{ t('Manage') }}</button>
                  </div>
                  <div v-if="instances.length" class="mini-list">
                    <div v-for="inst in instances.slice(0, 4)" :key="inst.instance_id" class="mini-row">
                      <span class="mini-name">{{ inst.name }}</span>
                      <span class="badge" :class="inst.status === 'running' ? 'green' : inst.status === 'paused' ? 'amber' : 'gray'">{{ t(inst.status) }}</span>
                      <span class="mini-meta mono">v{{ inst.source_version }}</span>
                    </div>
                  </div>
                  <div v-else class="empty-inline">{{ t('No deployments yet. An instance pins one version to a market and account.') }}</div>
                </div>

                <div class="card overview-card">
                  <div class="detail-head">
                    <h4>{{ t('Versions') }}</h4>
                    <button class="btn btn-xs" @click="emit('tab', 'code')">{{ t('View all') }}</button>
                  </div>
                  <div v-if="versions.length" class="mini-list">
                    <div v-for="v in versions.slice(0, 3)" :key="v.version" class="mini-row">
                      <span class="mini-name">v{{ v.version }}</span>
                      <span class="mini-meta">{{ v.note || '—' }}</span>
                    </div>
                  </div>
                  <div v-else class="empty-inline">{{ t('No versions yet. Each save creates a version snapshot.') }}</div>
                </div>

                <div class="card overview-card">
                  <div class="detail-head">
                    <h4>{{ t('Recent activity') }}</h4>
                    <button class="btn btn-xs" @click="emit('tab', 'logs')">{{ t('View all') }}</button>
                  </div>
                  <div v-if="logs.length" class="mini-list">
                    <div v-for="item in logs.slice(0, 4)" :key="item.id" class="mini-row" :title="item.message">
                      <span class="mini-name">{{ item.message }}</span>
                      <span class="mini-meta mono">{{ when(item.created_at) }}</span>
                    </div>
                  </div>
                  <div v-else class="empty-inline">{{ t('No activity yet.') }}</div>
                </div>
              </aside>
            </div>
          
</template>

<style scoped>
.overview-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(148px, 1fr)); gap: 10px; margin-bottom: 12px; }
.overview-stats .stat-card { padding: 10px 12px; }
/* The run name can be long; keep it on one line instead of stretching the row. */
.stat-foot {
  font-size: 10px;
  color: var(--text2);
  margin-top: 4px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.overview-grid { display: grid; grid-template-columns: minmax(0, 2fr) minmax(280px, 1fr); gap: 12px; align-items: start; }
.overview-main, .overview-side { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.overview-card { padding: 12px; }
.overview-card h4 { font-size: 13px; margin: 0; }
.spec-grid { display: grid; gap: 8px 14px; }
.spec-grid.compact { grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); }
.spec-grid dt { font-size: 9px; text-transform: uppercase; color: var(--text2); }
.spec-grid dd { margin: 2px 0 0; font-size: 12px; }
.mini-list { display: flex; flex-direction: column; gap: 6px; }
.mini-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 6px 0; border-bottom: 1px solid var(--border); }
.mini-row:last-child { border-bottom: none; }
.mini-name { font-size: 11px; flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mini-meta { font-size: 10px; color: var(--text2); }
@media (max-width: 1100px) { .overview-grid { grid-template-columns: 1fr; } }
@media (max-width: 700px) { .overview-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
