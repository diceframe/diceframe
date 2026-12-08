<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useLocale } from '@/composables/useLocale'
import { useConfirm } from '@/composables/useConfirm'
import { creatorSyncCopy } from '../copy'
import { creatorEditorCopy } from '../editorCopy'
import { renderSafeMarkdown } from '@/utils/markdown'
import type { ManuscriptDiff } from './diff'
import { changedHunks } from './diff'
import {
  manuscriptDirectory, manuscriptPaths, manuscriptTitle, parseSections,
} from './structure'

const props = defineProps<{
  files: Record<string, string>
  revision: number
  busy?: boolean
  diffs?: Record<string, ManuscriptDiff>
  references?: { path: string; kind: string; id: string }[]
  undoTo?: number | null
  hideTree?: boolean
  activePath?: string
  refreshToken?: number
}>()
const emit = defineEmits<{
  save: [path: string, content: string]
  delete: [path: string]
  dismissDiff: []
  undo: []
  'update:activePath': [path: string]
}>()

const { locale } = useLocale()
const zh = computed(() => locale.value === 'zh-CN')
const syncCopy = computed(() => creatorSyncCopy(locale.value))
const editorCopy = computed(() => creatorEditorCopy(locale.value))
const { confirm } = useConfirm()

const paths = computed(() => manuscriptPaths(props.files))
const selectedPath = ref(paths.value[0] || '')
type ViewMode = 'read' | 'write' | 'split'
const viewMode = ref<ViewMode>('read')
const editing = computed({
  get: () => viewMode.value !== 'read',
  set: (val: boolean) => { viewMode.value = val ? 'split' : 'read' },
})
const draft = ref('')
const pendingExitRead = ref(false)
const pendingSavedContent = ref<string | null>(null)
const editorEl = ref<HTMLTextAreaElement | null>(null)
const documentEl = ref<HTMLElement | null>(null)
const editBaseText = ref('')
const externalUpdatePending = ref(false)

const selectedText = computed(() => props.files[selectedPath.value] || '')
const isDirty = computed(() => viewMode.value !== 'read' && Boolean(selectedPath.value) && draft.value !== selectedText.value)

async function confirmDiscard(): Promise<boolean> {
  if (!isDirty.value) return true
  return await confirm({ content: editorCopy.value.discardManuscriptLeave })
}

watch(paths, next => {
  if (!next.includes(selectedPath.value)) selectedPath.value = next[0] || ''
}, { immediate: true })

watch(selectedPath, () => {
  pendingExitRead.value = false
  pendingSavedContent.value = null
  viewMode.value = 'read'
  draft.value = selectedText.value
  editBaseText.value = selectedText.value
  externalUpdatePending.value = false
})
watch(() => props.activePath, async path => {
  if (!path || !paths.value.includes(path) || path === selectedPath.value) return
  if (!(await confirmDiscard())) {
    emit('update:activePath', selectedPath.value)
    return
  }
  selectedPath.value = path
})
watch(selectedText, next => {
  if (pendingExitRead.value && pendingSavedContent.value !== null && next === pendingSavedContent.value) {
    pendingExitRead.value = false
    pendingSavedContent.value = null
    draft.value = next
    viewMode.value = 'read'
    return
  }
  if (viewMode.value === 'read') draft.value = next
})
watch(() => props.busy, (busy, prevBusy) => {
  if (prevBusy && !busy && pendingExitRead.value) {
    if (pendingSavedContent.value !== null && selectedText.value === pendingSavedContent.value) {
      viewMode.value = 'read'
      draft.value = selectedText.value
    }
    pendingExitRead.value = false
    pendingSavedContent.value = null
  }
})

const diffEntries = computed(() => Object.values(props.diffs || {})
  .sort((a, b) => a.path.localeCompare(b.path)))
const activeDiff = computed(() => (props.diffs || {})[selectedPath.value] || null)

const bible = computed(() => {
  const groups = new Map<string, Set<string>>()
  for (const reference of props.references || []) {
    if (!reference || !reference.kind || !reference.id) continue
    const ids = groups.get(reference.kind) || new Set<string>()
    ids.add(reference.id)
    groups.set(reference.kind, ids)
  }
  return [...groups.entries()].map(([kind, ids]) => ({ kind, ids: [...ids].sort() }))
})
function bibleKindLabel(kind: string): string {
  if (kind === 'npc') return zh.value ? '角色' : 'Characters'
  if (kind === 'map_location') return zh.value ? '地点' : 'Locations'
  if (kind === 'encounter_catalog') return zh.value ? '遭遇' : 'Encounters'
  return kind
}

