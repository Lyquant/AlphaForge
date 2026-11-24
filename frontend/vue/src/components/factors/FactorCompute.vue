<script setup lang="ts">
import { t } from '../../i18n'

defineProps<{
  jobs: any[]
  loading: boolean
  cancel: (job: any) => void
  open: (id: string) => void
  refresh: () => void
}>()

function typeLabel(type: string) {
  return { all: 'All factors', single: 'Single factor', missing: 'Missing IC' }[type] || type
}
function statusBadge(status: string) {
  return { queued: 'gray', running: 'amber', completed: 'green', failed: 'red', cancelled: 'gray' }[status] || 'gray'
}
function ago(value?: string | null) {
  if (!value) return '—'
  const stamp = new Date(value.replace(' ', 'T')).getTime()
  if (Number.isNaN(stamp)) return value
  const seconds = Math.max(0, Math.round((Date.now() - stamp) / 1000))
  if (seconds < 60) return `${seconds}s`
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h`
  return `${Math.round(seconds / 86400)}d`
}
</script>

<template>
<div>
      <div class="stat-row">
        <div class="stat-card">
          <span class="stat-label">{{ t('Running') }}</span>
          <span class="stat-value-sm" style="color: var(--amber)">{{ jobs.filter(j => j.status === 'running').length }}</span>
        </div>
        <div class="stat-card">
          <span class="stat-label">{{ t('Queued') }}</span>
          <span class="stat-value-sm">{{ jobs.filter(j => j.status === 'queued').length }}</span>
        </div>
        <div class="stat-card">
          <span class="stat-label">{{ t('Completed') }}</span>
          <span class="stat-value-sm pos">{{ jobs.filter(j => j.status === 'completed').length }}</span>
        </div>
        <div class="stat-card">
          <span class="stat-label">{{ t('Failed / cancelled') }}</span>
          <span class="stat-value-sm neg">{{ jobs.filter(j => j.status === 'failed' || j.status === 'cancelled').length }}</span>
        </div>
      </div>

      <div class="card">
        <div class="list-head">
          <h3>{{ t('Compute jobs') }}</h3>
          <span class="sub">{{ t('Recent factor runs across all markets') }}</span>
          <button class="btn btn-xs" :disabled="loading" @click="refresh">{{ loading ? t('Loading…') : t('Refresh') }}</button>
        </div>
        <div class="table-scroll">
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Status') }}</th>
              <th>{{ t('Scope') }}</th>
              <th>{{ t('Market') }}</th>
              <th>{{ t('Progress') }}</th>
              <th>{{ t('Current step') }}</th>
              <th>{{ t('Worker') }}</th>
              <th>{{ t('Age') }}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="loading && !jobs.length"><td colspan="8" class="empty">{{ t('Loading…') }}</td></tr>
            <tr v-else-if="!jobs.length"><td colspan="8" class="empty">{{ t('No compute jobs yet — use Compute All above.') }}</td></tr>
            <tr v-for="job in jobs" :key="job.id">
              <td><span class="badge" :class="statusBadge(job.status)">{{ t(job.status) }}</span></td>
              <td>{{ t(typeLabel(job.job_type)) }}<div class="mono" v-if="job.target">{{ job.target }}</div></td>
              <td>{{ job.market || '—' }}</td>
              <td class="progress-cell">
                <div class="job-bar"><span :style="{ width: `${job.progress}%` }"></span></div>
                <span class="pct">{{ job.progress }}%</span>
              </td>
              <td class="current-cell">{{ job.current || job.error || '—' }}</td>
              <td class="mono">{{ job.worker_id ? job.worker_id.slice(-12) : '—' }}</td>
              <td class="mono">{{ ago(job.created_at) }}</td>
              <td class="actions">
                <button v-if="job.status === 'queued' || job.status === 'running'" class="btn btn-xs danger" @click="cancel(job)">{{ t('Cancel') }}</button>
                <button class="btn btn-xs" @click="open(job.id)">{{ t('Open') }}</button>
              </td>
            </tr>
          </tbody>
        </table>
        </div>
      </div>
</div>
</template>

<style scoped>
.current-cell { font-size: 11px; color: var(--text2); max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.progress-cell { display: flex; align-items: center; gap: 8px; min-width: 150px; }
.job-bar { flex: 1; height: 6px; border-radius: 999px; background: var(--border); overflow: hidden; }
.job-bar span { display: block; height: 100%; background: var(--primary); transition: width 0.25s ease; }
.pct { font-variant-numeric: tabular-nums; color: var(--text2); font-size: 10px; }
.list-head { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; }
.list-head h3 { margin: 0; }
.list-head .sub { flex: 1; }
</style>
