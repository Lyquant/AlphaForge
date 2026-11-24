<script setup lang="ts">
import { t } from '../../i18n'

defineProps<{
  trades: any[]
  allTrades: any[]
  total: number
  skipped: number
  loading: boolean
  exportTrades: () => void
  loadMore: () => void
  num: (value: number | undefined, digits?: number) => string
  money: (value: number | undefined) => string
}>()

const tradeFilter = defineModel<'all' | 'filled' | 'skipped'>('tradeFilter', { required: true })
const tradeLimit = defineModel<number>('tradeLimit', { required: true })

function setFilter(value: 'all' | 'filled' | 'skipped') {
  tradeFilter.value = value
  tradeLimit.value = 60
}
</script>

<template>
    <div class="card">
      <div class="detail-head">
        <div>
          <h3>{{ t('Trades') }}</h3>
          <span class="sub">
            {{ t('{n} records · {skipped} skipped by a trading rule', { n: total, skipped: skipped }) }}
            · {{ t('back-adjusted prices; paper trading uses raw prices') }}
          </span>
        </div>
        <div class="trade-tools">
          <button
            v-for="option in (['all', 'filled', 'skipped'] as const)"
            :key="option"
            class="chip"
            :class="{ active: tradeFilter === option }"
            @click="setFilter(option)"
          >{{ t(option) }}</button>
          <button class="btn btn-xs" :disabled="!allTrades.length" @click="exportTrades">{{ t('Export CSV') }}</button>
        </div>
      </div>
      <div class="table-scroll">
        <table class="af">
          <thead>
            <tr>
              <th>{{ t('Date') }}</th><th>{{ t('Instrument') }}</th><th>{{ t('Side') }}</th>
              <th class="num">{{ t('Shares') }}</th><th class="num">{{ t('Price') }}</th><th class="num">{{ t('Amount') }}</th>
              <th class="num">{{ t('Cost') }}</th><th>{{ t('Status') }}</th><th>{{ t('Reason') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(trade, i) in trades" :key="i">
              <td class="mono">{{ String(trade.trade_date).slice(0, 10) }}</td>
              <td class="mono">{{ trade.symbol }}</td>
              <td><span class="badge" :class="trade.side === 'buy' ? 'green' : 'red'">{{ t(trade.side) }}</span></td>
              <td class="num">{{ trade.shares }}</td>
              <td class="num">{{ num(trade.price) }}</td>
              <td class="num">{{ money(trade.amount) }}</td>
              <td class="num">{{ num(trade.cost, 2) }}</td>
              <td><span class="badge" :class="trade.status === 'filled' ? 'blue' : 'gray'">{{ t(trade.status) }}</span></td>
              <td class="sub-label">{{ t(trade.reason || "") }}</td>
            </tr>
            <tr v-if="!trades.length">
              <td colspan="9" class="empty">{{ t('No trades match this filter.') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="trades.length < total" class="more-line">
        <button v-if="allTrades.length > tradeLimit" class="btn btn-xs" @click="tradeLimit += 60">{{ t('Show 60 more') }}</button>
        <button
          v-if="allTrades.length < total"
          class="btn btn-xs"
          :disabled="loading"
          @click="loadMore"
        >
          {{ loading ? t('Loading…') : t('Load more from server') }}
        </button>
        <span class="sub">{{ t('showing {shown} of {total}', { shown: trades.length, total: total }) }}</span>
      </div>
    </div>
</template>
