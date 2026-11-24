<script setup lang="ts">
import { t } from '../../i18n'
import TablePager from '../TablePager.vue'

const props = defineProps<{
  batches: any[]
  total: number
  page: number
  pageSize: number
  strategyId: string
  strategies: any[]
  running: boolean
  showBatch: boolean
  numberList: (value: string) => number[]
  startBatch: () => void
  changePage: (page: number) => void
  cancelBatch: (id: string) => void
  openBatch: (id: string) => void
}>()

const emit = defineEmits<{ 'update:showBatch': [value: boolean]; strategy: [id: string] }>()
const topN = defineModel<string>('topN', { required: true })
const weights = defineModel<string>('weights', { required: true })

function toggleBatch() {
  emit('update:showBatch', !props.showBatch)
}
</script>

<template>
    <div class="card">
      <div class="detail-head">
        <div>
          <h3>{{ t('Batches') }}</h3>
          <span class="sub">{{ t('{n} parameter sweeps', { n: total }) }}</span>
        </div>
        <div class="row-actions">
          <select
            :value="strategyId"
            class="select-sm"
            style="max-width:240px"
            @change="emit('strategy', ($event.target as HTMLSelectElement).value)"
          >
            <option value="">{{ t('Pick a strategy…') }}</option>
            <option v-for="item in strategies" :key="item.strategy_id" :value="item.strategy_id">
              {{ item.strategy_name }} · {{ item.market }}
            </option>
          </select>
          <button class="btn btn-primary btn-sm" :disabled="!strategyId || running" @click="toggleBatch">{{ t('+ New batch') }}</button>
        </div>
      </div>
      <div v-if="showBatch" class="batch-form">
        <div class="field">
          <label>{{ t('top_n values') }}</label>
          <input v-model="topN" class="param-input" placeholder="10, 20, 50" />
        </div>
        <div class="field">
          <label>{{ t('max_weight values') }}</label>
          <input v-model="weights" class="param-input" placeholder="0.05, 0.1, 0.2" />
        </div>
        <button class="btn btn-primary btn-sm" :disabled="running || !strategyId" @click="startBatch">
          {{ t('Queue {n} runs', { n: Math.max(1, numberList(topN).length * numberList(weights).length) }) }}
        </button>
        <span v-if="!strategyId" class="sub">{{ t('Pick a strategy first') }}</span>
      </div>
      <div class="table-scroll">
        <table class="af">
          <thead><tr><th>{{ t('Batch') }}</th><th>{{ t('Progress') }}</th><th class="num">{{ t('Done') }}</th><th class="num">{{ t('Failed') }}</th><th class="num">{{ t('Cancelled') }}</th><th></th></tr></thead>
          <tbody>
            <tr v-for="batch in batches" :key="batch.batch_id">
              <td><div>{{ batch.label || batch.batch_id }}</div><div class="sub-label mono">{{ batch.batch_id }}</div></td>
              <td>
                <div class="ic-bar-bg"><div class="ic-bar" :style="{ width: (batch.total ? (100 * batch.done) / batch.total : 0) + '%', background: 'var(--primary)' }"></div></div>
                <div class="sub-label">{{ batch.done }} / {{ batch.total }}</div>
              </td>
              <td class="num">{{ batch.completed }}</td>
              <td class="num">{{ batch.failed }}</td>
              <td class="num">{{ batch.cancelled }}</td>
              <td class="row-actions">
                <button class="btn btn-xs" @click="openBatch(batch.batch_id)">{{ t('View runs') }}</button>
                <button v-if="batch.running || batch.queued" class="btn btn-xs" @click="cancelBatch(batch.batch_id)">{{ t('Cancel batch') }}</button>
              </td>
            </tr>
            <tr v-if="!batches.length"><td colspan="6" class="empty">{{ t('No batches yet.') }}</td></tr>
          </tbody>
        </table>
      </div>
      <TablePager
        :total="total"
        :page="page"
        :page-size="pageSize"
        :page-sizes="[10, 25]"
        @update:page="changePage"
      />
    </div>
</template>

<style scoped>
.batch-form { display: flex; align-items: flex-end; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
</style>