watch(diffEntries, entries => {
  if (entries.length && !entries.some(entry => entry.path === selectedPath.value)) {
    selectedPath.value = entries[0].path
  }
})

const groups = computed(() => {
  const map = new Map<string, { path: string; name: string; sections: string[] }[]>()
  for (const path of paths.value) {
    const directory = manuscriptDirectory(path)
    const sections = parseSections(props.files[path] || '')
      .filter(section => section.level >= 2)
      .map(section => section.title)
    const list = map.get(directory) || []
    list.push({ path, name: manuscriptTitle(path), sections })
    map.set(directory, list)
  }
  return [...map.entries()]
})

const activeText = computed(() => (viewMode.value === 'read' ? selectedText.value : draft.value))
const sections = computed(() => parseSections(activeText.value).map(section => ({
  ...section,
  body: activeText.value.split('\n').slice(section.start + (section.level ? 1 : 0), section.end + 1).join('\n').trim(),
})))
const outlineItems = computed(() => sections.value.filter(section => section.level >= 2))
const changedLines = computed(() => (activeDiff.value ? changedHunks(activeDiff.value.lines) : []))

async function select(path: string) {
  if (path === selectedPath.value) return
  if (isDirty.value && !(await confirm({ content: editorCopy.value.discardManuscriptSwitch }))) return
  selectedPath.value = path
  emit('update:activePath', path)
}

async function setMode(mode: ViewMode) {
  if (mode === 'read' && isDirty.value) {
    if (!(await confirm({ content: editorCopy.value.discardManuscriptReturnRead }))) return
  }
  if (viewMode.value === 'read' && mode !== 'read') {
    draft.value = selectedText.value
    editBaseText.value = selectedText.value
    externalUpdatePending.value = false
  } else if (mode === 'read') {
    externalUpdatePending.value = false
  }
  viewMode.value = mode
}

function startEditing() {
  setMode('split')
}

function reloadLatestIntoEditor() {
  draft.value = selectedText.value
  editBaseText.value = selectedText.value
  externalUpdatePending.value = false
}

watch([selectedText, () => props.revision], ([nextText]) => {
  if (!editing.value) return
  if (nextText === editBaseText.value) return
  if (draft.value === editBaseText.value || draft.value === nextText) {
    draft.value = nextText
    editBaseText.value = nextText
    externalUpdatePending.value = false
  } else {
    externalUpdatePending.value = true
  }
})

watch(() => props.refreshToken, () => {
  if (editing.value) reloadLatestIntoEditor()
})

function save(keepEditing = false) {
  if (!selectedPath.value || props.busy) return
  if (!keepEditing && draft.value === selectedText.value) {
    pendingExitRead.value = false
    pendingSavedContent.value = null
    editBaseText.value = draft.value
    externalUpdatePending.value = false
    viewMode.value = 'read'
    return
  }
  pendingExitRead.value = !keepEditing
  pendingSavedContent.value = !keepEditing ? draft.value : null
  editBaseText.value = draft.value
  externalUpdatePending.value = false
  emit('save', selectedPath.value, draft.value)
}

function onEditorKeydown(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault()
    save(true)
  }
}

const dslSnippets = computed(() => [
  { id: 'chapter', label: editorCopy.value.snippetChapterLabel, snippet: editorCopy.value.snippetChapterBody },
  { id: 'scene', label: editorCopy.value.snippetSceneLabel, snippet: editorCopy.value.snippetSceneBody },
  { id: 'npc', label: '@npc', snippet: editorCopy.value.snippetNpcBody },
  { id: 'location', label: '@location', snippet: editorCopy.value.snippetLocationBody },
  { id: 'choice', label: editorCopy.value.snippetChoiceLabel, snippet: editorCopy.value.snippetChoiceBody },
  {
    id: 'check',
    label: editorCopy.value.snippetCheckLabel,
    snippet: editorCopy.value.snippetCheckBody,
  },
])

