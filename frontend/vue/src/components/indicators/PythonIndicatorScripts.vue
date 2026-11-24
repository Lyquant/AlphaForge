<script setup lang="ts">
import { onMounted, ref } from 'vue'
import AfModal from '../AfModal.vue'
import { t } from '../../i18n'
import { scriptsApi } from '../../services/indicators'
import type { ScriptRow } from '../../services/indicators'
import { useToast } from '../../stores/toast'

const emit = defineEmits<{ refresh: [] }>()
const { addToast } = useToast()

const scripts = ref<ScriptRow[]>([])
const scriptOpen = ref(false)
const scriptEditing = ref<string | null>(null)
const scriptKey = ref('')
const scriptName = ref('')
const scriptAuthor = ref('')
const scriptSource = ref('')
const scriptStatus = ref('draft')
const scriptError = ref('')
const scriptBusy = ref(false)
const scriptVersions = ref<any[]>([])
const rollbackVersion = ref<number | null>(null)

const SCRIPT_TEMPLATE = `from alphaforge.runtime import indicator, Input

@indicator(
    key="user_ma",
    label="User MA",
    overlay=True,
    bars_back=250,
    inputs=[Input.int("window", "Window", 20, 1, 200)],
    outputs=["ma"],
)
class UserMA:
    def on_bar(self, bar, ctx):
        ctx.plot("ma", ctx.ta.sma(self.window), color="#3b82f6")
`

function formatError(e: any): string {
  const detail = e?.response?.data?.detail
  if (Array.isArray(detail)) return detail.join('; ')
  return typeof detail === 'string' ? detail : e?.message || 'Request failed'
}

async function loadScriptVersions(key: string) {
  try {
    const res = (await scriptsApi.versions(key)) as any
    scriptVersions.value = res.versions || []
    rollbackVersion.value = scriptVersions.value[0]?.version ?? null
  } catch {
    scriptVersions.value = []
    rollbackVersion.value = null
  }
}

async function loadScripts() {
  try {
    const res = (await scriptsApi.list()) as any
    scripts.value = res.scripts || []
  } catch {
    scripts.value = []
  }
}

function newScript() {
  scriptEditing.value = null
  scriptKey.value = ''
  scriptName.value = ''
  scriptAuthor.value = ''
  scriptSource.value = SCRIPT_TEMPLATE
  scriptStatus.value = 'draft'
  scriptError.value = ''
  scriptVersions.value = []
  rollbackVersion.value = null
  scriptOpen.value = true
}

async function editScript(row: ScriptRow) {
  try {
    const detail = (await scriptsApi.get(row.script_key)) as any
    scriptEditing.value = detail.script_key
    scriptKey.value = detail.script_key
    scriptName.value = detail.name || ''
    scriptAuthor.value = detail.author || ''
    scriptSource.value = detail.source || ''
    scriptStatus.value = detail.status || 'draft'
    scriptError.value = detail.error || ''
    await loadScriptVersions(detail.script_key)
    scriptOpen.value = true
  } catch (e: any) {
    addToast(formatError(e), 'error')
  }
}

async function saveScript(): Promise<boolean> {
  scriptBusy.value = true
  scriptError.value = ''
  try {
    if (scriptEditing.value) {
      await scriptsApi.update(scriptEditing.value, {
        source: scriptSource.value,
        author: scriptAuthor.value,
      })
    } else {
      const key = scriptKey.value.trim().toLowerCase()
      const created = (await scriptsApi.create({
        key,
        name: scriptName.value || key,
        source: scriptSource.value,
        author: scriptAuthor.value,
      })) as any
      scriptEditing.value = created.script_key
      scriptKey.value = created.script_key
    }
    await loadScripts()
    const row = scripts.value.find(s => s.script_key === scriptEditing.value)
    scriptStatus.value = row?.status || 'draft'
    addToast('Script saved', 'success')
    return true
  } catch (e: any) {
    scriptError.value = formatError(e)
    addToast(scriptError.value, 'error')
    return false
  } finally {
    scriptBusy.value = false
  }
}

