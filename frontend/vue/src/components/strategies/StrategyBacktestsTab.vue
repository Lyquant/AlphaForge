<script setup lang="ts">
import { t } from '../../i18n'
defineProps<{ runs: any[] }>()
function fmtPct(value: number | null | undefined) {
  return value === undefined || value === null ? '—' : `${(value * 100).toFixed(2)}%`
}
</script>

<template>
            <div class="form-title">{{ t('Recent backtests') }}</div>
            <div class="table-scroll">
            <table class="af">
              <thead><tr><th>{{ t('Run') }}</th><th>{{ t('Name') }}</th><th class="num">{{ t('Return') }}</th><th class="num">{{ t('Sharpe') }}</th><th>{{ t('Status') }}</th></tr></thead>
              <tbody>
                <tr v-for="run in runs" :key="run.run_id">
                  <td class="mono"><router-link :to="{ path: '/strategies/results', query: { run: run.run_id } }">{{ run.run_id }}</router-link></td>
                  <td>{{ run.name }}</td>
                  <td class="num" :class="(run.metrics?.total_return ?? 0) >= 0 ? 'pos' : 'neg'">
                    {{ run.metrics?.total_return === undefined ? '—' : fmtPct(run.metrics.total_return) }}
                  </td>
                  <td class="num">{{ run.metrics?.sharpe?.toFixed?.(2) ?? '—' }}</td>
                  <td>{{ t(run.status) }}</td>
                </tr>
                <tr v-if="!runs.length"><td colspan="5" class="empty">{{ t('No backtests for this source yet.') }}</td></tr>
              </tbody>
            </table>
            </div>
          
</template>
