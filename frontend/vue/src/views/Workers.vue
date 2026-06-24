<script setup lang="ts">
/**
 * Workers — worker node status, env availability, and queue health.
 * Replaces the GPU/system/cluster sections of the old Monitor.vue.
 * GPU and system resources belong in System Health, not Tasks.
 */
import { ref, onMounted, onUnmounted } from 'vue'
import { usePolling, useStatusColor } from '../composables'
import api from '../services/client'

const { statusColor } = useStatusColor()

const health = ref<any>(null)
const loading = ref(true)

async function loadHealth() {
  try {
    const resp: any = await api.get('/tasks/health')
    health.value = resp
  } catch(e) { health.value = null }
  finally { loading.value = false }
}

function fmtTime(ts: string | null) {
  if (!ts) return 'never'
  const diff = Date.now() - new Date(ts).getTime()
  if (diff < 60000) return `${Math.round(diff / 1000)}s ago`
  if (diff < 3600000) return `${Math.round(diff / 60000)}m ago`
  return `${Math.round(diff / 3600000)}h ago`
}

function hwBarClass(pct: number | undefined): string {
  if (!pct) return 'hw-low'
  if (pct > 80) return 'hw-high'
  if (pct > 60) return 'hw-mid'
  return 'hw-low'
}

const { start, stop } = usePolling(loadHealth, 10000)
onMounted(() => { loadHealth(); start() })
onUnmounted(stop)
</script>

<template>
  <div>
    <div class="page-header">
      <h2>Workers</h2>
      <span v-if="health" class="subtitle">{{ health.online_nodes }} / {{ health.node_count }} online</span>
    </div>

    <div v-if="loading" class="loading">Loading...</div>
    <div v-else-if="health">
      <!-- Env Coverage -->
      <div class="section-card">
        <h3 class="section-title">Environment Coverage</h3>
        <p class="section-desc">Which task types can be executed by currently available workers</p>
        <div class="env-grid">
          <div v-for="(info, env) in health.env_coverage" :key="env" class="env-card" :class="{ inactive: !info.can_execute }">
            <div class="env-header">
              <span class="env-name">{{ env }}</span>
              <span class="env-dot" :class="info.can_execute ? 'on' : 'off'"></span>
            </div>
            <div class="env-info">
              <span>Workers: <strong>{{ info.online_workers }}</strong></span>
              <span>Types: <code>{{ info.compatible_types.join(', ') }}</code></span>
              <span v-if="info.queue_backlog > 0" class="backlog">Queue: {{ info.queue_backlog }}</span>
              <span v-else class="idle">No backlog</span>
            </div>
          </div>
        </div>
      </div>

      <!-- Worker Nodes -->
      <div class="section-card">
        <h3 class="section-title">Worker Nodes</h3>
        <div class="node-grid">
          <div v-for="node in health.nodes" :key="node.id" class="node-card" :class="node.status">
            <div class="node-header">
              <span class="node-name">{{ node.name }}</span>
              <span class="badge" :class="node.status === 'online' ? 'green' : node.status === 'busy' ? 'amber' : 'red'">{{ node.status }}</span>
            </div>
            <div class="node-body">
              <div class="node-row"><span class="label">Host</span><span class="mono">{{ node.hostname || '—' }}</span></div>
              <div class="node-row"><span class="label">Envs</span><span class="mono env-list">{{ (node.envs || []).join(', ') }}</span></div>
              <!-- Hardware Resources -->
              <div v-if="node.hardware" class="hardware-section">
                <div class="hardware-row">
                  <div class="hw-item">
                    <span class="hw-label">CPU</span>
                    <span class="hw-value">{{ node.hardware.cpu_cores }}c</span>
                    <div class="hw-bar"><div class="hw-fill" :style="{ width: (node.hardware.cpu_pct || 0) + '%' }" :class="hwBarClass(node.hardware.cpu_pct)"></div></div>
                    <span class="hw-pct">{{ node.hardware.cpu_pct?.toFixed(0) }}%</span>
                  </div>
                  <div class="hw-item">
                    <span class="hw-label">Mem</span>
                    <span class="hw-value">{{ node.hardware.memory_gb?.toFixed(1) }}GB</span>
                    <div class="hw-bar"><div class="hw-fill" :style="{ width: (node.hardware.memory_pct || 0) + '%' }" :class="hwBarClass(node.hardware.memory_pct)"></div></div>
                    <span class="hw-pct">{{ node.hardware.memory_pct?.toFixed(0) }}%</span>
                  </div>
                </div>
                <div class="hardware-row">
                  <div class="hw-item">
                    <span class="hw-label">Disk</span>
                    <span class="hw-value">{{ node.hardware.disk_gb?.toFixed(0) }}GB</span>
                  </div>
                  <div class="hw-item">
                    <span class="hw-label">GPU</span>
                    <span class="hw-value">{{ node.hardware.gpu_count || 0 }}x {{ node.hardware.gpu_name || '—' }}</span>
                  </div>
                </div>
              </div>
              <div v-else>
                <div class="node-row"><span class="label">Python</span><span class="mono">{{ node.system_info?.python || '—' }}</span></div>
              </div>
              <div class="node-row"><span class="label">Current</span><span class="mono">{{ node.current_task_id || 'idle' }}</span></div>
              <div class="node-row"><span class="label">Results</span><span>{{ node.total_completed }} done / {{ node.total_failed }} failed</span></div>
              <div class="node-row"><span class="label">Heartbeat</span><span>{{ fmtTime(node.last_heartbeat) }}</span></div>
            </div>
          </div>
          <div v-if="!health.nodes?.length" class="empty">No workers registered</div>
        </div>
      </div>

      <!-- Queue Depth by Type -->
      <div v-if="Object.keys(health.queue_by_type || {}).length" class="section-card">
        <h3 class="section-title">Active Tasks by Type</h3>
        <table class="af">
          <thead><tr><th>Type</th><th>Required Env</th><th>Queued</th><th>Assigned</th><th>Running</th></tr></thead>
          <tbody>
            <tr v-for="(info, type) in health.queue_by_type" :key="type">
              <td class="mono">{{ type }}</td>
              <td class="mono">{{ info.required_env }}</td>
              <td>{{ info.queued }}</td>
              <td>{{ info.assigned }}</td>
              <td>{{ info.running }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.subtitle { font-size: 12px; color: var(--text2); }
.loading { text-align: center; color: var(--text2); padding: 30px; }

.section-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px; margin-bottom: 16px; }
.section-title { font-size: 14px; font-weight: 600; margin: 0 0 4px; }
.section-desc { font-size: 11px; color: var(--text2); margin: 0 0 12px; }

