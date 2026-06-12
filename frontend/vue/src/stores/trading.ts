import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { liveApi } from '../services/live'
import type { AccountInfo, Position, Order, AccountsListResponse } from '../types'

export const useTradingStore = defineStore('trading', () => {
  const accounts = ref<AccountInfo[]>([])
  const positions = ref<Position[]>([])
  const orders = ref<Order[]>([])
  const loading = ref(false)

  const paperAccounts = computed(() => accounts.value.filter((a) => a.account_type === 'paper'))
  const liveAccounts = computed(() => accounts.value.filter((a) => a.account_type === 'live'))
  const connectedCount = computed(() => accounts.value.filter((a) => a.connected).length)

  function positionsFor(symbol: string) {
    return positions.value.filter((p) => p.symbol === symbol)
  }

  function ordersFor(symbol: string) {
    return orders.value.filter((o) => o.symbol === symbol)
  }

  async function refreshAccounts() {
    loading.value = true
    try {
      const resp: AccountsListResponse = await liveApi.accounts()
      accounts.value = resp.accounts || []
    } catch(_e) {
      accounts.value = []
    } finally {
      loading.value = false
    }
  }

  async function refreshPositions(accountId?: string) {
    try {
      const resp = await liveApi.positions(accountId)
      positions.value = (resp as any).positions || []
    } catch(_e) {
      positions.value = []
    }
  }

  async function refreshOrders(accountId?: string) {
    try {
      const resp = await liveApi.orders(accountId)
      orders.value = (resp as any).orders || []
    } catch(_e) {
      orders.value = []
    }
  }

  async function refreshAll(accountId?: string) {
    await Promise.all([
      refreshAccounts(),
      refreshPositions(accountId),
      refreshOrders(accountId),
    ])
  }

  return {
    accounts, positions, orders, loading,
    paperAccounts, liveAccounts, connectedCount,
    positionsFor, ordersFor,
    refreshAccounts, refreshPositions, refreshOrders, refreshAll,
  }
})