function insertSnippet(snippet: string) {
  const el = editorEl.value
  if (!el) {
    draft.value += snippet
    return
  }
  const start = el.selectionStart ?? draft.value.length
  const end = el.selectionEnd ?? start
  draft.value = draft.value.slice(0, start) + snippet + draft.value.slice(end)
  requestAnimationFrame(() => {
    el.focus()
    const pos = start + snippet.length
    el.selectionStart = el.selectionEnd = pos
  })
}

function jumpToSection(startLine: number, index: number) {
  if (viewMode.value === 'read') {
    const target = documentEl.value?.querySelector(`[data-section-index="${index}"]`)
    if (target && typeof target.scrollIntoView === 'function') target.scrollIntoView({ behavior: 'smooth', block: 'start' })
    return
  }
  const el = editorEl.value
  if (!el) return
  const lines = draft.value.split('\n')
  const offset = lines.slice(0, startLine).reduce((sum, line) => sum + line.length + 1, 0)
  el.focus()
  el.selectionStart = el.selectionEnd = offset
  el.scrollTop = Math.max(0, startLine * 22 - 40)
}

async function remove(path: string) {
  if (!(await confirm({ content: zh.value ? `确定删除稿件 ${path}？` : `Delete ${path}?` }))) return
  emit('delete', path)
}

defineExpose({ isDirty, confirmDiscard })
</script>

