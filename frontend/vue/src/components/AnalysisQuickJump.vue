<script setup lang="ts">
/**
 * AnalysisQuickJump — reusable cross-page navigation bar.
 * Placed at the bottom of analysis result views to let researchers
 * apply the current factor set to other analysis types without
 * going back to Screening.
 */
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { notesApi } from '@/services/factors'

const props = defineProps<{
  factors: string[]
  /** Minimum factors needed for multi-factor analysis (default 2) */
  minMulti?: number
  /** Optional analysis summary text for note creation */
  summary?: string
}>()

const router = useRouter()

const multiLinks = [
  { label: '🔬 Fama-MacBeth', path: '/fama-macbeth', min: 2, desc: 'Cross-sectional regression' },
  { label: '📊 Attribution', path: '/factor-attribution', min: 2, desc: 'Return decomposition' },
  { label: '⚖️ Weight Opt', path: '/weight-optimization', min: 2, desc: 'Portfolio weight search' },
  { label: '🔗 Correlation', path: '/factor-correlation', min: 2, desc: 'Detect redundant factors' },
  { label: '📋 Group BT', path: '/factor-group-backtest', min: 1, desc: 'Multi-factor backtest' },
  { label: '🔗 Combination', path: '/factor-combination', min: 1, desc: 'Build composite strategy' },
]

const singleLinks = [
  { label: '📉 Rolling IC', path: '/rolling-ic', desc: 'IC stability over time' },
  { label: '🌡️ Regime', path: '/factor-regime-analysis', desc: 'Bull/bear sensitivity' },
  { label: '🛡️ Risk', path: '/factor-risk', desc: 'Costs/WF/VaR/metrics' },
  { label: '🧪 Testing', path: '/factor-testing', desc: 'Batch IC evaluation' },
]

function goTo(path: string, min: number = 1) {
  if (props.factors.length < min) return
  router.push({ path, query: { factors: props.factors.join(',') } })
}

function goToSingle(path: string) {
  if (props.factors.length < 1) return
  router.push({ path, query: { factor: props.factors[0] } })
}

// ── Create Note ──
const showNoteForm = ref(false)
const noteTitle = ref('')
const noteText = ref('')
const noteSubmitting = ref(false)
const noteSaved = ref(false)

function openNoteForm() {
  noteTitle.value = `Analysis: ${props.factors.slice(0, 3).join(', ')}${props.factors.length > 3 ? ` (+${props.factors.length - 3})` : ''}`
  noteText.value = props.summary || `Factors: ${props.factors.join(', ')}\n\nAnalysis performed on ${new Date().toLocaleDateString()}.`
  showNoteForm.value = true
  noteSaved.value = false
}

async function saveNote() {
  if (!noteTitle.value.trim()) return
  noteSubmitting.value = true
  try {
    await notesApi.create({
      factors: props.factors,
      notes: noteText.value,
      title: noteTitle.value.trim(),
    })
    noteSaved.value = true
    setTimeout(() => { showNoteForm.value = false }, 1500)
  } catch (e: any) {
    alert(e?.response?.data?.detail || 'Failed to save note')
  } finally { noteSubmitting.value = false }
}
</script>