async function validateScript() {
  if (!scriptEditing.value && !(await saveScript())) return
  if (!scriptEditing.value) return
  scriptBusy.value = true
  scriptError.value = ''
  try {
    const res = (await scriptsApi.validate(scriptEditing.value)) as any
    scriptStatus.value = res.status || 'validated'
    scriptError.value = res.error || ''
    await loadScripts()
    addToast('Validated', 'success')
  } catch (e: any) {
    scriptError.value = formatError(e)
    addToast(scriptError.value, 'error')
  } finally {
    scriptBusy.value = false
  }
}

async function activateScript() {
  if (!scriptEditing.value) return
  scriptBusy.value = true
  try {
    const res = (await scriptsApi.activate(scriptEditing.value)) as any
    scriptStatus.value = res.status || 'active'
    await Promise.all([loadScripts(), emit('refresh')])
    addToast('Activated — the script is now in the library', 'success')
  } catch (e: any) {
    scriptError.value = formatError(e)
    addToast(scriptError.value, 'error')
  } finally {
    scriptBusy.value = false
  }
}

async function disableScript() {
  if (!scriptEditing.value) return
  scriptBusy.value = true
  try {
    const res = (await scriptsApi.disable(scriptEditing.value)) as any
    scriptStatus.value = res.status || 'disabled'
    await Promise.all([loadScripts(), emit('refresh')])
    addToast('Disabled', 'success')
  } catch (e: any) {
    scriptError.value = formatError(e)
    addToast(scriptError.value, 'error')
  } finally {
    scriptBusy.value = false
  }
}

async function rollbackScript() {
  if (!scriptEditing.value || rollbackVersion.value === null) return
  scriptBusy.value = true
  try {
    const res = (await scriptsApi.rollback(scriptEditing.value, rollbackVersion.value)) as any
    scriptStatus.value = res.status || 'draft'
    scriptSource.value = res.source || scriptSource.value
    scriptError.value = ''
    await loadScriptVersions(scriptEditing.value)
    await loadScripts()
    addToast(`Rolled back to v${rollbackVersion.value}`, 'success')
  } catch (e: any) {
    scriptError.value = formatError(e)
    addToast(scriptError.value, 'error')
  } finally {
    scriptBusy.value = false
  }
}

async function removeScript() {
  if (!scriptEditing.value) return
  if (!window.confirm(`Delete ${scriptEditing.value} and all its versions?`)) return
  scriptBusy.value = true
  try {
    await scriptsApi.remove(scriptEditing.value)
    scriptOpen.value = false
    scriptEditing.value = null
    await Promise.all([loadScripts(), emit('refresh')])
    addToast('Deleted', 'success')
  } catch (e: any) {
    scriptError.value = formatError(e)
    addToast(scriptError.value, 'error')
  } finally {
    scriptBusy.value = false
  }
}



onMounted(() => {
  void loadScripts()
})
</script>

