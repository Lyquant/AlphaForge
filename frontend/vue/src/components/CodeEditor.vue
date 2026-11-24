<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{
  modelValue: string
  readonly?: boolean
  minHeight?: string
}>()

const emit = defineEmits<{ (e: 'update:modelValue', value: string): void }>()

const host = ref<HTMLDivElement | null>(null)
let view: any = null
let applying = false

const lightTheme = {
  '&': {
    backgroundColor: '#ffffff',
    color: '#1a1a2e',
    fontSize: '12px',
    border: '1px solid var(--border)',
    borderRadius: '6px',
  },
  '.cm-scroller': { fontFamily: 'var(--mono)', overflow: 'auto' },
  '.cm-content': { minHeight: props.minHeight || '320px', padding: '6px 0' },
  '.cm-gutters': {
    backgroundColor: '#f9fafb',
    color: '#9ca3af',
    borderRight: '1px solid var(--border)',
  },
  '.cm-activeLine': { backgroundColor: '#f3f4f6' },
  '.cm-activeLineGutter': { backgroundColor: '#eef2ff' },
  '&.cm-focused': { outline: 'none' },
  '&.cm-focused .cm-selectionBackground, .cm-selectionBackground': {
    backgroundColor: '#dbeafe',
  },
}

onMounted(async () => {
  const [{ EditorView, basicSetup }, { python }] = await Promise.all([
    import('codemirror'),
    import('@codemirror/lang-python'),
  ])
  if (!host.value) return
  view = new EditorView({
    doc: props.modelValue || '',
    parent: host.value,
    extensions: [
      basicSetup,
      python(),
      EditorView.theme(lightTheme),
      EditorView.editable.of(!props.readonly),
      EditorView.updateListener.of((update: any) => {
        if (update.docChanged && !applying) {
          emit('update:modelValue', update.state.doc.toString())
        }
      }),
    ],
  })
})

watch(
  () => props.modelValue,
  (value) => {
    if (!view) return
    const current = view.state.doc.toString()
    if (value !== current) {
      applying = true
      view.dispatch({ changes: { from: 0, to: current.length, insert: value || '' } })
      applying = false
    }
  }
)

onBeforeUnmount(() => {
  view?.destroy()
  view = null
})
</script>

<template>
  <div ref="host" class="code-editor"></div>
</template>

<style scoped>
.code-editor {
  width: 100%;
}
</style>
