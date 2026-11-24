<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { t } from '../../i18n'

const props = defineProps<{
  store: any
  rows: any[]
  filters: any
  authorOptions: string[]
  tiers: readonly { value: string; label: string }[]
  sortKey: string
  sortDir: 'asc' | 'desc'
  market: string
  universe: string
  computeBusy: boolean
  pageCount: number
  rangeStart: number
  rangeEnd: number
  icClass: (value: number | null) => string
  fmtPct: (value: number | null, digits?: number) => string
  fmtNum: (value: number | null, digits?: number) => string
  submissionBadge: (value?: string) => string
  onSearchInput: () => void
  toggleArrayFilter: (key: any, value: string) => void
  toggleShowDeleted: () => void
  toggleSort: (key: any) => void
  openDetail: (name: string) => void
  changeTier: (row: any, tier: string) => void
  restoreFactor: (row: any) => void
  startCompute: (name?: string) => void
  toggleStatus: (row: any) => void
  refreshList: () => void
  views: { id: string; name: string; query: Record<string, string> }[]
  onSaveView: (name: string) => void
  onApplyView: (id: string) => void
  onDeleteView: (id: string) => void
}>()

const emit = defineEmits<{ delete: [name: string] }>()
const showAdvanced = ref(false)
const advancedCount = computed(
  () =>
    (props.filters.tier?.length || 0) +
    (props.filters.computation_cost_hint?.length || 0) +
    (props.filters.license?.length || 0) +
    (props.filters.author?.length || 0) +
    (props.store.filters.include_deleted ? 1 : 0),
)

function sortMark(key: string) {
  if (props.sortKey !== key) return ''
  return props.sortDir === 'asc' ? ' ▲' : ' ▼'
}

function submissionLabel(value?: string) {
  return t(`submission_${value || 'pending'}`)
}
const page = defineModel<number>('page', { required: true })
const pageSize = defineModel<number>('pageSize', { required: true })

function changePageSize(event: Event) {
  pageSize.value = Number((event.target as HTMLSelectElement).value)
  page.value = 1
}

function fmtDate(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value).slice(0, 10) : date.toLocaleDateString()
}

const newViewName = ref('')
const menuEl = ref<HTMLElement | null>(null)

function commitView() {
  const name = newViewName.value.trim()
  if (!name) return
  props.onSaveView(name)
  newViewName.value = ''
  showAdvanced.value = false
}
function chooseView(id: string) {
  props.onApplyView(id)
  showAdvanced.value = false
}
function onDocumentClick(event: MouseEvent) {
  if (menuEl.value && !menuEl.value.contains(event.target as Node)) showAdvanced.value = false
}
onMounted(() => document.addEventListener('click', onDocumentClick))
onUnmounted(() => document.removeEventListener('click', onDocumentClick))
</script>

