<script setup lang="ts">
/**
 * Research Notes — record findings, link factors, tag & search.
 */
import { ref, computed, onMounted } from 'vue'
import { notesApi, factorsApi } from '@/services/factors'
import ResearchWorkflowNav from '@/components/ResearchWorkflowNav.vue'

interface Note {
  id: string
  title: string
  factors: string[]
  notes: string
  tags: string[]
  method: string
  top_n: number | null
  stock_pool: string
  sharpe: number | null
  annual_return: number | null
  max_drawdown: number | null
  win_rate: number | null
  created_at: string
}

const notes = ref<Note[]>([])
const loading = ref(false)
const searchQuery = ref('')
const tagFilter = ref('')

const currentView = ref<'list' | 'create' | 'detail'>('list')
const selectedNote = ref<Note | null>(null)

// Create form — simplified: title + notes + tags, metrics auto-filled from context
const newNote = ref({
  title: '',
  factors: [] as string[],
  notes: '',
  tags: '',
})

// Context: when navigated from an analysis page, auto-fill metrics
const noteContext = ref<any>(null)

const availableFactors = ref<any[]>([])
const factorSearch = ref('')
const pools = ref<any[]>([])

const filteredFactors = computed(() => {
  if (!factorSearch.value) return availableFactors.value
  const q = factorSearch.value.toLowerCase()
  return availableFactors.value.filter(f => f.factor_name.toLowerCase().includes(q))
})

const filteredNotes = computed(() => {
  let result = [...notes.value]
  if (tagFilter.value) result = result.filter(n => n.tags?.includes(tagFilter.value))
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    result = result.filter(n =>
      (n.title || '').toLowerCase().includes(q) ||
      (n.notes || '').toLowerCase().includes(q) ||
      (n.factors || []).some(f => f.toLowerCase().includes(q))
    )
  }
  return result
})

const allTags = computed(() => {
  const s = new Set<string>()
  for (const n of notes.value) (n.tags || []).forEach(t => s.add(t))
  return [...s].sort()
})

const stats = computed(() => ({
  total: notes.value.length,
  tagged: notes.value.filter(n => n.tags?.length).length,
  withFactors: notes.value.filter(n => n.factors?.length).length,
  uniqueFactors: new Set(notes.value.flatMap(n => n.factors || [])).size,
}))

async function loadNotes() {
  loading.value = true
  try {
    const resp = await notesApi.list({ limit: 200 }) as any
    notes.value = resp.notes || resp || []
  } catch(_e) { /* ignored */ }
  finally { loading.value = false }
}

async function loadFactors() {
  try {
    const resp = await factorsApi.listFactorsWithIC() as any
    availableFactors.value = (resp.factors || []).filter((f: any) => f.ic_mean != null)
  } catch(_e) { availableFactors.value = [] }
}

async function loadPools() {
  try { pools.value = (await factorsApi.listStockPools() as any).pools || [] } catch(_e) { /* ignored */ }
}

function toggleFactor(name: string) {
  const idx = newNote.value.factors.indexOf(name)
  if (idx >= 0) newNote.value.factors.splice(idx, 1)
  else newNote.value.factors.push(name)
}

async function createNote() {
  if (!newNote.value.title.trim()) return
  try {
    await notesApi.create({
      title: newNote.value.title,
      factors: newNote.value.factors,
      notes: newNote.value.notes,
      tags: newNote.value.tags.split(',').map(s => s.trim()).filter(Boolean),
      method: noteContext.value?.method ?? undefined,
      top_n: noteContext.value?.top_n ?? undefined,
      stock_pool: noteContext.value?.stock_pool ?? undefined,
      sharpe: noteContext.value?.sharpe ?? undefined,
      annual_return: noteContext.value?.annual_return ?? undefined,
      max_drawdown: noteContext.value?.max_drawdown ?? undefined,
      win_rate: noteContext.value?.win_rate ?? undefined,
    })
    newNote.value = { title: '', factors: [], notes: '', tags: '' }
    noteContext.value = null
    currentView.value = 'list'
    await loadNotes()
  } catch (e: any) { alert(e?.response?.data?.detail || 'Failed to create note') }
}

async function deleteNote(id: string) {
  if (!confirm('Delete this note?')) return
  try { await notesApi.delete(id); await loadNotes() } catch(_e) { /* ignored */ }
}

function viewNote(note: Note) {
  selectedNote.value = note
  currentView.value = 'detail'
}

const editingNote = ref<Note | null>(null)
const editForm = ref({ title: '', notes: '', tags: '' })

function startEditNote(note: Note) {
  editingNote.value = note
  editForm.value = { title: note.title, notes: note.notes, tags: (note.tags || []).join(', ') }
  currentView.value = 'edit'
}

