<script setup lang="ts">
import { t } from '../../i18n'

defineProps<{
  rows: any[]
  months: readonly string[]
  heatClass: (value: number | null) => string
}>()
</script>

<template>
    <div class="card" style="margin-bottom:12px">
      <div class="detail-head">
        <div>
          <h3>{{ t('Monthly returns') }}</h3>
          <span class="sub">{{ t('Equity month over month · the last column compounds the year') }}</span>
        </div>
      </div>
      <div class="table-scroll">
        <table class="af heat">
          <thead>
            <tr>
              <th>{{ t('Year') }}</th>
              <th v-for="month in months" :key="month" class="num">{{ t(month) }}</th>
              <th class="num">{{ t('Year') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.year">
              <td class="mono">{{ row.year }}</td>
              <td v-for="(value, index) in row.months" :key="index" class="num" :class="heatClass(value)">
                {{ value == null ? '' : (value * 100).toFixed(1) }}
              </td>
              <td class="num strong" :class="heatClass(row.total)">
                {{ row.total == null ? '' : (row.total * 100).toFixed(1) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
</template>
