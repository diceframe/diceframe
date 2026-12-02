<script setup lang="ts">
import { computed, ref } from 'vue'
import { creatorEditorCopyByZh } from '../editorCopy'

const props = defineProps<{
  modelValue: string
  path?: string
  zh: boolean
  label: string
  busy?: boolean
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string]
  save: []
}>()

const editorCopy = computed(() => creatorEditorCopyByZh(props.zh))

const textareaEl = ref<HTMLTextAreaElement | null>(null)
const gutterEl = ref<HTMLElement | null>(null)

const isJson = computed(() => Boolean(props.path && props.path.toLowerCase().endsWith('.json')))

const lineNumbers = computed(() => {
  const count = Math.max(1, props.modelValue.split('\n').length)
  return Array.from({ length: count }, (_, i) => i + 1)
})

const jsonDiagnostic = computed<{ valid: boolean; message: string; line?: number; column?: number } | null>(() => {
  if (!isJson.value) return null
  const text = props.modelValue
  if (!text.trim()) {
    return {
      valid: false,
      message: editorCopy.value.jsonEmpty,
      line: 1,
      column: 1,
    }
  }
  try {
    JSON.parse(text)
    return { valid: true, message: editorCopy.value.jsonValid }
  } catch (err) {
    const raw = err instanceof Error ? err.message : String(err)
    let line: number | undefined
    let column: number | undefined
    const posMatch = raw.match(/position\s+(\d+)/i)
    if (posMatch) {
      const offset = Math.min(text.length, Math.max(0, Number(posMatch[1])))
      const prefix = text.slice(0, offset)
      const lines = prefix.split('\n')
      line = lines.length
      column = (lines[lines.length - 1]?.length ?? 0) + 1
    } else {
      const lcMatch = raw.match(/line\s+(\d+)\s+column\s+(\d+)/i)
      if (lcMatch) {
        line = Number(lcMatch[1])
        column = Number(lcMatch[2])
      }
    }
    const loc = line && column
      ? editorCopy.value.jsonLocationPrefix(line, column)
      : ''
    return { valid: false, message: `${loc}${raw}`, line, column }
  }
})

function onScroll() {
  if (gutterEl.value && textareaEl.value) {
    gutterEl.value.scrollTop = textareaEl.value.scrollTop
  }
}

function onInput(event: Event) {
  emit('update:modelValue', (event.target as HTMLTextAreaElement).value)
}

function onKeydown(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault()
    if (!props.busy) emit('save')
    return
  }
  if (event.key === 'Tab' && textareaEl.value) {
    event.preventDefault()
    const el = textareaEl.value
    const start = el.selectionStart
    const end = el.selectionEnd
    const value = props.modelValue
    if (event.shiftKey) {
      const lineStart = value.lastIndexOf('\n', Math.max(0, start - 1)) + 1
      const segment = value.slice(lineStart, end)
      let removedBeforeStart = 0
      const lines = segment.split('\n').map((line, idx) => {
        if (line.startsWith('  ')) {
          if (idx === 0) removedBeforeStart = Math.min(2, start - lineStart)
          return line.slice(2)
        }
        if (line.startsWith('\t') || line.startsWith(' ')) {
          if (idx === 0) removedBeforeStart = Math.min(1, start - lineStart)
          return line.slice(1)
        }
        return line
      })
      const replaced = lines.join('\n')
      const totalRemoved = segment.length - replaced.length
      if (totalRemoved > 0) {
        emit('update:modelValue', value.slice(0, lineStart) + replaced + value.slice(end))
        requestAnimationFrame(() => {
          el.selectionStart = Math.max(lineStart, start - removedBeforeStart)
          el.selectionEnd = Math.max(el.selectionStart, end - totalRemoved)
        })
      }
      return
    }
    const next = value.slice(0, start) + '  ' + value.slice(end)
    emit('update:modelValue', next)
    requestAnimationFrame(() => {
      el.selectionStart = el.selectionEnd = start + 2
    })
  }
}