async function saveEditedNote() {
  if (!editingNote.value || !editForm.value.title.trim()) return
  try {
    await notesApi.update(editingNote.value.id, {
      title: editForm.value.title,
      notes: editForm.value.notes,
      tags: editForm.value.tags.split(',').map(s => s.trim()).filter(Boolean),
    })
    editingNote.value = null
    currentView.value = 'list'
    await loadNotes()
  } catch (e: any) { alert(e?.response?.data?.detail || 'Failed to update note') }
}

function fmtDate(d: string) { return d ? d.slice(5, 16).replace('T', ' ') : '—' }

onMounted(async () => {
  await loadFactors()
  await loadPools()
  await loadNotes()
  // Parse context from URL query params for auto-fill
  const q = route.query
  if (q.factor) {
    noteContext.value = { factors: [q.factor] }
    if (q.sharpe) noteContext.value.sharpe = Number(q.sharpe)
    if (q.ic_mean) noteContext.value.ic_mean = Number(q.ic_mean)
    if (q.ic_ir) noteContext.value.ic_ir = Number(q.ic_ir)
    if (q.stock_pool) noteContext.value.stock_pool = q.stock_pool
    newNote.value.factors = [q.factor as string]
    newNote.value.title = `Note on ${q.factor}`
  }
  if (q.factors) {
    const fs = (q.factors as string).split(',').map(s => s.trim())
    noteContext.value = { factors: fs }
    newNote.value.factors = fs
    newNote.value.title = `Note on ${fs.join(', ')}`
  }
})
</script>