<template>
  <button class="btn btn-sm" @click="newScript">{{ t('Python indicator') }}</button>
    <AfModal v-if="scriptOpen" title="Python indicator" size="lg" @close="scriptOpen = false">
      <div v-if="scripts.length" class="script-list">
        <button v-for="s in scripts" :key="s.script_key" class="script-row" @click="editScript(s)">
          <span class="script-name">{{ s.name }}</span>
          <span class="script-hint">v{{ s.version }}</span>
          <span class="script-status" :class="s.status">{{ s.status }}</span>
        </button>
      </div>
      <div class="script-form">
        <div class="form-row">
          <label>Key</label>
          <input
            v-model="scriptKey"
            :disabled="!!scriptEditing"
            class="param-input wide"
            placeholder="user_my_indicator"
          />
        </div>
        <div class="form-row">
          <label>Name</label>
          <input v-model="scriptName" class="param-input wide" placeholder="My indicator" />
        </div>
        <div class="form-row">
          <label>Author</label>
          <input v-model="scriptAuthor" class="param-input wide" placeholder="optional" />
        </div>
        <div class="script-meta">
          <span class="script-status" :class="scriptStatus">{{ scriptStatus || 'draft' }}</span>
          <span v-if="scriptError" class="script-error">{{ scriptError }}</span>
        </div>
        <div v-if="scriptVersions.length" class="form-row version-row">
          <label>Version</label>
          <select v-model="rollbackVersion" class="param-input wide">
            <option v-for="version in scriptVersions" :key="version.version" :value="version.version">
              v{{ version.version }} — {{ version.note || 'saved' }}
            </option>
          </select>
          <button
            class="btn btn-sm"
            :disabled="scriptBusy || rollbackVersion === null"
            @click="rollbackScript"
          >
            Rollback
          </button>
        </div>
        <textarea
          v-model="scriptSource"
          class="code-editor mono"
          spellcheck="false"
          wrap="off"
        ></textarea>
        <div class="sub">
          SDK: <span class="mono">@indicator(...)</span> + <span class="mono">on_bar(bar, ctx)</span>;
          outputs via <span class="mono">ctx.plot</span>, <span class="mono">ctx.alert</span>,
          <span class="mono">ctx.ta.*</span>.
        </div>
      </div>
      <template #footer>
        <button class="btn btn-sm" :disabled="scriptBusy" @click="saveScript">Save</button>
        <button
          class="btn btn-sm"
          :disabled="scriptBusy || (!scriptEditing && !scriptKey)"
          @click="validateScript"
        >
          Validate
        </button>
        <button
          class="btn btn-primary btn-sm"
          :disabled="scriptBusy || !scriptEditing"
          @click="activateScript"
        >
          Activate
        </button>
        <button
          class="btn btn-sm"
          :disabled="scriptBusy || !scriptEditing"
          @click="disableScript"
        >
          Disable
        </button>
        <button
          class="btn btn-sm danger"
          :disabled="scriptBusy || !scriptEditing"
          @click="removeScript"
        >
          Delete
        </button>
      </template>
    </AfModal>

</template>

<style scoped>
.script-list { display: flex; flex-direction: column; gap: 2px; margin-bottom: 10px; max-height: 160px; overflow: auto; }
.script-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  margin-top: 6px;
  padding: 4px 6px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: transparent;
  color: var(--text);
  font-size: 11px;
  cursor: pointer;
  text-align: left;
}
.script-row:hover { background: var(--hover, rgba(0, 0, 0, 0.04)); }
.script-name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.script-hint { flex: none; font-size: 9px; color: var(--text2); }
.script-status {
  flex: none;
  padding: 1px 6px;
  border-radius: 99px;
  font-size: 9px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  background: #e5e7eb;
  color: #374151;
}
.script-status.active { background: #dcfce7; color: #166534; }
.script-status.validated { background: #dbeafe; color: #1e40af; }
.script-status.draft { background: #fef3c7; color: #92400e; }
.script-status.disabled { background: #f3f4f6; color: #6b7280; }
.script-form { display: flex; flex-direction: column; gap: 8px; }
.script-form .form-row { display: flex; align-items: center; gap: 8px; }
.script-form .form-row label { width: 64px; font-size: 11px; color: var(--text2); }
.version-row select { flex: 1; }
.script-meta { display: flex; align-items: center; gap: 10px; min-height: 20px; }
.script-error { color: #b91c1c; font-size: 11px; }
.code-editor {
  width: 100%;
  min-height: 360px;
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: #0f172a;
  color: #e2e8f0;
  font-size: 12px;
  line-height: 1.5;
  resize: vertical;
  tab-size: 4;
}

</style>
