<template>
  <div class="data-table">
    <!-- Search -->
    <div v-if="searchable" class="data-table__search">
      <el-input
        v-model="localSearch"
        placeholder="搜索..."
        clearable
        prefix-icon="Search"
        @input="onSearch"
      />
    </div>

    <!-- Table -->
    <el-table
      v-loading="loading"
      :data="displayData"
      :row-key="rowKey"
      :default-sort="defaultSort"
      stripe
      border
      style="width: 100%"
      @row-click="onRowClick"
      @sort-change="onSortChange"
    >
      <!-- Index column -->
      <el-table-column
        v-if="showIndex"
        type="index"
        label="#"
        width="50"
        fixed
      />

      <!-- Selection column -->
      <el-table-column
        v-if="selectable"
        type="selection"
        width="55"
        fixed
      />

      <!-- Data columns -->
      <el-table-column
        v-for="col in resolvedColumns"
        :key="col.key"
        :prop="col.key"
        :label="col.label"
        :width="col.width"
        :min-width="col.minWidth || 100"
        :sortable="col.sortable"
        :formatter="col.formatterFn"
        :align="col.align || 'left'"
        :fixed="col.fixed"
      >
        <template v-if="col.slot" #default="scope">
          <slot :name="col.key" :row="scope.row" />
        </template>
        <template v-if="col.tooltip" #default="scope">
          <el-tooltip :content="col.tooltip(scope.row)" placement="top">
            <span>{{ col.formatterFn?.(scope.row, undefined, scope.row[col.key], undefined) ?? scope.row[col.key] }}</span>
          </el-tooltip>
        </template>
      </el-table-column>

      <!-- Actions column -->
      <el-table-column
        v-if="$slots.actions || actions.length > 0"
        label="操作"
        width="120"
        fixed="right"
        align="center"
      >
        <template #default="scope">
          <slot name="actions" :row="scope.row" />
          <el-button
            v-for="action in actions"
            :key="action.label"
            :type="action.type || 'primary'"
            link
            size="small"
            @click="action.handler(scope.row)"
          >
            {{ action.label }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- Empty state -->
    <el-empty
      v-if="!loading && displayData.length === 0"
      :description="emptyText"
    />

    <!-- Pagination -->
    <div v-if="paginated && total > pageSize" class="data-table__pagination">
      <el-pagination
        v-model:current-page="currentPage"
        v-model:page-size="pageSize"
        :page-sizes="pageSizes"
        :total="total"
        layout="total, sizes, prev, pager, next, jumper"
        @size-change="onPageSizeChange"
        @current-change="onPageChange"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'

export interface TableColumn {
  key: string
  label: string
  width?: number | string
  minWidth?: number | string
  sortable?: boolean | 'custom'
  align?: 'left' | 'center' | 'right'
  fixed?: boolean | 'left' | 'right'
  slot?: boolean
  tooltip?: (row: any) => string
  formatterFn?: (row: any, column: any, cellValue: any, index: number) => string
}

export interface TableAction {
  label: string
  type?: 'primary' | 'success' | 'warning' | 'danger' | 'info'
  handler: (row: any) => void
}

const props = withDefaults(defineProps<{
  data: any[]
  columns: TableColumn[]
  loading?: boolean
  searchable?: boolean
  paginated?: boolean
  total?: number
  pageSize?: number
  pageSizes?: number[]
  rowKey?: string
  showIndex?: boolean
  selectable?: boolean
  emptyText?: string
  defaultSort?: { prop: string; order: string }
  actions?: TableAction[]
  searchPlaceholder?: string
}>(), {
  loading: false,
  searchable: true,
  paginated: true,
  total: 0,
  pageSize: 20,
  pageSizes: () => [10, 20, 50, 100],
  rowKey: 'id',
  showIndex: false,
  selectable: false,
  emptyText: '暂无数据',
  defaultSort: () => ({ prop: '', order: '' }),
  actions: () => [],
  searchPlaceholder: '搜索...',
})

const emit = defineEmits<{
  (e: 'search', query: string): void
  (e: 'page-change', page: number): void
  (e: 'page-size-change', size: number): void
  (e: 'sort-change', data: { prop: string; order: string }): void
  (e: 'row-click', row: any): void
  (e: 'selection-change', rows: any[]): void
}>()

const localSearch = ref('')
const currentPage = ref(1)
const currentPageSize = ref(props.pageSize)

const resolvedColumns = computed(() =>
  props.columns.map(col => ({
    ...col,
    sortable: col.sortable ?? false,
  }))
)

// Client-side filtered data (when total is not provided, assume all data is in `data`)
const displayData = computed(() => {
  let result = props.data
  if (localSearch.value && props.total === 0) {
    const q = localSearch.value.toLowerCase()
    result = result.filter(row =>
      Object.values(row).some(v =>
        typeof v === 'string' && v.toLowerCase().includes(q)
      )
    )
  }
  return result
})

function onSearch() {
  currentPage.value = 1
  emit('search', localSearch.value)
}

function onPageChange(page: number) {
  currentPage.value = page
  emit('page-change', page)
}

function onPageSizeChange(size: number) {
  currentPageSize.value = size
  currentPage.value = 1
  emit('page-size-change', size)
}

function onSortChange(data: { prop: string; order: string }) {
  emit('sort-change', data)
}

function onRowClick(row: any) {
  emit('row-click', row)
}

// Reset search when data changes
watch(() => props.data, () => {
  if (props.total === 0) {
    localSearch.value = ''
  }
})
</script>

<style scoped>
.data-table {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.data-table__search {
  max-width: 320px;
}

.data-table__pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}
</style>