<template>
<div>
      <div v-if="!store.loading && rows.length && rows.every((r: any) => r.ic_mean == null)" class="form-warning context-warning">
        {{ t('No stored IC for this market and universe yet. Switch the universe or compute it now.') }}
        <button class="btn btn-xs" :disabled="computeBusy" @click="startCompute()">{{ t('Compute All') }}</button>
      </div>

      <div class="sub metric-note">
        {{ t('IC columns are stored metrics for {market} / {universe}; open a factor for the live recompute.', { market, universe }) }}
      </div>

      <div class="toolbar filter-bar">
        <input
          :value="filters.q"
          @input="filters.q = ($event.target as HTMLInputElement).value; onSearchInput()"
          type="text"
          class="search-input"
          :placeholder="t('Search name / description / tags / basis / author…')"
        />
        <div class="filter-group">
          <span class="filter-label">{{ t('Status') }}</span>
          <button v-for="opt in ['active','inactive']" :key="opt"
            class="chip" :class="{ on: filters.status.includes(opt) }"
            @click="toggleArrayFilter('status', opt)">{{ t(opt) }}</button>
        </div>
        <div ref="menuEl" class="filter-menu">
          <button class="chip" :class="{ on: showAdvanced || advancedCount > 0 }" @click.stop="showAdvanced = !showAdvanced">
            {{ t('Filters') }}<template v-if="advancedCount"> · {{ advancedCount }}</template>
          </button>
          <div v-if="showAdvanced" class="filter-pop">
            <div class="filter-block">
              <span class="filter-label">{{ t('Tier') }}</span>
              <div class="chip-row">
                <button v-for="tier in tiers" :key="tier.value"
                  class="chip" :class="{ on: filters.tier.includes(tier.value) }"
                  @click="toggleArrayFilter('tier', tier.value)">{{ t(tier.label) }}</button>
              </div>
            </div>
            <div class="filter-block">
              <span class="filter-label">{{ t('Cost') }}</span>
              <div class="chip-row">
                <button v-for="opt in ['low','medium','high']" :key="opt"
                  class="chip" :class="{ on: filters.computation_cost_hint.includes(opt) }"
                  @click="toggleArrayFilter('computation_cost_hint', opt)">{{ t(opt) }}</button>
              </div>
            </div>
            <div class="filter-block">
              <span class="filter-label">{{ t('License') }}</span>
              <div class="chip-row">
                <button v-for="opt in ['internal','research','third_party']" :key="opt"
                  class="chip" :class="{ on: filters.license.includes(opt) }"
                  @click="toggleArrayFilter('license', opt)">{{ t(opt) }}</button>
              </div>
            </div>
            <div v-if="authorOptions.length" class="filter-block">
              <span class="filter-label">{{ t('Author') }}</span>
              <div class="chip-row">
                <button v-for="opt in authorOptions" :key="opt"
                  class="chip" :class="{ on: filters.author.includes(opt) }"
                  @click="toggleArrayFilter('author', opt)">{{ opt }}</button>
              </div>
            </div>
            <button class="chip" :class="{ on: store.filters.include_deleted }" @click="toggleShowDeleted">
              {{ t('Show deleted') }}
            </button>
            <div class="filter-divider"></div>
            <div class="filter-block">
              <span class="filter-label">{{ t('Saved views') }}</span>
              <div class="view-list">
                <button v-for="view in views" :key="view.id" class="view-row" @click="chooseView(view.id)">
                  <span>{{ view.name }}</span>
                  <span class="view-del" role="button" :title="t('Delete view')" @click.stop="onDeleteView(view.id)">×</span>
                </button>
                <span v-if="!views.length" class="view-empty">{{ t('No saved views yet.') }}</span>
              </div>
              <div class="view-save">
                <input v-model="newViewName" :placeholder="t('Name this view…')" @keyup.enter="commitView" />
                <button class="btn btn-xs" :disabled="!newViewName.trim()" @click="commitView">{{ t('Save') }}</button>
              </div>
            </div>
          </div>
        </div>
        <span class="total">{{ t('{n} factors', { n: store.total }) }}</span>
      </div>

      <div class="card">
        <div v-if="store.error" class="app-error-banner">
          <span>{{ store.error }}</span>
          <button class="btn btn-xs" @click="refreshList">{{ t('Retry') }}</button>
        </div>
        <div class="table-scroll">
        <table class="af factors-table table-actions">
          <thead>
            <tr>
              <th class="sortable" @click="toggleSort('factor')">{{ t('Factor') }}{{ sortMark('factor') }}</th>
              <th class="col-optional">{{ t('Expression') }}</th>
              <th class="sortable num" @click="toggleSort('ic_mean')">{{ t('IC Mean') }}{{ sortMark('ic_mean') }}</th>
              <th class="sortable num" @click="toggleSort('ic_ir')">{{ t('ICIR') }}{{ sortMark('ic_ir') }}</th>
              <th class="num">{{ t('IC Std') }}</th>
              <th class="sortable num" @click="toggleSort('ic_positive_ratio')">{{ t('Pos Ratio') }}{{ sortMark('ic_positive_ratio') }}</th>
              <th class="num">{{ t('Days') }}</th>
              <th class="num col-optional">{{ t('Symbols') }}</th>
              <th class="col-optional">{{ t('IC updated') }}</th>
              <th>{{ t('Status') }}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="store.loading"><td colspan="11" class="empty">{{ t('Loading…') }}</td></tr>
            <tr v-else-if="!rows.length && !store.error"><td colspan="11" class="empty">{{ t('No factors match.') }}</td></tr>
            <tr v-for="row in rows" :key="row.factor" class="row" :class="{ deleted: !!row.deleted_at }" @click="openDetail(row.factor)">
              <td class="name">
                <div>{{ row.factor }}</div>
                <div class="name-meta">
                  <span v-if="row.category" class="badge gray">{{ row.category }}</span>
                  <span v-if="row.deleted_at" class="badge red">{{ t('deleted') }}</span>
                </div>
              </td>
              <td class="expr-cell col-optional" :title="row.expression">{{ row.expression || '—' }}</td>
              <td class="num" :class="icClass(row.ic_mean)" :title="`IC std ${fmtNum(row.ic_std, 4)} · ${row.date_count ?? '—'} days · ${row.symbol_count ?? '—'} symbols · ${fmtDate(row.computed_at)}`">{{ fmtNum(row.ic_mean, 4) }}</td>
              <td class="num">{{ fmtNum(row.ic_ir, 4) }}</td>
              <td class="num">{{ fmtNum(row.ic_std, 4) }}</td>
              <td class="num">{{ fmtPct(row.ic_positive_ratio, 1) }}</td>
              <td class="num">{{ row.date_count ?? '—' }}</td>
              <td class="num col-optional">{{ row.symbol_count ?? '—' }}</td>
              <td class="mono col-optional">{{ fmtDate(row.computed_at) }}</td>
              <td><span class="badge" :class="row.deleted_at ? 'red' : row.status === 'active' ? 'green' : 'gray'">{{ row.deleted_at ? t('deleted') : t(row.status) }}</span></td>
              <td class="actions" @click.stop>
                <template v-if="row.deleted_at">
                  <button class="btn btn-xs" @click="restoreFactor(row)">{{ t('Restore') }}</button>
                </template>
                <details v-else class="row-menu">
                  <summary class="btn btn-xs" :title="t('Actions')">⋯</summary>
                  <div class="row-menu-pop">
                    <button class="btn btn-xs" :disabled="computeBusy" @click="startCompute(row.factor)">{{ t('Compute') }}</button>
                    <button class="btn btn-xs" @click="toggleStatus(row)">{{ row.status === 'active' ? t('Disable') : t('Enable') }}</button>
                    <button class="btn btn-xs btn-danger" @click="emit('delete', row.factor)">{{ t('Delete') }}</button>
                  </div>
                </details>
              </td>
            </tr>
          </tbody>
        </table>
        </div>
        <div v-if="store.total" class="pager">
          <span class="sub">
            {{ t('Showing {from}–{to} of {n}', { from: rangeStart, to: rangeEnd, n: store.total }) }}
          </span>
          <div class="row-actions">
            <select :value="pageSize" @change="changePageSize" class="select-sm" :title="t('Rows per page')">
              <option :value="25">25</option>
              <option :value="50">50</option>
              <option :value="100">100</option>
              <option :value="200">200</option>
            </select>
            <button class="btn btn-xs" :disabled="page <= 1" @click="page = 1">{{ t('First') }}</button>
            <button class="btn btn-xs" :disabled="page <= 1" @click="page -= 1">{{ t('Previous') }}</button>
            <span class="sub">{{ t('Page {page} / {pages}', { page, pages: pageCount }) }}</span>
            <button class="btn btn-xs" :disabled="page >= pageCount" @click="page += 1">{{ t('Next') }}</button>
            <button class="btn btn-xs" :disabled="page >= pageCount" @click="page = pageCount">{{ t('Last') }}</button>
          </div>
        </div>
      </div>
