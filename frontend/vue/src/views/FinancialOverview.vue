<script setup lang="ts">
import { ref, computed } from 'vue'
import { financialApi } from '@/services/data'

const searchCode = ref('')
const searchedCode = ref('')
const finData = ref<any[]>([])
const finLoading = ref(false)
const finTab = ref<'balance' | 'income' | 'cashflow' | 'indicators'>('balance')
const reportType = ref<'annual' | 'mid'>('annual')

const finMeta: Record<string, { label: string; fields: { key: string; label: string; fmt?: string }[] }> = {
  balance: {
    label: 'Balance Sheet',
    fields: [
      { key: 'total_assets', label: 'Total Assets', fmt: 'yuan' },
      { key: 'current_assets', label: 'Current Assets', fmt: 'yuan' },
      { key: 'cash_and_equivalents', label: 'Cash & Equivalents', fmt: 'yuan' },
      { key: 'accounts_receivable', label: 'Accounts Receivable', fmt: 'yuan' },
      { key: 'inventory', label: 'Inventory', fmt: 'yuan' },
      { key: 'fixed_assets', label: 'Fixed Assets', fmt: 'yuan' },
      { key: 'intangible_assets', label: 'Intangible Assets', fmt: 'yuan' },
      { key: 'total_liabilities', label: 'Total Liabilities', fmt: 'yuan' },
      { key: 'current_liabilities', label: 'Current Liabilities', fmt: 'yuan' },
      { key: 'non_current_liabilities', label: 'Non-current Liabilities', fmt: 'yuan' },
      { key: 'accounts_payable', label: 'Accounts Payable', fmt: 'yuan' },
      { key: 'shareholders_equity', label: "Shareholders' Equity", fmt: 'yuan' },
    ],
  },
  income: {
    label: 'Income Statement',
    fields: [
      { key: 'revenue', label: 'Revenue', fmt: 'yuan' },
      { key: 'cost_of_sales', label: 'Cost of Sales', fmt: 'yuan' },
      { key: 'operating_profit', label: 'Operating Profit', fmt: 'yuan' },
      { key: 'net_profit', label: 'Net Profit', fmt: 'yuan' },
      { key: 'net_profit_parent', label: 'Net Profit (Parent)', fmt: 'yuan' },
      { key: 'ebit', label: 'EBIT', fmt: 'yuan' },
      { key: 'ebitda', label: 'EBITDA', fmt: 'yuan' },
      { key: 'eps_basic', label: 'EPS (Basic)' },
      { key: 'eps_diluted', label: 'EPS (Diluted)' },
    ],
  },
  cashflow: {
    label: 'Cash Flow',
    fields: [
      { key: 'operating_cash_flow', label: 'Operating CF', fmt: 'yuan' },
      { key: 'investing_cash_flow', label: 'Investing CF', fmt: 'yuan' },
      { key: 'financing_cash_flow', label: 'Financing CF', fmt: 'yuan' },
      { key: 'free_cash_flow', label: 'Free Cash Flow', fmt: 'yuan' },
    ],
  },
  indicators: {
    label: 'Financial Indicators',
    fields: [
      { key: 'roe', label: 'ROE', fmt: 'pct' },
      { key: 'roa', label: 'ROA', fmt: 'pct' },
      { key: 'gross_margin', label: 'Gross Margin', fmt: 'pct' },
      { key: 'net_margin', label: 'Net Margin', fmt: 'pct' },
      { key: 'debt_to_asset_ratio', label: 'Debt/Asset Ratio', fmt: 'pct' },
      { key: 'current_ratio', label: 'Current Ratio' },
      { key: 'revenue_growth', label: 'Revenue Growth', fmt: 'pct' },
      { key: 'net_profit_growth', label: 'Net Profit Growth', fmt: 'pct' },
      { key: 'book_value_per_share', label: 'Book Value / Share' },
    ],
  },
}

const currentFinFields = computed(() => finMeta[finTab.value]?.fields || [])

async function search() {
  const code = searchCode.value.trim()
  if (!code) return
  searchedCode.value = code
  await loadFinancial()
}

async function loadFinancial() {
  finLoading.value = true
  finData.value = []
  try {
    const api = {
      balance: financialApi.balance,
      income: financialApi.income,
      cashflow: financialApi.cashflow,
      indicators: financialApi.indicators,
    }
    finData.value = await api[finTab.value](searchedCode.value, reportType.value, 10)
  } catch(_e) { finData.value = [] }
  finally { finLoading.value = false }
}

function onTabChange(tab: string) {
  finTab.value = tab as any
  if (searchedCode.value) loadFinancial()
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter') search()
}