<template>
  <section class="ms-workspace" :class="{ 'ms-tree-hidden': hideTree }">
    <aside v-if="!hideTree" class="ms-tree">
      <div class="ms-tree-header">
        <strong>{{ zh ? '稿件' : 'Manuscript' }}</strong>
        <span class="muted">r{{ revision }}</span>
      </div>
      <div v-for="[directory, entries] in groups" :key="directory" class="ms-group">
        <div class="ms-group-name">{{ directory }}</div>
        <div v-for="entry in entries" :key="entry.path" class="ms-file" :class="{ active: entry.path === selectedPath }">
          <button type="button" class="ms-file-name" @click="select(entry.path)">{{ entry.name }}</button>
          <button type="button" class="ms-file-delete" :title="zh ? '删除' : 'Delete'" @click="remove(entry.path)">×</button>
          <ul v-if="entry.sections.length" class="ms-sections">
            <li v-for="(title, index) in entry.sections.slice(0, 12)" :key="index" @click="select(entry.path)">{{ title }}</li>
          </ul>
        </div>
      </div>
      <p v-if="!groups.length" class="ms-empty">{{ zh ? '工程里还没有 manuscript/ 稿件' : 'No manuscript/ sources yet' }}</p>
      <div v-if="bible.length" class="ms-bible">
        <div class="ms-group-name">{{ zh ? '设定' : 'Story bible' }}</div>
        <div v-for="group in bible" :key="group.kind" class="ms-bible-row">
          <span class="ms-bible-kind">{{ bibleKindLabel(group.kind) }}</span>
          <span class="ms-bible-ids">{{ group.ids.join('、') }}</span>
        </div>
      </div>
    </aside>

    <div class="ms-reader">
      <header class="ms-reader-header">
        <code>{{ selectedPath || '—' }}</code>
        <span v-if="isDirty" class="ms-dirty" data-testid="ms-dirty-dot">● {{ editorCopy.unsavedBadge }}</span>
        <span class="muted">{{ activeText.length }} {{ editorCopy.charsUnit }}</span>
        <span v-if="activeDiff" class="ms-diff-badge">
          +{{ activeDiff.added }} −{{ activeDiff.removed }}
        </span>
        <div v-if="selectedPath" class="ms-mode-group" role="tablist" data-testid="ms-mode-toggle">
          <button type="button" role="tab" :aria-selected="viewMode === 'write'" :class="['ms-mode-btn', { active: viewMode === 'write' }]" @click="setMode('write')">{{ editorCopy.modeWrite }}</button>
          <button type="button" role="tab" :aria-selected="viewMode === 'split'" :class="['ms-mode-btn', { active: viewMode === 'split' }]" @click="setMode('split')">{{ editorCopy.modeSplit }}</button>
          <button type="button" role="tab" :aria-selected="viewMode === 'read'" :class="['ms-mode-btn', { active: viewMode === 'read' }]" @click="setMode('read')">{{ editorCopy.modeRead }}</button>
        </div>
        <button v-if="typeof undoTo === 'number' && !editing" type="button" class="ms-action undo"
          :title="zh ? `回到 r${undoTo}` : `Back to r${undoTo}`" :disabled="busy" @click="emit('undo')">
          {{ zh ? '撤销本轮' : 'Undo run' }}
        </button>
        <button v-if="selectedPath && !editing" type="button" class="ms-action" @click="startEditing">
          {{ zh ? '编辑' : 'Edit' }}
        </button>
        <template v-else-if="editing">
          <button type="button" class="ms-action" @click="setMode('read')">{{ editorCopy.cancelLabel }}</button>
          <button type="button" class="ms-action primary" :disabled="busy" :title="editorCopy.saveShortcutTitle" @click="save(false)">{{ editorCopy.saveLabel }}</button>
        </template>
      </header>

      <div v-if="editing && selectedPath" class="ms-dsl-toolbar" data-testid="ms-dsl-toolbar">
        <button
          v-for="item in dslSnippets"
          :key="item.id"
          type="button"
          class="ms-dsl-btn"
          :data-dsl="item.id"
          @click="insertSnippet(item.snippet)"
        >{{ item.label }}</button>
        <span class="ms-shortcut-hint">Ctrl+S {{ editorCopy.saveLabel }}</span>
      </div>

      <div v-if="outlineItems.length && selectedPath" class="ms-outline-bar" data-testid="ms-outline">
        <span class="ms-outline-label">{{ editorCopy.outlineLabel }}</span>
        <button
          v-for="(item, idx) in outlineItems"
          :key="`${item.start}-${idx}`"
          type="button"
          class="ms-outline-chip"
          :class="{ 'is-scene': item.level >= 3 }"
          @click="jumpToSection(item.start, sections.indexOf(item))"
        >{{ item.title }}</button>
      </div>

      <div v-if="diffEntries.length" class="ms-changes">
        <span class="ms-changes-title">{{ zh ? '本轮改动' : 'This run' }}</span>
        <button v-for="entry in diffEntries" :key="entry.path" type="button"
          :class="['ms-change', { active: entry.path === selectedPath }]" :title="entry.path"
          @click="select(entry.path)">
          {{ manuscriptTitle(entry.path) }}
          <em>+{{ entry.added }} −{{ entry.removed }}</em>
        </button>
        <button type="button" class="ms-change-dismiss" @click="emit('dismissDiff')">
          {{ zh ? '知道了' : 'Dismiss' }}
        </button>
      </div>

      <div v-if="activeDiff" class="ms-diff">
        <div class="ms-diff-title">
          <span>{{ zh ? '本轮改动' : 'Changes this run' }}</span>
        </div>
        <div class="ms-diff-lines">
          <div v-for="(line, index) in changedLines" :key="index" class="ms-diff-line" :class="`kind-${line.kind}`">
            <span class="ms-diff-no">{{ line.kind === 'add' ? line.newLine : line.oldLine }}</span>
            <span class="ms-diff-sign">{{ line.kind === 'add' ? '+' : line.kind === 'del' ? '−' : ' ' }}</span>
            <span class="ms-diff-text">{{ line.text }}</span>
          </div>
        </div>
      </div>

      <div v-if="editing && externalUpdatePending" class="ms-external-update" role="status" data-testid="manuscript-external-update">
        <span>{{ syncCopy.manuscriptExternalUpdated(revision) }}</span>
        <button type="button" class="ms-action primary" data-testid="manuscript-reload-latest" @click="reloadLatestIntoEditor">{{ syncCopy.loadLatest }}</button>
        <button type="button" class="ms-action" @click="externalUpdatePending = false">{{ syncCopy.keepDraft }}</button>
      </div>

      <div v-if="editing" class="ms-editor-split" :class="{ 'is-write-only': viewMode === 'write' }">
        <textarea
          ref="editorEl"
          v-model="draft"
          class="ms-editor"
          spellcheck="false"
          :aria-label="zh ? '稿件编辑器' : 'Manuscript editor'"
          @keydown="onEditorKeydown"
        />
        <div v-if="viewMode === 'split'" class="ms-preview" data-testid="manuscript-preview" v-html="renderSafeMarkdown(draft)" />
      </div>

      <div v-else-if="selectedPath" ref="documentEl" class="ms-document">
        <section v-for="(section, index) in sections" :key="index" :data-section-index="index" class="ms-section">
          <h2 v-if="section.level === 1" class="ms-heading is-title">{{ section.title }}</h2>
          <h3 v-else-if="section.level === 2" class="ms-heading is-chapter">{{ section.title }}</h3>
          <h4 v-else-if="section.level >= 3" class="ms-heading is-scene">{{ section.title }}</h4>
          <p v-if="section.body" class="ms-prose">{{ section.body }}</p>
        </section>
      </div>

      <div v-else class="ms-reader-empty">
        <p>{{ zh ? '选中左侧稿件开始阅读。' : 'Select a manuscript file to read it.' }}</p>
        <p class="muted">
          {{ zh
            ? '写作者可以直接编辑；AI 的改动会以行级 diff 出现在这里，逐条看过再保存。'
            : 'Write directly here; agent edits arrive as a line diff you can review before saving.' }}
        </p>
      </div>
    </div>
  </section>
