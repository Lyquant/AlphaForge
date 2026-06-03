<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { liveApi } from '../services/live'
import { usePolling, useFormatting } from '../composables'
import { useTradingStore } from '../stores/trading'

const router = useRouter()
const tradingStore = useTradingStore()
const { fmtDuration } = useFormatting()

const { start: startPolling, stop: stopPolling } = usePolling(
  tradingStore.refreshAccounts,
  15000,
)

const autoRefresh = ref(true)

function toggleAutoRefresh() {
  autoRefresh.value ? startPolling() : stopPolling()
}

function openAccount(id: string) {
  router.push(`/live-trading/${id}`)
}

onMounted(async () => {
  await tradingStore.refreshAccounts()
  if (autoRefresh.value) startPolling()
})
onUnmounted(stopPolling)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Live Trading Accounts</h2>
      <div class="header-actions">
        <label class="toggle-label">
          <input type="checkbox" v-model="autoRefresh" @change="toggleAutoRefresh" />
          Auto Refresh (15s)
        </label>
        <button class="btn btn-primary btn-sm" @click="tradingStore.refreshAccounts" :disabled="tradingStore.loading">
          {{ tradingStore.loading ? 'Refreshing...' : 'Refresh Now' }}
        </button>
      </div>
    </div>

    <div class="card table-card">
      <table class="af account-table">
        <thead>
          <tr>
            <th>Account ID</th>
            <th>Positions</th>
            <th>Strategies</th>
            <th>Status</th>
            <th style="width:80px">Actions</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="acct in tradingStore.liveAccounts" :key="acct.account_id" class="table-row" @click="openAccount(acct.account_id)">
            <td class="mono">{{ acct.account_id }}</td>
            <td>{{ acct.position_count }}</td>
            <td>{{ acct.strategy_count }}</td>
            <td>
              <span class="status-dot" :class="acct.connected ? 'on' : 'off'"></span>
              {{ acct.connected ? 'Connected' : 'Disconnected' }}
            </td>
            <td class="actions-cell" @click.stop>
              <button class="btn btn-primary btn-xs" @click="openAccount(acct.account_id)">View</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="tradingStore.accounts.length === 0" class="empty">No live trading accounts configured.</p>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.page-header h2 { margin: 0; font-size: 18px; }
.header-actions { display: flex; align-items: center; gap: 12px; }
.toggle-label { font-size: 12px; color: var(--text2); display: flex; align-items: center; gap: 6px; cursor: pointer; }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }
.table-card { overflow-x: auto; }
.account-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.account-table th {
  text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600;
  font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border);
  position: sticky; top: 0; background: var(--card); z-index: 1;
}
.account-table td { padding: 6px 8px; border-bottom: 1px solid var(--border); }
.table-row { cursor: pointer; }
.table-row:hover td { background: var(--hover); }

.name-cell { font-family: var(--mono); }
.acct-link { color: var(--primary); font-weight: 500; }
.mono { font-family: var(--mono); }

.status-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 4px; }
.status-dot.on { background: var(--green); }
.status-dot.off { background: var(--text2); }

.actions-cell { white-space: nowrap; }

.empty { color: var(--text2); text-align: center; padding: 30px; font-size: 13px; }

.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; background: #333; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: #409EFF; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; }
</style>
