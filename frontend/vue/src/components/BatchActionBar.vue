<script setup lang="ts">
/**
 * BatchActionBar — floating action bar shown when items are selected.
 * Provides bulk operations: status change, add to pool, delete, export.
 */
const props = defineProps<{
  selectedCount: number
  maxSelect?: number
}>()

const emit = defineEmits<{
  'select-all': []
  'clear': []
  'change-status': [status: string]
  'add-to-pool': []
  'delete': []
  'export': []
}>()
</script>

<template>
  <div v-if="selectedCount > 0" class="batch-bar">
    <span class="batch-count">{{ selectedCount }} selected{{ maxSelect ? ` / ${maxSelect}` : '' }}</span>
    <span class="batch-sep">|</span>
    <button class="batch-btn" @click="emit('select-all')">Select All</button>
    <button class="batch-btn" @click="emit('clear')">Clear</button>
    <span class="batch-sep">|</span>
    <div class="batch-dropdown">
      <button class="batch-btn">Status ▾</button>
      <div class="batch-dropdown-content">
        <button class="batch-dropdown-item" @click="emit('change-status', 'active')">Set Active</button>
        <button class="batch-dropdown-item" @click="emit('change-status', 'inactive')">Set Inactive</button>
      </div>
    </div>
    <button class="batch-btn" @click="emit('add-to-pool')">📦 Add to Pool</button>
    <button class="batch-btn" @click="emit('export')">📄 Export</button>
    <button class="batch-btn batch-btn-danger" @click="emit('delete')">🗑 Delete</button>
  </div>
</template>

<style scoped>
.batch-bar {
  position: sticky;
  bottom: 16px;
  z-index: 100;
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 8px 14px;
  background: var(--card);
  border: 1px solid var(--primary);
  border-radius: var(--radius);
  box-shadow: 0 4px 24px rgba(0,0,0,0.4);
  font-size: 12px;
  animation: slideUp 0.2s ease-out;
}

@keyframes slideUp {
  from { transform: translateY(20px); opacity: 0; }
  to { transform: translateY(0); opacity: 1; }
}

.batch-count {
  font-weight: 600;
  color: var(--primary);
  font-family: var(--mono);
  min-width: 60px;
}

.batch-sep {
  color: var(--border);
  margin: 0 2px;
}

.batch-btn {
  padding: 3px 10px;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: var(--bg);
  color: var(--text);
  font-size: 11px;
  cursor: pointer;
  transition: all 0.15s;
}
.batch-btn:hover {
  border-color: var(--primary);
  color: var(--primary);
}
.batch-btn-danger {
  color: #dc2626;
}
.batch-btn-danger:hover {
  border-color: #dc2626;
  background: rgba(220,38,38,0.1);
}

/* Dropdown */
.batch-dropdown {
  position: relative;
  display: inline-block;
}
.batch-dropdown-content {
  display: none;
  position: absolute;
  bottom: 100%;
  left: 0;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: 0 4px 16px rgba(0,0,0,0.3);
  padding: 4px 0;
  min-width: 120px;
  z-index: 200;
}
.batch-dropdown:hover .batch-dropdown-content {
  display: block;
}
.batch-dropdown-item {
  display: block;
  width: 100%;
  padding: 6px 12px;
  border: none;
  background: none;
  color: var(--text);
  font-size: 11px;
  text-align: left;
  cursor: pointer;
}
.batch-dropdown-item:hover {
  background: var(--hover);
}
</style>