<template>
  <div>
    <ResearchWorkflowNav />
    <div class="page-header">
      <div>
        <h2>Research Notes</h2>
        <span class="stats">Record factor research findings and insights</span>
      </div>
      <div style="display: flex; gap: 8px;">
        <button v-if="currentView !== 'list'" class="btn btn-sm" @click="backToList">← Back</button>
        <button v-if="currentView === 'list'" class="btn btn-primary btn-sm" @click="currentView = 'create'">+ New Note</button>
      </div>
    </div>

    <!-- Stats -->
    <div class="stats-row" v-if="currentView === 'list'">
      <div class="stat-card"><span class="stat-value">{{ stats.total }}</span><span class="stat-label">Notes</span></div>
      <div class="stat-card"><span class="stat-value">{{ stats.tagged }}</span><span class="stat-label">Tagged</span></div>
      <div class="stat-card"><span class="stat-value">{{ stats.withFactors }}</span><span class="stat-label">Linked</span></div>
      <div class="stat-card"><span class="stat-value">{{ stats.uniqueFactors }}</span><span class="stat-label">Factors</span></div>
    </div>

    <!-- ═══ List View ═══ -->
    <template v-if="currentView === 'list'">
      <div class="toolbar">
        <input v-model="searchQuery" type="text" class="search-input" placeholder="Search notes..." />
        <div class="filter-row">
          <span class="filter-label">Tag:</span>
          <button class="filter-btn" :class="{ active: !tagFilter }" @click="tagFilter = ''">All</button>
          <button v-for="t in allTags" :key="t" class="filter-btn" :class="{ active: tagFilter === t }" @click="tagFilter = t">{{ t }}</button>
        </div>
      </div>

      <div v-if="loading" class="loading">Loading...</div>
      <div v-else-if="filteredNotes.length === 0" class="empty-state">
        <p>No notes yet. Click "+ New Note" to record your findings.</p>
      </div>
      <div v-else class="notes-grid">
        <div v-for="note in filteredNotes" :key="note.id" class="note-card" @click="viewNote(note)">
          <div class="note-title">{{ note.title || 'Untitled' }}</div>
          <div class="note-meta">
            <span v-if="note.factors?.length" class="note-factors">{{ note.factors.join(', ') }}</span>
          </div>
          <div class="note-tags">
            <span v-for="tag in (note.tags || [])" :key="tag" class="tag">{{ tag }}</span>
          </div>
          <div class="note-date">{{ fmtDate(note.created_at) }}</div>
          <div class="note-actions" @click.stop>
            <button class="btn btn-xs btn-danger" @click="deleteNote(note.id)">×</button>
          </div>
        </div>
      </div>
    </template>

    <!-- ═══ Create View ═══ -->
    <template v-if="currentView === 'create'">
      <div class="create-layout">
        <div class="left-panel">
          <div class="card">
            <div class="card-header"><span class="card-title">Title</span></div>
            <input v-model="newNote.title" class="input-full" placeholder="Note title..." />
          </div>
          <div v-if="newNote.factors.length" class="card">
            <div class="card-header"><span class="card-title">Related Factors ({{ newNote.factors.length }})</span></div>
            <div class="factor-tags-inline">
              <span v-for="f in newNote.factors" :key="f" class="factor-tag">{{ f }}</span>
            </div>
          </div>
          <div v-if="noteContext" class="card context-card">
            <div class="card-header"><span class="card-title">Auto-filled Metrics</span></div>
            <div class="context-metrics">
              <span v-if="noteContext.sharpe != null">Sharpe: <strong>{{ noteContext.sharpe.toFixed(2) }}</strong></span>
              <span v-if="noteContext.ic_mean != null">IC: <strong>{{ (noteContext.ic_mean * 100).toFixed(2) }}%</strong></span>
              <span v-if="noteContext.ic_ir != null">IR: <strong>{{ noteContext.ic_ir.toFixed(2) }}</strong></span>
              <span v-if="noteContext.stock_pool">Pool: <strong>{{ noteContext.stock_pool }}</strong></span>
            </div>
          </div>
          <div class="card">
            <div class="card-header"><span class="card-title">Add More Factors (optional)</span></div>
            <input v-model="factorSearch" class="input-full" placeholder="Search factors..." />
            <div class="factor-list">
              <div v-for="f in filteredFactors" :key="f.factor_name"
                   class="factor-item" :class="{ selected: newNote.factors.includes(f.factor_name) }"
                   @click="toggleFactor(f.factor_name)">
                <span class="factor-name">{{ f.factor_name }}</span>
                <span class="factor-ic">{{ f.ic_mean != null ? (f.ic_mean * 100).toFixed(2) + '%' : '—' }}</span>
              </div>
            </div>
          </div>
        </div>

        <div class="right-panel">
          <div class="card">
            <div class="card-header"><span class="card-title">Notes</span></div>
            <textarea v-model="newNote.notes" class="textarea-full" rows="12" placeholder="Write your findings..."></textarea>
          </div>
          <div class="card">
            <div class="card-header"><span class="card-title">Tags (comma separated)</span></div>
            <input v-model="newNote.tags" class="input-full" placeholder="e.g. momentum, low-ic" />
          </div>
          <button class="btn btn-primary" :disabled="!newNote.title.trim() || !newNote.notes.trim()" @click="createNote">Save Note</button>
        </div>
      </div>
    </template>

    <!-- ═══ Detail View ═══ -->
    <template v-if="currentView === 'detail' && selectedNote">
      <div class="card note-detail">
        <div class="detail-header">
          <h3>{{ selectedNote.title || 'Untitled' }}</h3>
          <div class="detail-meta">
            <span>{{ fmtDate(selectedNote.created_at) }}</span>
            <span v-if="selectedNote.stock_pool">Pool: {{ selectedNote.stock_pool }}</span>
            <span v-if="selectedNote.method">Method: {{ selectedNote.method }}</span>
          </div>
        </div>
        <div class="detail-tags">
          <span v-for="tag in (selectedNote.tags || [])" :key="tag" class="tag">{{ tag }}</span>
        </div>
        <div v-if="selectedNote.factors?.length" class="detail-factors">
          <strong>Factors:</strong> {{ selectedNote.factors.join(', ') }}
        </div>
        <div v-if="selectedNote.notes" class="detail-notes">
          <strong>Notes:</strong>
          <p class="notes-content">{{ selectedNote.notes }}</p>
        </div>
        <div v-if="selectedNote.sharpe != null || selectedNote.annual_return != null" class="detail-metrics">
          <span v-if="selectedNote.sharpe != null">Sharpe: {{ selectedNote.sharpe.toFixed(2) }}</span>
          <span v-if="selectedNote.annual_return != null">Return: {{ (selectedNote.annual_return * 100).toFixed(2) }}%</span>
          <span v-if="selectedNote.max_drawdown != null">MaxDD: {{ (selectedNote.max_drawdown * 100).toFixed(2) }}%</span>
          <span v-if="selectedNote.win_rate != null">WR: {{ (selectedNote.win_rate * 100).toFixed(1) }}%</span>
        </div>
        <div class="detail-actions">
          <button class="btn btn-sm" @click="startEditNote(selectedNote)">✏️ Edit</button>
          <button class="btn btn-sm btn-danger" @click="deleteNote(selectedNote.id)">🗑 Delete</button>
        </div>
      </div>
    </template>

    <!-- ═══ Edit View ═══ -->
    <template v-if="currentView === 'edit' && editingNote">
      <div class="create-layout">
        <div class="right-panel">
          <div class="card">
            <div class="card-header"><span class="card-title">Title</span></div>
            <input v-model="editForm.title" class="input-full" placeholder="Note title..." />
          </div>
          <div class="card">
            <div class="card-header"><span class="card-title">Notes</span></div>
            <textarea v-model="editForm.notes" class="textarea-full" rows="12" placeholder="Write your findings..."></textarea>
          </div>
          <div class="card">
            <div class="card-header"><span class="card-title">Tags (comma separated)</span></div>
            <input v-model="editForm.tags" class="input-full" placeholder="e.g. momentum, low-ic" />
          </div>
          <div style="display: flex; gap: 8px;">
            <button class="btn btn-primary" :disabled="!editForm.title.trim() || !editForm.notes.trim()" @click="saveEditedNote">Save Changes</button>
            <button class="btn" @click="backToList">Cancel</button>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.page-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.stats { font-size: 11px; color: var(--text2); margin-left: 12px; }