</template>

<style scoped>
.ms-workspace { display: grid; grid-template-columns: 232px minmax(0, 1fr); min-height: 0; height: 100%; }
.ms-workspace.ms-tree-hidden { grid-template-columns: minmax(0, 1fr); }
.ms-tree { display: flex; flex-direction: column; gap: .35rem; padding: .7rem; border-right: 1px solid var(--df-border-soft); background: var(--df-surface-1); overflow-y: auto; }
.ms-tree-header { display: flex; align-items: baseline; gap: .4rem; padding-bottom: .4rem; border-bottom: 1px solid var(--df-border-soft); }
.ms-tree-header strong { font-size: .85rem; }
.ms-tree-header .muted { font-size: .72rem; }
.ms-group-name { padding: .3rem .2rem 0; font-size: .7rem; color: var(--df-text-muted); letter-spacing: .04em; text-transform: uppercase; }
.ms-file { border-radius: var(--df-radius-sm); }
.ms-file:hover, .ms-file.active { background: var(--df-surface-2); }
.ms-file-name { width: 100%; padding: .28rem .4rem; border: 0; background: transparent; color: var(--df-text-muted); font: .8rem/1.4 inherit; text-align: left; cursor: pointer; }
.ms-file.active .ms-file-name, .ms-file:hover .ms-file-name { color: var(--df-text); font-weight: 600; }
.ms-file { position: relative; }
.ms-file-delete { position: absolute; top: .2rem; right: .2rem; display: none; width: 20px; height: 20px; border: 0; border-radius: var(--df-radius-sm); background: transparent; color: var(--df-text-muted); cursor: pointer; }
.ms-file:hover .ms-file-delete { display: block; }
.ms-file-delete:hover { color: var(--df-danger-strong); background: color-mix(in srgb, var(--df-danger) 12%, transparent); }
.ms-sections { margin: 0 0 .25rem; padding: 0 0 0 .9rem; list-style: none; }
.ms-sections li { padding: .12rem .3rem; color: var(--df-text-muted); font-size: .72rem; line-height: 1.4; cursor: pointer; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ms-sections li:hover { color: var(--df-text); }
.ms-empty { padding: .5rem .3rem; font-size: .76rem; color: var(--df-text-muted); line-height: 1.5; }
.ms-bible { display: grid; gap: .25rem; margin-top: .6rem; padding-top: .5rem; border-top: 1px dashed var(--df-border-soft); }
.ms-bible-row { display: flex; gap: .4rem; align-items: baseline; font-size: .74rem; color: var(--df-text-muted); }
.ms-bible-kind { flex: 0 0 auto; padding: 0 .35rem; border-radius: 4px; background: var(--df-surface-2); color: var(--df-interactive-strong); font-size: .7rem; font-weight: 600; }
.ms-bible-ids { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.ms-reader { display: flex; flex-direction: column; min-width: 0; min-height: 0; background: var(--df-canvas); }
.ms-reader-header { display: flex; align-items: center; gap: .6rem; padding: .5rem .9rem; border-bottom: 1px solid var(--df-border-soft); background: var(--df-surface-1); }
.ms-reader-header code { font-size: .74rem; color: var(--df-text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ms-reader-header .muted { font-size: .72rem; margin-left: auto; }
.ms-action { padding: .22rem .6rem; border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-md); background: transparent; color: var(--df-text-muted); font: .78rem/1 inherit; cursor: pointer; }
.ms-external-update { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; padding: .45rem .9rem; border-bottom: 1px solid color-mix(in srgb, var(--df-interactive) 35%, var(--df-border-soft)); background: color-mix(in srgb, var(--df-interactive) 10%, var(--df-surface-1)); font-size: .78rem; }
.ms-external-update span { flex: 1; min-width: 180px; }
.ms-action:hover { color: var(--df-text); border-color: var(--df-interactive); }
.ms-action.primary { border-color: var(--df-interactive); color: var(--df-text); background: color-mix(in srgb, var(--df-interactive) 16%, var(--df-surface-2)); }
.ms-action:disabled { opacity: .5; cursor: not-allowed; }
.ms-action.undo { border-color: color-mix(in srgb, var(--df-danger, #e57373) 40%, var(--df-border-soft)); color: var(--df-danger-strong, #c94b55); }
.ms-action.undo:hover { background: color-mix(in srgb, var(--df-danger, #e57373) 10%, transparent); }
.ms-diff-badge { padding: .1rem .4rem; border-radius: 999px; background: color-mix(in srgb, var(--df-interactive) 14%, var(--df-surface-2)); color: var(--df-text); font-size: .72rem; font-variant-numeric: tabular-nums; }

.ms-changes { display: flex; flex-wrap: wrap; align-items: center; gap: .35rem; padding: .4rem .9rem; border-bottom: 1px solid var(--df-border-soft); background: var(--df-surface-1); }
.ms-changes-title { font-size: .72rem; color: var(--df-text-muted); letter-spacing: .04em; text-transform: uppercase; }
.ms-change { display: inline-flex; align-items: baseline; gap: .35rem; padding: .15rem .5rem; border: 1px solid var(--df-border-soft); border-radius: 999px; background: transparent; color: var(--df-text-muted); font: .74rem/1.4 inherit; cursor: pointer; }
.ms-change:hover, .ms-change.active { border-color: var(--df-interactive); color: var(--df-text); background: color-mix(in srgb, var(--df-interactive) 10%, var(--df-surface-2)); }
.ms-change em { font-style: normal; font-variant-numeric: tabular-nums; color: var(--df-interactive-strong); }
.ms-change-dismiss { margin-left: auto; border: 0; background: transparent; color: var(--df-interactive-strong); font: .74rem/1 inherit; cursor: pointer; }

.ms-diff { flex: 0 0 auto; max-height: 45%; overflow-y: auto; border-bottom: 1px solid var(--df-border-soft); background: var(--df-surface-1); }
.ms-diff-title { position: sticky; top: 0; display: flex; align-items: center; justify-content: space-between; padding: .35rem .9rem; background: var(--df-surface-1); border-bottom: 1px solid var(--df-border-soft); font-size: .76rem; color: var(--df-text-muted); }
.ms-diff-title button { border: 0; background: transparent; color: var(--df-interactive-strong); font: .74rem/1 inherit; cursor: pointer; }
.ms-diff-lines { font: .76rem/1.5 ui-monospace, Consolas, monospace; }
.ms-diff-line { display: grid; grid-template-columns: 3rem 1.1rem minmax(0, 1fr); gap: .3rem; padding: 0 .6rem; white-space: pre-wrap; word-break: break-word; }
.ms-diff-line.kind-add { background: color-mix(in srgb, var(--df-success, #4caf50) 14%, transparent); }
.ms-diff-line.kind-del { background: color-mix(in srgb, var(--df-danger, #e57373) 12%, transparent); }
.ms-diff-no { color: var(--df-text-muted); text-align: right; font-variant-numeric: tabular-nums; }
.ms-diff-sign { color: var(--df-text-muted); }
.ms-diff-line.kind-add .ms-diff-sign { color: var(--df-success-strong, #2e7d32); }
.ms-diff-line.kind-del .ms-diff-sign { color: var(--df-danger-strong); }
.ms-diff-text { color: var(--df-text); }

.ms-document { flex: 1; min-height: 0; overflow-y: auto; padding: 1.4rem clamp(1rem, 6%, 4rem); }
.ms-section + .ms-section { margin-top: 1.1rem; }
.ms-heading { margin: 0 0 .5rem; line-height: 1.35; }
.ms-heading.is-title { font-size: 1.35rem; }
.ms-heading.is-chapter { font-size: 1.08rem; color: var(--df-text); padding-bottom: .3rem; border-bottom: 1px solid var(--df-border-soft); }
.ms-heading.is-scene { font-size: .92rem; color: var(--df-text-muted); }
.ms-prose { margin: 0; max-width: 46rem; color: var(--df-text); font-size: .92rem; line-height: 1.85; white-space: pre-wrap; }
.ms-reader-empty { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: .3rem; padding: 2rem; text-align: center; color: var(--df-text-muted); font-size: .84rem; }

.ms-editor-split { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: .6rem; margin: .9rem; }
.ms-editor-split.is-write-only { grid-template-columns: minmax(0, 1fr); }
.ms-dirty { font-size: .72rem; font-weight: 600; color: var(--df-warning, #e0a34a); white-space: nowrap; }
.ms-mode-group { display: inline-flex; border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-md); overflow: hidden; background: var(--df-surface-2); }
.ms-mode-btn { padding: .2rem .55rem; border: 0; background: transparent; color: var(--df-text-muted); font: .74rem/1.2 inherit; cursor: pointer; }
.ms-mode-btn:hover { color: var(--df-text); }
.ms-mode-btn.active { background: color-mix(in srgb, var(--df-interactive) 18%, var(--df-surface-1)); color: var(--df-interactive-strong); font-weight: 700; }
.ms-dsl-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: .35rem; padding: .35rem .9rem; border-bottom: 1px solid var(--df-border-soft); background: var(--df-surface-1); }
.ms-dsl-btn { padding: .18rem .5rem; border: 1px solid var(--df-border-soft); border-radius: 6px; background: var(--df-surface-2); color: var(--df-text-secondary); font: .73rem/1.3 inherit; cursor: pointer; }
.ms-dsl-btn:hover { border-color: var(--df-interactive); color: var(--df-text); }
.ms-shortcut-hint { margin-left: auto; font-size: .7rem; color: var(--df-text-muted); }
.ms-outline-bar { display: flex; align-items: center; gap: .35rem; overflow-x: auto; padding: .3rem .9rem; border-bottom: 1px solid var(--df-border-soft); background: var(--df-surface-1); scrollbar-width: thin; }
.ms-outline-label { flex: none; font-size: .7rem; color: var(--df-text-muted); }
.ms-outline-chip { flex: none; padding: .12rem .5rem; border: 1px solid var(--df-border-soft); border-radius: 999px; background: transparent; color: var(--df-text-secondary); font: .72rem/1.3 inherit; cursor: pointer; white-space: nowrap; }
.ms-outline-chip.is-scene { opacity: .82; }
.ms-outline-chip:hover { border-color: var(--df-interactive); color: var(--df-text); }
.ms-editor { min-height: 0; width: 100%; padding: .8rem; border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-md); background: var(--df-surface-2); color: var(--df-text); font: .84rem/1.7 ui-monospace, Consolas, monospace; resize: none; }
.ms-preview { min-height: 0; overflow-y: auto; padding: .6rem .9rem; border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-md); background: var(--df-canvas); font-size: .9rem; line-height: 1.8; }
.ms-preview :deep(h1), .ms-preview :deep(h2), .ms-preview :deep(h3) { margin: .6rem 0 .3rem; line-height: 1.35; }
.ms-preview :deep(h2) { font-size: 1.05rem; }
.ms-preview :deep(h3) { font-size: .92rem; color: var(--df-text-muted); }
.ms-preview :deep(p) { margin: 0 0 .6rem; white-space: pre-wrap; }

@media (max-width: 900px) {
  .ms-workspace { grid-template-columns: 1fr; grid-template-rows: auto minmax(0, 1fr); }
  .ms-tree { max-height: 34vh; border-right: 0; border-bottom: 1px solid var(--df-border-soft); }
  .ms-editor-split { grid-template-columns: 1fr; grid-template-rows: minmax(0, 1fr) minmax(0, 1fr); }
}
</style>