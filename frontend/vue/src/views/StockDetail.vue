<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { financialApi } from '@/services/data'

const route = useRoute()
const symbol = route.params.symbol as string

// ── Stock info ──
const stockInfo = ref<any>(null)

// ── Market data ──
const marketBars = ref<any[]>([])
const marketLoading = ref(false)

onMounted(async () => {
  try { stockInfo.value = await financialApi.stockInfo(symbol) } catch(_e) { /* ignore */ }
  loadMarket()
})

async function loadMarket() {
  marketLoading.value = true
  try {
    const bars = await financialApi.dailyHistory(symbol, 500)
    marketBars.value = bars || []
  } catch(_e) { marketBars.value = [] }
  finally { marketLoading.value = false }
}

function fmtVal(val: any) {
  if (val === null || val === undefined) return '-'
  const n = Number(val)
  if (isNaN(n)) return val
  if (Math.abs(n) >= 1e8) return (n / 1e8).toFixed(2) + 'B'
  if (Math.abs(n) >= 1e4) return (n / 1e4).toFixed(2) + 'M'
  return n.toLocaleString()
}
</script>

<template>
  <div class="stock-detail">
    <!-- Header -->
    <div class="detail-header">
      <div class="header-left">
        <h2>{{ stockInfo?.name || symbol }}</h2>
        <span class="code-tag">{{ symbol }}</span>
        <span v-if="stockInfo?.market" class="market-tag">{{ stockInfo.market }}</span>
        <span v-if="stockInfo?.industry" class="industry-tag">{{ stockInfo.industry }}</span>
        <span v-if="stockInfo?.list_date" class="date-tag">Listed: {{ stockInfo.list_date.slice(0, 10) }}</span>
      </div>
    </div>

    <!-- Market Data -->
    <div class="tab-content">
      <div class="section-header">
        <h3>Daily OHLCV (latest {{ marketBars.length }})</h3>
        <button class="btn btn-xs btn-ghost" @click="loadMarket">Refresh</button>
      </div>
      <div v-if="marketLoading" class="loading-state">Loading...</div>
      <div v-else-if="marketBars.length === 0" class="empty-state">No market data available.</div>
      <div v-else class="card table-card">
        <table class="af market-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Open</th>
              <th>High</th>
              <th>Low</th>
              <th>Close</th>
              <th>Volume</th>
              <th>Amount</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="b in marketBars.slice().reverse()" :key="b.date">
              <td class="date-cell">{{ b.date?.slice(0, 10) }}</td>
              <td class="num">{{ fmtVal(b.open) }}</td>
              <td class="num">{{ fmtVal(b.high) }}</td>
              <td class="num">{{ fmtVal(b.low) }}</td>
              <td class="num" :class="b.close >= b.open ? 'up' : 'down'">{{ fmtVal(b.close) }}</td>
              <td class="num">{{ (b.volume / 10000).toFixed(0) }}K</td>
              <td class="num">{{ fmtVal(b.amount) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stock-detail { padding: 0 0 24px; }
.detail-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.header-left { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.header-left h2 { margin: 0; font-size: 20px; }
.code-tag { font-family: var(--mono); font-size: 12px; background: var(--hover); padding: 2px 8px; border-radius: 4px; color: var(--primary); }
.market-tag { font-size: 11px; background: #dbeafe; color: #1e40af; padding: 2px 6px; border-radius: 4px; }
.industry-tag { font-size: 11px; background: #fef3c7; color: #92400e; padding: 2px 6px; border-radius: 4px; }
.date-tag { font-size: 11px; color: var(--text2); }

.section-header { display: flex; justify-content: space-between; align-items: center; margin: 0 0 8px; }
.section-header h3 { margin: 0; font-size: 13px; font-weight: 600; }

.table-card { overflow-x: auto; }
.market-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.market-table th { text-align: left; padding: 7px 6px; color: var(--text2); font-weight: 600; font-size: 9px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.market-table td { padding: 6px 6px; border-bottom: 1px solid var(--border); }
.market-table tr:hover td { background: var(--hover); }
.date-cell { color: var(--text2); font-size: 11px; }
.num { font-family: var(--mono); text-align: right; }
.num.up { color: #dc2626; }
.num.down { color: #16a34a; }

.loading-state, .empty-state { padding: 40px; text-align: center; color: var(--text2); font-size: 13px; }

.btn { padding: 5px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); cursor: pointer; }
.btn-xs { padding: 4px 10px; font-size: 11px; }
.btn-ghost { background: none; border: none; color: var(--primary); font-size: 10px; padding: 2px 4px; cursor: pointer; }
.btn-ghost:hover { text-decoration: underline; }
.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
</style>