.stats-row { display: flex; gap: 8px; margin-bottom: 16px; }
.stat-card { flex: 1; background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; text-align: center; }
.stat-value { font-size: 22px; font-weight: 700; display: block; }
.stat-label { font-size: 11px; color: var(--text2); }

.card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; margin-bottom: 12px; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.card-title { font-size: 13px; font-weight: 600; }

.toolbar { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; }
.filter-row { display: flex; align-items: center; gap: 4px; }
.filter-label { font-size: 11px; color: var(--text2); }
.filter-btn { padding: 3px 8px; font-size: 10px; border: 1px solid var(--border); border-radius: 4px; background: var(--card); color: var(--text2); cursor: pointer; }
.filter-btn.active { background: var(--primary); color: white; border-color: var(--primary); }
.search-input { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; }

.notes-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; }
.note-card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px; cursor: pointer; position: relative; }
.note-card:hover { border-color: var(--primary); }
.note-title { font-weight: 600; font-size: 14px; margin-bottom: 6px; }
.note-meta { font-size: 11px; color: var(--text2); margin-bottom: 6px; }
.note-factors { font-family: var(--mono); font-size: 10px; color: var(--primary); }
.note-tags { display: flex; gap: 4px; margin-bottom: 6px; }
.note-date { font-size: 10px; color: var(--text2); }
.note-actions { position: absolute; top: 8px; right: 8px; }

.tag { font-size: 10px; padding: 1px 6px; background: var(--selected-bg); color: var(--primary); border-radius: 3px; }

.loading { text-align: center; padding: 60px; color: var(--text2); }
.empty-state { text-align: center; color: var(--text2); font-size: 13px; padding: 60px; }

.create-layout { display: grid; grid-template-columns: 300px 1fr; gap: 16px; align-items: start; }
.left-panel { display: flex; flex-direction: column; gap: 12px; position: sticky; top: 16px; }
.right-panel { display: flex; flex-direction: column; gap: 12px; min-width: 0; }

.input-full { width: 100%; padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box; }
.input-sm { width: 100%; padding: 4px 6px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font-size: 11px; }
.textarea-full { width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--text); font-size: 12px; resize: vertical; box-sizing: border-box; }

.metrics-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.metrics-grid label { display: flex; flex-direction: column; gap: 2px; font-size: 11px; color: var(--text2); }

.factor-list { max-height: 250px; overflow-y: auto; }
.factor-item { display: flex; justify-content: space-between; padding: 5px 10px; font-size: 12px; border-radius: 4px; cursor: pointer; }
.factor-item:hover { background: var(--hover); }
.factor-item.selected { background: var(--selected-bg); border-left: 3px solid var(--primary); }
.factor-name { font-weight: 500; }
.factor-ic { font-size: 11px; color: var(--text2); }

.note-detail { padding: 20px; }

.factor-tags-inline { display: flex; flex-wrap: wrap; gap: 4px; }
.factor-tag { font-size: 10px; padding: 2px 6px; background: var(--selected-bg); color: var(--primary); border-radius: 3px; font-family: var(--mono); }

.context-card { border-color: rgba(59,130,246,0.3); }
.context-metrics { display: flex; flex-wrap: wrap; gap: 12px; font-size: 11px; color: var(--text2); }
.context-metrics strong { color: var(--text); font-family: var(--mono); }
.detail-header h3 { margin: 0 0 8px; }
.detail-meta { display: flex; gap: 12px; font-size: 11px; color: var(--text2); }
.detail-tags { display: flex; gap: 4px; margin-bottom: 12px; }
.detail-factors { font-size: 12px; margin-bottom: 12px; }
.detail-factors strong { color: var(--text2); }
.detail-notes { margin-top: 16px; }
.detail-notes strong { color: var(--text2); font-size: 12px; }
.notes-content { white-space: pre-wrap; font-size: 13px; line-height: 1.6; margin-top: 4px; }
.detail-metrics { display: flex; gap: 16px; font-size: 12px; font-family: var(--mono); margin-top: 12px; }
.detail-actions { display: flex; gap: 8px; margin-top: 16px; padding-top: 12px; border-top: 1px solid var(--border); }

.btn { padding: 8px 16px; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 2px 7px; font-size: 10px; background: #444; color: #ccc; border: none; border-radius: 4px; cursor: pointer; }
.btn-xs.btn-danger { background: var(--red); color: white; }
.btn-xs:hover { opacity: 0.85; }
</style>