function formatJson() {
  if (!isJson.value) return
  try {
    const parsed = JSON.parse(props.modelValue)
    emit('update:modelValue', JSON.stringify(parsed, null, 2) + '\n')
  } catch { /* diagnostic already displayed */ }
}
</script>

<template>
  <div class="code-editor-shell">
    <div v-if="isJson" class="code-editor-bar">
      <span
        v-if="jsonDiagnostic"
        class="code-json-status"
        :class="jsonDiagnostic.valid ? 'is-ok' : 'is-error'"
        data-testid="code-json-status"
        role="status"
      >
        {{ jsonDiagnostic.valid ? '✓ ' : '✗ ' }}{{ jsonDiagnostic.message }}
      </span>
      <button
        type="button"
        class="code-format-btn"
        data-testid="code-format-json"
        :disabled="!jsonDiagnostic?.valid"
        @click="formatJson"
      >{{ editorCopy.formatJson }}</button>
    </div>
    <div class="code-editor-frame">
      <div ref="gutterEl" class="code-gutter" aria-hidden="true">
        <div
          v-for="num in lineNumbers"
          :key="num"
          class="code-line-no"
          :class="{ 'is-error-line': jsonDiagnostic && !jsonDiagnostic.valid && jsonDiagnostic.line === num }"
        >{{ num }}</div>
      </div>
      <textarea
        ref="textareaEl"
        :value="modelValue"
        class="cw-codeedit code-textarea"
        spellcheck="false"
        :aria-label="label"
        @input="onInput"
        @scroll="onScroll"
        @keydown="onKeydown"
      />
    </div>
  </div>
</template>

<style scoped>
.code-editor-shell {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.code-editor-bar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 5px 12px;
  border-bottom: 1px solid var(--df-border-soft);
  background: var(--df-surface-2);
  font-size: 11px;
}

.code-json-status {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.code-json-status.is-ok {
  color: var(--df-success-strong, #2e7d32);
}

.code-json-status.is-error {
  color: var(--df-danger-strong);
  font-weight: 600;
}

.code-format-btn {
  flex: none;
  padding: 3px 9px;
  border: 1px solid var(--df-border-soft);
  border-radius: 6px;
  background: var(--df-surface-1);
  color: var(--df-text-secondary);
  font: inherit;
  font-size: 11px;
  cursor: pointer;
}

.code-format-btn:hover:not(:disabled) {
  border-color: var(--df-interactive);
  color: var(--df-text);
}

.code-format-btn:disabled {
  opacity: .45;
  cursor: not-allowed;
}

.code-editor-frame {
  flex: 1;
  min-height: 0;
  display: flex;
  background: var(--df-surface-1);
}

.code-gutter {
  flex: none;
  width: 44px;
  box-sizing: border-box;
  overflow: hidden;
  padding: 14px 6px 32px 0;
  border-right: 1px solid var(--df-border-soft);
  background: var(--df-surface-2);
  color: var(--df-text-muted);
  font-family: ui-monospace, Consolas, monospace;
  font-size: 12px;
  line-height: 20px;
  text-align: right;
  user-select: none;
  font-variant-numeric: tabular-nums;
}

.code-line-no {
  height: 20px;
  line-height: 20px;
}

.code-line-no.is-error-line {
  color: var(--df-danger-strong);
  font-weight: 700;
}

.code-textarea {
  flex: 1;
  min-width: 0;
  min-height: 0;
  width: 100%;
  box-sizing: border-box;
  border: 0;
  background: var(--df-surface-1);
  color: var(--df-text);
  font-family: ui-monospace, Consolas, monospace;
  font-size: 12px;
  line-height: 20px;
  padding: 14px;
  resize: none;
  white-space: pre;
  overflow: auto;
  tab-size: 2;
}
</style>
