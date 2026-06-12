<script setup lang="ts">
/**
 * RecentVisits — shows recently visited pages/factors with quick re-access.
 * Stored in localStorage, synced across tabs.
 */
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'

const router = useRouter()

interface Visit {
  path: string
  label: string
  type: 'page' | 'factor'
  timestamp: number
}

const visits = ref<Visit[]>([])
const STORAGE_KEY = 'af-recent-visits'
const MAX_VISITS = 20

function load() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    visits.value = raw ? JSON.parse(raw) : []
  } catch(_e) { visits.value = [] }
}

function save() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(visits.value))
  } catch(_e) { /* ignore */ }
}

// Called from router guard or page onMounted
export function recordVisit(path: string, label: string, type: 'page' | 'factor' = 'page') {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    const list: Visit[] = raw ? JSON.parse(raw) : []
    // Remove duplicate
    const idx = list.findIndex(v => v.path === path)
    if (idx >= 0) list.splice(idx, 1)
    // Add to front
    list.unshift({ path, label, type, timestamp: Date.now() })
    // Trim
    if (list.length > MAX_VISITS) list.length = MAX_VISITS
    localStorage.setItem(STORAGE_KEY, JSON.stringify(list))
  } catch(_e) { /* ignore */ }
}

function goTo(path: string) {
  router.push(path)
}

function clear() {
  visits.value = []
  save()
}

function remove(path: string) {
  visits.value = visits.value.filter(v => v.path !== path)
  save()
}

function timeAgo(ts: number): string {
  const diff = Date.now() - ts
  if (diff < 60000) return 'just now'
  if (diff < 3600000) return `${Math.floor(diff / 60000)}m ago`
  if (diff < 86400000) return `${Math.floor(diff / 3600000)}h ago`
  return `${Math.floor(diff / 86400000)}d ago`
}

onMounted(load)

// Expose for use in parent components
defineExpose({ recordVisit, load })
</script>

<template>
  <div v-if="visits.length > 0" class="recent-visits">
    <div class="recent-header">
      <span class="recent-title">Recent</span>
      <button class="recent-clear" @click="clear">Clear</button>
    </div>
    <div class="recent-list">
      <div v-for="v in visits.slice(0, 10)" :key="v.path" class="recent-item">
        <span class="recent-icon">{{ v.type === 'factor' ? '📊' : '📄' }}</span>
        <span class="recent-label" @click="goTo(v.path)">{{ v.label }}</span>
        <span class="recent-time">{{ timeAgo(v.timestamp) }}</span>
        <span class="recent-remove" @click="remove(v.path)">×</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.recent-visits {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 10px;
  margin-top: 8px;
}
.recent-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
}
.recent-title {
  font-size: 10px;
  text-transform: uppercase;
  color: var(--text2);
  font-weight: 600;
  letter-spacing: 0.05em;
}
.recent-clear {
  font-size: 10px;
  color: var(--text2);
  background: none;
  border: none;
  cursor: pointer;
}
.recent-clear:hover { color: var(--text); }
.recent-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.recent-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 3px 6px;
  border-radius: 4px;
  font-size: 11px;
  cursor: pointer;
}
.recent-item:hover { background: var(--hover); }
.recent-icon { font-size: 10px; }
.recent-label {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.recent-time {
  font-size: 9px;
  color: var(--text2);
  font-family: var(--mono);
}
.recent-remove {
  font-size: 12px;
  color: var(--text2);
  opacity: 0;
  transition: opacity 0.15s;
  background: none;
  border: none;
  cursor: pointer;
}
.recent-item:hover .recent-remove { opacity: 1; }
.recent-remove:hover { color: #dc2626; }
</style>