</div>
</template>

<style scoped>
.filter-menu { position: relative; }
.filter-pop { position: absolute; top: calc(100% + 4px); left: 0; z-index: 20; min-width: 260px; max-width: min(420px, 90vw); padding: 8px; display: flex; flex-direction: column; gap: 6px; background: var(--card); border: 1px solid var(--border); border-radius: 8px; box-shadow: 0 8px 24px rgba(0, 0, 0, 0.18); }
.filter-block { display: flex; flex-direction: column; gap: 3px; }
.chip-row { display: flex; flex-wrap: wrap; gap: 3px; }
.filter-divider { height: 1px; background: var(--border); margin: 2px 0; }
.view-list { display: flex; flex-direction: column; gap: 2px; }
.view-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 4px 6px; font-size: 11px; text-align: left; background: none; border: 0; border-radius: 5px; color: var(--text); cursor: pointer; }
.view-row:hover { background: color-mix(in srgb, var(--primary) 8%, transparent); }
.view-del { color: var(--text2); padding: 0 2px; }
.view-del:hover { color: var(--red); }
.view-empty { margin: 2px 6px; font-size: 10px; color: var(--text2); }
.view-save { display: flex; gap: 4px; margin-top: 4px; }
.view-save input { flex: 1; min-width: 0; padding: 3px 6px; font-size: 11px; border: 1px solid var(--border); border-radius: 5px; background: var(--card); color: var(--text); }
.factors-table .sortable { cursor: pointer; user-select: none; }
.factors-table tr.row { cursor: pointer; }
.factors-table tr.row:hover { background: var(--hover); }
.factors-table tr.deleted { opacity: 0.55; }
.expr-cell { max-width: 200px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-family: var(--mono); font-size: 10px; }
.name-meta { display: flex; gap: 3px; flex-wrap: wrap; margin-top: 2px; }
.pager { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; padding-top: 8px; }
.row-menu { position: relative; display: inline-block; }
.row-menu summary { list-style: none; cursor: pointer; }
.row-menu summary::-webkit-details-marker { display: none; }
.row-menu-pop { position: absolute; right: 0; top: 100%; z-index: 30; display: flex; flex-direction: column; gap: 2px; padding: 4px; background: var(--card); border: 1px solid var(--border); border-radius: 6px; box-shadow: var(--shadow); }
.metric-note { margin: 0 0 6px; }
</style>