function fmtVal(val: any, fmt?: string) {
  if (val === null || val === undefined) return '-'
  if (fmt === 'pct') return (Number(val) * 100).toFixed(2) + '%'
  if (fmt === 'yuan') {
    const n = Number(val)
    if (Math.abs(n) >= 1e8) return (n / 1e8).toFixed(2) + 'B'
    if (Math.abs(n) >= 1e4) return (n / 1e4).toFixed(2) + 'M'
    return n.toLocaleString()
  }
  const n = Number(val)
  return isNaN(n) ? val : n.toLocaleString()
}
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Financial Data</h2>
    </div>

    <!-- Search -->
    <div class="search-bar">
      <input v-model="searchCode" type="text" class="search-input" placeholder="Stock code e.g. 000001.SZ" @keydown="onKeydown" />
      <button class="btn btn-primary btn-sm" :disabled="!searchCode.trim()" @click="search">Search</button>
    </div>

    <div v-if="!searchedCode" class="empty-state">Enter a stock code to view financial data.</div>

    <template v-if="searchedCode">
      <div class="result-header">
        <span class="code-badge">{{ searchedCode }}</span>
        <div class="fin-controls">
          <label class="radio-label">
            <input type="radio" v-model="reportType" value="annual" @change="loadFinancial" /> Annual
          </label>
          <label class="radio-label">
            <input type="radio" v-model="reportType" value="mid" @change="loadFinancial" /> Mid-year
          </label>
        </div>
      </div>

      <div class="sub-tab-bar">
        <button v-for="(meta, key) in finMeta" :key="key"
          :class="['sub-tab-btn', { active: finTab === key }]"
          @click="onTabChange(key)">
          {{ meta.label }}
        </button>
      </div>

      <div v-if="finLoading" class="loading-state">Loading...</div>
      <div v-else-if="finData.length === 0" class="empty-state">
        No financial data{{ searchedCode ? ' for ' + searchedCode : '' }}.
        <p class="hint">Trigger a financial sync in <router-link to="/data-settings">Data Settings</router-link>.</p>
      </div>
      <div v-else class="card table-card">
        <table class="af fin-table">
          <thead>
            <tr>
              <th>Indicator</th>
              <th v-for="r in finData" :key="r.report_date" class="date-col">{{ r.report_date?.slice(0, 7) }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="field in currentFinFields" :key="field.key">
              <td class="field-label">{{ field.label }}</td>
              <td v-for="r in finData" :key="r.report_date + field.key" class="num">
                {{ fmtVal(r[field.key], field.fmt) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>

<style scoped>
.page-header { margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }

.search-bar { display: flex; gap: 8px; margin-bottom: 16px; max-width: 400px; }
.search-input { flex: 1; padding: 6px 12px; font-size: 13px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); outline: none; }
.search-input:focus { border-color: var(--primary); }

.result-header { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }
.code-badge { font-family: var(--mono); font-size: 14px; background: var(--hover); padding: 3px 10px; border-radius: 4px; color: var(--primary); font-weight: 600; }

.fin-controls { display: flex; gap: 12px; }
.radio-label { font-size: 12px; display: flex; align-items: center; gap: 4px; cursor: pointer; color: var(--text2); }
.radio-label input { accent-color: var(--primary); }

.sub-tab-bar { display: flex; gap: 0; margin-bottom: 12px; border-bottom: 1px solid var(--border); }
.sub-tab-btn { padding: 6px 14px; font-size: 12px; border: none; background: none; cursor: pointer; border-bottom: 2px solid transparent; color: var(--text2); }
.sub-tab-btn.active { color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; }

.table-card { overflow-x: auto; }
.fin-table { width: 100%; border-collapse: collapse; font-size: 11px; white-space: nowrap; }
.fin-table th { text-align: left; padding: 7px 6px; color: var(--text2); font-weight: 600; font-size: 9px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.fin-table td { padding: 6px 6px; border-bottom: 1px solid var(--border); }
.fin-table tr:hover td { background: var(--hover); }
.date-col { min-width: 60px; }
.field-label { font-weight: 600; color: var(--text); min-width: 100px; }
.num { font-family: var(--mono); text-align: right; }

.loading-state, .empty-state { padding: 40px; text-align: center; color: var(--text2); font-size: 13px; }
.hint { margin-top: 8px; font-size: 12px; }
.hint a { color: var(--primary); }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; }

.btn { padding: 5px 12px; font-size: 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--text); cursor: pointer; }
.btn-sm { padding: 4px 10px; font-size: 11px; }
.btn-primary { background: var(--primary, #409EFF); color: white; border-color: var(--primary, #409EFF); }
.btn:disabled { opacity: 0.4; cursor: default; }
</style>
