<script setup lang="ts">
/**
 * NotificationBell — bell icon with unread count + dropdown panel.
 * Polls for new notifications every 10s.
 */
import { ref, computed, onMounted, onUnmounted } from 'vue'
import api from '@/services/client'

interface Notification {
  id: string
  type: string
  title: string
  message: string
  level: 'info' | 'warning' | 'error' | 'success'
  data: Record<string, any>
  created_at: string
  read: boolean
}

const notifications = ref<Notification[]>([])
const unreadCount = computed(() => notifications.value.filter(n => !n.read).length)
const showPanel = ref(false)
const lastPoll = ref('')
let pollTimer: ReturnType<typeof setInterval> | null = null

const levelIcon: Record<string, string> = {
  info: 'ℹ️', warning: '⚠️', error: '❌', success: '✅',
}

async function pollNotifications() {
  try {
    const resp = await api.get('/factor/notifications', {
      params: { since: lastPoll.value || '', unread_only: false, limit: 50 },
    }) as any
    const newNotifs = resp.notifications || []
    // Merge: replace existing by ID, add new ones
    const existingIds = new Set(notifications.value.map(n => n.id))
    for (const n of newNotifs) {
      if (!existingIds.has(n.id)) {
        notifications.value.unshift(n)
        existingIds.add(n.id)
      } else {
        // Update existing
        const idx = notifications.value.findIndex(e => e.id === n.id)
        if (idx >= 0) notifications.value[idx] = n
      }
    }
    if (newNotifs.length > 0) {
      lastPoll.value = newNotifs[0].created_at
    }
  } catch { /* ignore */ }
}

async function markRead(id: string) {
  try {
    await api.post(`/factor/notifications/${id}/read`)
    const n = notifications.value.find(n => n.id === id)
    if (n) n.read = true
  } catch { /* ignore */ }
}

async function markAllRead() {
  try {
    await api.post('/factor/notifications/read-all')
    notifications.value.forEach(n => n.read = true)
  } catch { /* ignore */ }
}

function timeAgo(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime()
  if (diff < 60000) return 'just now'
  if (diff < 3600000) return `${Math.floor(diff / 60000)}m ago`
  if (diff < 86400000) return `${Math.floor(diff / 3600000)}h ago`
  return `${Math.floor(diff / 86400000)}d ago`
}

onMounted(() => {
  pollNotifications()
  // Use SSE for real-time updates (fallback to polling if SSE fails)
  try {
    const eventSource = new EventSource('/api/factor/notifications/stream')
    eventSource.onmessage = (event) => {
      try {
        const notif = JSON.parse(event.data)
        // Add to notifications if not already present
        if (!notifications.value.find(n => n.id === notif.id)) {
          notifications.value.unshift(notif)
        }
      } catch { /* ignore parse errors */ }
    }
    eventSource.onerror = () => {
      // SSE failed, keep polling as fallback
      eventSource.close()
    }
  } catch { /* SSE not supported, polling continues */ }
})
})
onUnmounted(() => { if (pollTimer) clearInterval(pollTimer) })
</script>

<template>
  <div class="notification-bell">
    <button class="bell-btn" @click="showPanel = !showPanel">
      🔔
      <span v-if="unreadCount > 0" class="bell-badge">{{ unreadCount > 9 ? '9+' : unreadCount }}</span>
    </button>

    <div v-if="showPanel" class="notif-panel" @click.stop>
      <div class="notif-header">
        <span class="notif-title">Notifications</span>
        <button v-if="unreadCount > 0" class="notif-mark" @click="markAllRead">Mark all read</button>
      </div>
      <div class="notif-list">
        <div v-if="notifications.length === 0" class="notif-empty">No notifications.</div>
        <div v-for="n in notifications.slice(0, 20)" :key="n.id"
             class="notif-item"
             :class="{ unread: !n.read }"
             @click="markRead(n.id)">
          <span class="notif-icon">{{ levelIcon[n.level] || 'ℹ️' }}</span>
          <div class="notif-content">
            <span class="notif-msg">{{ n.title }}</span>
            <span class="notif-detail">{{ n.message }}</span>
            <span class="notif-time">{{ timeAgo(n.created_at) }}</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.notification-bell { position: relative; display: inline-block; }
.bell-btn {
  position: relative;
  background: none;
  border: none;
  font-size: 16px;
  cursor: pointer;
  padding: 4px;
}
.bell-badge {
  position: absolute;
  top: -2px;
  right: -2px;
  background: #dc2626;
  color: white;
  font-size: 9px;
  font-weight: 700;
  padding: 1px 4px;
  border-radius: 8px;
  min-width: 14px;
  text-align: center;
  line-height: 1;
}

.notif-panel {
  position: absolute;
  top: 100%;
  right: 0;
  z-index: 300;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: 0 8px 32px rgba(0,0,0,0.4);
  width: 320px;
  max-height: 400px;
  display: flex;
  flex-direction: column;
}

.notif-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 12px;
  border-bottom: 1px solid var(--border);
}
.notif-title { font-size: 12px; font-weight: 600; }
.notif-mark {
  font-size: 10px;
  color: var(--primary);
  background: none;
  border: none;
  cursor: pointer;
}

.notif-list {
  overflow-y: auto;
  flex: 1;
}
.notif-item {
  display: flex;
  gap: 8px;
  padding: 8px 12px;
  border-bottom: 1px solid var(--border);
  cursor: pointer;
  transition: background 0.15s;
}
.notif-item:hover { background: var(--hover); }
.notif-item.unread { background: rgba(64,158,255,0.04); }
.notif-icon { font-size: 14px; flex-shrink: 0; }
.notif-content { flex: 1; min-width: 0; }
.notif-msg { display: block; font-size: 11px; font-weight: 500; }
.notif-detail { display: block; font-size: 10px; color: var(--text2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.notif-time { display: block; font-size: 9px; color: var(--text2); font-family: var(--mono); }
.notif-empty { padding: 24px 12px; text-align: center; color: var(--text2); font-size: 12px; }
</style>