<template>
  <div class="quick-jump" v-if="factors.length > 0">
    <div class="quick-jump-header">
      <span class="header-icon">→</span>
      <span class="header-text">Apply these {{ factors.length }} factor{{ factors.length > 1 ? 's' : '' }} to:</span>
      <span class="factor-tags">
        <span v-for="f in factors.slice(0, 5)" :key="f" class="tag">{{ f }}</span>
        <span v-if="factors.length > 5" class="tag more">+{{ factors.length - 5 }}</span>
      </span>
      <button class="note-btn" @click="openNoteForm" title="Create research note">📝 Note</button>
    </div>
    <div class="quick-jump-links">
      <button v-for="link in multiLinks" :key="link.path"
              class="jump-link"
              :class="{ disabled: factors.length < link.min }"
              :disabled="factors.length < link.min"
              :title="factors.length < link.min ? `Need ${link.min}+ factors` : link.desc"
              @click="goTo(link.path, link.min)">
        {{ link.label }}
      </button>
      <span class="link-separator">│</span>
      <button v-for="link in singleLinks" :key="link.path"
              class="jump-link single"
              :title="link.desc"
              @click="goToSingle(link.path)">
        {{ link.label }}
      </button>
    </div>

    <!-- Note Form Modal -->
    <div v-if="showNoteForm" class="note-modal" @click.self="showNoteForm = false">
      <div class="note-dialog">
        <h3>📝 Create Research Note</h3>
        <div class="note-field"><label>Title</label><input v-model="noteTitle" placeholder="Note title" /></div>
        <div class="note-field"><label>Notes</label><textarea v-model="noteText" rows="4" placeholder="Analysis notes..."></textarea></div>
        <div class="note-tags-preview">Factors: {{ factors.join(', ') }}</div>
        <div v-if="noteSaved" class="note-success">✓ Note saved!</div>
        <div class="note-actions">
          <button class="btn btn-sm" @click="showNoteForm = false">Cancel</button>
          <button class="btn btn-sm btn-primary" :disabled="noteSubmitting || !noteTitle.trim()" @click="saveNote">{{ noteSubmitting ? 'Saving...' : 'Save Note' }}</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.quick-jump {
  margin-top: 16px;
  padding: 12px 16px;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
}

.quick-jump-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 12px;
}

.header-icon {
  color: var(--primary);
  font-weight: 700;
  font-size: 14px;
}

.header-text {
  color: var(--text2);
  white-space: nowrap;
}

.factor-tags {
  display: flex;
  gap: 4px;
  overflow-x: auto;
  flex: 1;
}

.tag {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 4px;
  background: rgba(64, 158, 255, 0.1);
  color: var(--primary);
  white-space: nowrap;
  font-family: var(--mono);
}

.tag.more {
  background: var(--bg);
  color: var(--text2);
}

.quick-jump-links {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}

.jump-link {
  padding: 4px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--bg);
  color: var(--text);
  font-size: 11px;
  cursor: pointer;
  transition: all 0.15s;
  white-space: nowrap;
}

.jump-link:hover:not(.disabled) {
  border-color: var(--primary);
  color: var(--primary);
  background: rgba(64, 158, 255, 0.06);
}

.jump-link.disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.jump-link.single {
  color: var(--text2);
}

.link-separator {
  color: var(--border);
  font-size: 10px;
  margin: 0 2px;
}

.note-btn {
  margin-left: auto;
  padding: 2px 8px;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: var(--bg);
  color: var(--text2);
  font-size: 10px;
  cursor: pointer;
  transition: all 0.15s;
}
.note-btn:hover { border-color: var(--primary); color: var(--primary); }

/* Note Modal */
.note-modal {
  position: fixed; inset: 0; background: rgba(0,0,0,0.6);
  display: flex; align-items: center; justify-content: center; z-index: 300;
}
.note-dialog {
  background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 20px; width: 420px; max-width: 90vw; box-shadow: 0 8px 32px rgba(0,0,0,0.5);
}
.note-dialog h3 { margin: 0 0 12px; font-size: 14px; }
.note-field { margin-bottom: 10px; }
.note-field label { display: block; font-size: 11px; color: var(--text2); margin-bottom: 4px; }
.note-field input, .note-field textarea {
  width: 100%; padding: 6px 8px; border: 1px solid var(--border); border-radius: 4px;
  background: var(--bg); color: var(--text); font-size: 12px; box-sizing: border-box;
  font-family: inherit;
}
.note-field input:focus, .note-field textarea:focus { outline: none; border-color: var(--primary); }
.note-tags-preview { font-size: 10px; color: var(--text2); margin: 6px 0; font-family: var(--mono); }
.note-success { font-size: 11px; color: #059669; font-weight: 600; margin: 4px 0; }
.note-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 10px; }
.btn { padding: 6px 14px; border: none; border-radius: 6px; cursor: pointer; font-size: 12px; color: white; }
.btn:hover { opacity: 0.85; }
.btn-primary { background: var(--primary); }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-sm { padding: 4px 10px; font-size: 11px; }
</style>