.env-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 8px; }
.env-card { padding: 12px; background: var(--bg); border-radius: 6px; border: 1px solid var(--border); }
.env-card.inactive { opacity: 0.6; border-color: var(--text2); }
.env-header { display: flex; align-items: center; gap: 6px; margin-bottom: 8px; }
.env-name { font-size: 13px; font-weight: 700; text-transform: uppercase; }
.env-dot { width: 8px; height: 8px; border-radius: 50%; }
.env-dot.on { background: var(--green); }
.env-dot.off { background: var(--text2); }
.env-info { display: flex; flex-direction: column; gap: 2px; font-size: 11px; color: var(--text2); }
.env-info code { font-family: var(--mono); font-size: 10px; }
.backlog { color: var(--amber); font-weight: 600; }
.idle { color: var(--green); }

.node-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px; }
.node-card { padding: 12px; background: var(--bg); border-radius: 8px; border: 1px solid var(--border); border-left: 3px solid var(--green); }
.node-card.busy { border-left-color: var(--primary); }
.node-card.stale { border-left-color: var(--amber); }
.node-card.offline { border-left-color: var(--text2); opacity: 0.6; }
.node-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.node-name { font-size: 13px; font-weight: 600; }
.badge { font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 500; }
.badge.green { background: #dcfce7; color: #15803d; }
.badge.amber { background: #fef3c7; color: #d97706; }
.badge.red { background: #fef2f2; color: #dc2626; }
.node-body { display: flex; flex-direction: column; gap: 4px; font-size: 11px; }
.node-row { display: flex; justify-content: space-between; }
.label { color: var(--text2); }
.mono { font-family: var(--mono); }
.env-list { font-size: 10px; }

/* Hardware Resources */
.hardware-section { margin-top: 4px; padding-top: 4px; border-top: 1px dashed var(--border); }
.hardware-row { display: flex; gap: 8px; margin-top: 2px; }
.hw-item { flex: 1; display: flex; flex-direction: column; gap: 1px; }
.hw-label { font-size: 9px; color: var(--text2); text-transform: uppercase; font-weight: 600; }
.hw-value { font-size: 10px; font-family: var(--mono); }
.hw-bar { height: 3px; background: var(--border); border-radius: 2px; overflow: hidden; margin-top: 1px; }
.hw-fill { height: 100%; border-radius: 2px; transition: width 0.3s; }
.hw-fill.hw-low { background: var(--green); }
.hw-fill.hw-mid { background: var(--amber); }
.hw-fill.hw-high { background: var(--red); }
.hw-pct { font-size: 9px; color: var(--text2); font-family: var(--mono); }

.af { width: 100%; border-collapse: collapse; font-size: 11px; }
.af th { text-align: left; padding: 7px 8px; color: var(--text2); font-weight: 600; font-size: 10px; text-transform: uppercase; border-bottom: 1px solid var(--border); }
.af td { padding: 6px 8px; border-bottom: 1px solid var(--border); }

.empty { text-align: center; color: var(--text2); padding: 20px; font-size: 13px; }
</style>
