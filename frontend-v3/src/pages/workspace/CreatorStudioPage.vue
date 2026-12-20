<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft, CheckCircle2, ChevronDown, ChevronUp, Eye, FileCode2,
  Package, PanelRightOpen, Play, RefreshCw, RotateCcw, Sparkles,
  Terminal, Upload, Wrench,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import CreatorCopilotPane from './CreatorCopilotPane.vue'
import CreatorFileTreePane from './CreatorFileTreePane.vue'
import CreatorOutputPanel from './CreatorOutputPanel.vue'
import CreatorVisualEditor from './CreatorVisualEditor.vue'
import SubmissionWizard from './SubmissionWizard.vue'
import { detectStudioProjectKind, type CreatorFileChange } from './useCreatorCopilot'
import { catalogApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { downloadResponse } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const AI_WIDTH_KEY = 'df_v3_creator_ai_width'
const DEFAULT_AI_WIDTH = 380
const MIN_AI_WIDTH = 300
const MAX_AI_WIDTH = 560

const route = useRoute()
const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()

const projectId = computed(() => String(route.params.projectId || ''))
const initialPrompt = computed(() => String(route.query.prompt || ''))
const project = ref<Record<string, unknown> | null>(null)
const selectedFileKey = ref('plugin.json')
const editorContent = ref('')
const originalContent = ref('')
const loading = ref(false)
const runningAction = ref('')
const lastResult = ref<Record<string, unknown> | null>(null)
const outputOpen = ref(false)
const aiOpen = ref(true)
const aiWidth = ref(readStoredAiWidth())
const draggingAi = ref(false)
const recentlyAiUpdated = ref<Set<string>>(new Set())
const externalUpdateConflict = ref(false)
const newFilePath = ref('')
const createFileOpen = ref(false)
const submissionOpen = ref(false)
const copilotRef = ref<{ ask: (prompt: string, opts?: { includeActiveFile?: boolean }) => void } | null>(null)
let resizeCleanup: (() => void) | null = null

function readStoredAiWidth(): number {
  try {
    const n = Number(localStorage.getItem(AI_WIDTH_KEY))
    if (Number.isFinite(n) && n >= MIN_AI_WIDTH && n <= MAX_AI_WIDTH) return Math.round(n)
  } catch { /* ignore */ }
  return DEFAULT_AI_WIDTH
}

const projectFiles = computed<Array<{ path: string; content: string }>>(() => {
  const p = project.value
  if (!p) return []
  const out: Array<{ path: string; content: string }> = []
  const rawFiles = p.files
  if (Array.isArray(rawFiles)) {
    for (const f of rawFiles) {
      if (typeof f === 'string') out.push({ path: f, content: '' })
      else if (f && typeof f === 'object') {
        const rec = f as Record<string, unknown>
        out.push({ path: String(rec.path || rec.name || 'file'), content: String(rec.content ?? JSON.stringify(rec, null, 2)) })
      }
    }
  } else if (rawFiles && typeof rawFiles === 'object') {
    for (const [k, v] of Object.entries(rawFiles as Record<string, unknown>)) {
      out.push({ path: k, content: typeof v === 'string' ? v : JSON.stringify(v, null, 2) })
    }
  }
  return out.sort((a, b) => {
    if (a.path === 'plugin.json') return -1
    if (b.path === 'plugin.json') return 1
    return a.path.localeCompare(b.path)
  })
})

const projectKind = computed(() => detectStudioProjectKind(projectFiles.value))
const isDirty = computed(() => editorContent.value !== originalContent.value)

const manifestMeta = computed(() => {
  const mf = projectFiles.value.find(f => f.path === 'plugin.json')
  try {
    const parsed = mf ? (JSON.parse(mf.content) as Record<string, unknown>) : {}
    const id = String(parsed.id || projectId.value || 'my-pack')
    const version = String(parsed.version || '0.1.0')
    return { id, version, fileName: `${id}-${version}.dfplugin` }
  } catch {
    return { id: projectId.value || 'my-pack', version: '0.1.0', fileName: `${projectId.value || 'my-pack'}-0.1.0.dfplugin` }
  }
})

const hasOutputError = computed(() =>
  Boolean(lastResult.value && (lastResult.value.ok === false || lastResult.value.valid === false)),
)

async function selectFile(path: string, force = false) {
  if (!force && isDirty.value && path !== selectedFileKey.value) {
    const ok = await toast.confirm({ title: selectedFileKey.value, content: t('unsavedChangesConfirm'), danger: true })
    if (!ok) return
  }
  selectedFileKey.value = path
  const f = projectFiles.value.find(item => item.path === path)
  editorContent.value = f?.content || ''
  originalContent.value = editorContent.value
  externalUpdateConflict.value = false
  if (recentlyAiUpdated.value.has(path)) {
    const next = new Set(recentlyAiUpdated.value)
    next.delete(path)
    recentlyAiUpdated.value = next
  }
}

async function load(preserveSelected = false, respectDirty = false) {
  if (!projectId.value) return
  loading.value = true
  try {
    const res = await catalogApi.creatorDetail(projectId.value)
    project.value = res.project || (res as unknown as Record<string, unknown>)
    const target = preserveSelected && projectFiles.value.some(f => f.path === selectedFileKey.value)
      ? selectedFileKey.value
      : (projectFiles.value[0]?.path || 'plugin.json')
    if (respectDirty && target === selectedFileKey.value && isDirty.value) {
      const latest = projectFiles.value.find(item => item.path === target)?.content || ''
      if (latest !== originalContent.value) externalUpdateConflict.value = true
      return
    }
    await selectFile(target, true)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

async function handleAiFilesChanged(change: CreatorFileChange) {
  const next = new Set(recentlyAiUpdated.value)
  for (const p of change.paths) next.add(p)
  recentlyAiUpdated.value = next
  await load(true, true)
  if (change.paths.length && !projectFiles.value.some(f => f.path === selectedFileKey.value)) {
    const first = change.paths.find(p => projectFiles.value.some(f => f.path === p))
    if (first) await selectFile(first, true)
  }
  toast.success(t('creatorAiFilesSynced', { count: change.paths.length || 1 }))
}

function reloadFromDisk() {
  void selectFile(selectedFileKey.value, true)
}

function askAiAboutCurrentFile() {
  aiOpen.value = true
  copilotRef.value?.ask(
    t('creatorAiImproveFilePrompt', { path: selectedFileKey.value }),
    { includeActiveFile: true },
  )
}

function askAiFixDiagnostics(summary: string) {
  aiOpen.value = true
  copilotRef.value?.ask(
    t('creatorAiFixPrompt', { details: summary }),
    { includeActiveFile: false },
  )
}

async function saveCurrentFile() {
  if (!projectId.value || !selectedFileKey.value || runningAction.value) return
  runningAction.value = 'save'
  try {
    const rev = typeof project.value?.revision === 'number' ? project.value.revision : undefined
    await catalogApi.saveCreatorProject(projectId.value, {
      ...(rev !== undefined ? { expected_revision: rev } : {}),
      files: { [selectedFileKey.value]: editorContent.value },
    })
    originalContent.value = editorContent.value
    externalUpdateConflict.value = false
    toast.success(t('settingsSaved'))
    await load(true)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    runningAction.value = ''
  }
}

async function createNewFile() {
  const path = newFilePath.value.trim().replace(/^\/+/, '')
  if (!projectId.value || !path || runningAction.value) return
  if (path.includes('..')) {
    toast.error(t('requestFailed'))
    return
  }
  runningAction.value = 'save'
  try {
    const rev = typeof project.value?.revision === 'number' ? project.value.revision : undefined
    const initial = path.endsWith('.json') ? '{}\n' : ''
    await catalogApi.saveCreatorProject(projectId.value, {
      ...(rev !== undefined ? { expected_revision: rev } : {}),
      files: { [path]: initial },
    })
    newFilePath.value = ''
    createFileOpen.value = false
    selectedFileKey.value = path
    toast.success(t('settingsSaved'))
    await load(true)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    runningAction.value = ''
  }
}

async function deleteProjectFile(path: string) {
  if (!projectId.value || !path || path === 'plugin.json' || runningAction.value) return
  const ok = await toast.confirm({ title: t('delete'), content: path, danger: true })
  if (!ok) return
  runningAction.value = 'save'
  try {
    const rev = typeof project.value?.revision === 'number' ? project.value.revision : undefined
    await catalogApi.saveCreatorProject(projectId.value, {
      ...(rev !== undefined ? { expected_revision: rev } : {}),
      remove: [path],
    })
    toast.success(t('deleted'))
    await load(selectedFileKey.value !== path)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    runningAction.value = ''
  }
}

async function runAction(action: 'compile' | 'validate' | 'preview' | 'build' | 'install' | 'playtest' | 'undo' | 'submission') {
  if (!projectId.value || runningAction.value) return
  runningAction.value = action
  try {
    const rev = typeof project.value?.revision === 'number' ? project.value.revision : undefined
    if (action === 'build') {
      const resp = await catalogApi.buildCreatorProject(projectId.value, rev)
      await downloadResponse(resp, manifestMeta.value.fileName)
      toast.success(t('buildProject'))
      return
    }
    const res = await catalogApi.creatorAction(projectId.value, action, rev !== undefined ? { expected_revision: rev } : {})
    lastResult.value = { action, ...res }
    outputOpen.value = true
    if (action === 'submission') {
      submissionOpen.value = true
      return
    }
    if (action === 'playtest' && res.game_key) {
      toast.success(t('playtestProject'))
      void router.push({ name: 'play', query: { game: res.game_key } })
      return
    }
    if (res.ok !== false && res.valid !== false) toast.success(res.message || t('testSucceeded'))
    else toast.error(res.message || t('testFailed'))
    await load(true)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    runningAction.value = ''
  }
}

function startAiResize(e: PointerEvent) {
  e.preventDefault()
  resizeCleanup?.()
  draggingAi.value = true
  const startX = e.clientX
  const startW = aiWidth.value
  const onMove = (ev: PointerEvent) => {
    const next = Math.max(MIN_AI_WIDTH, Math.min(MAX_AI_WIDTH, Math.round(startW - (ev.clientX - startX))))
    aiWidth.value = next
  }
  const onUp = () => {
    draggingAi.value = false
    try { localStorage.setItem(AI_WIDTH_KEY, String(aiWidth.value)) } catch { /* ignore */ }
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    window.removeEventListener('pointercancel', onUp)
    resizeCleanup = null
  }
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
  window.addEventListener('pointercancel', onUp)
  resizeCleanup = onUp
}

function onGlobalKeydown(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
    e.preventDefault()
    if (isDirty.value) void saveCurrentFile()
  }
}

watch(projectId, () => {
  recentlyAiUpdated.value = new Set()
  void load(false)
})

onMounted(() => {
  void load(false)
  window.addEventListener('keydown', onGlobalKeydown)
})

onBeforeUnmount(() => {
  resizeCleanup?.()
  window.removeEventListener('keydown', onGlobalKeydown)
})
</script>

<template>
  <DfPageShell hide-header class="!py-4 !px-4 md:!px-6 !space-y-3">
    <!-- Compact Top Studio Bar -->
    <header class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/95 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2.5">
      <div class="flex items-center gap-2.5 min-w-0">
        <DfButton size="xs" variant="ghost" @click="router.push('/creator')">
          <ArrowLeft class="h-3.5 w-3.5" />
          <span>{{ t('creatorStudio') }}</span>
        </DfButton>
        <span class="h-4 w-px bg-[var(--border-subtle)]" />
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <h1 class="df-display text-sm md:text-base font-bold text-[var(--text-primary)] truncate">
              {{ String(project?.name || project?.title || projectId || t('creatorStudio')) }}
            </h1>
            <span v-if="typeof project?.revision === 'number'" class="px-1.5 py-0.5 rounded-md bg-[var(--bg-surface-2)] font-mono text-[10px] text-[var(--text-muted)]">
              r{{ project.revision }}
            </span>
          </div>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-1.5">
        <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'compile'" @click="runAction('compile')"><Wrench class="h-3.5 w-3.5" /><span>{{ t('compileProject') }}</span></DfButton>
        <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'validate'" @click="runAction('validate')"><CheckCircle2 class="h-3.5 w-3.5 text-[var(--success)]" /><span>{{ t('creatorValidate') }}</span></DfButton>
        <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'preview'" @click="runAction('preview')"><Eye class="h-3.5 w-3.5" /><span>{{ t('open') }}</span></DfButton>
        <DfButton size="xs" variant="accent-soft" :disabled="Boolean(runningAction)" :loading="runningAction === 'playtest'" @click="runAction('playtest')"><Play class="h-3.5 w-3.5" /><span>{{ t('playtestProject') }}</span></DfButton>
        <DfButton size="xs" variant="primary" :disabled="Boolean(runningAction)" :loading="runningAction === 'install'" @click="runAction('install')"><Upload class="h-3.5 w-3.5" /><span>{{ t('installProject') }}</span></DfButton>
        <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'build'" @click="runAction('build')"><Package class="h-3.5 w-3.5" /><span>{{ t('buildProject') }}</span></DfButton>
        <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'submission'" @click="runAction('submission')"><FileCode2 class="h-3.5 w-3.5" /><span>{{ t('creatorSubmissionBtn') }}</span></DfButton>
        <DfButton size="xs" variant="ghost" :disabled="Boolean(runningAction)" :loading="runningAction === 'undo'" :title="t('undoChange')" @click="runAction('undo')"><RotateCcw class="h-3.5 w-3.5" /></DfButton>
        <DfButton size="xs" variant="ghost" :loading="loading" :title="t('refresh')" @click="load(true)"><RefreshCw class="h-3.5 w-3.5" /></DfButton>
        <DfButton
          v-if="!aiOpen"
          size="xs"
          variant="accent-soft"
          data-testid="creator-open-ai-btn"
          @click="aiOpen = true"
        >
          <PanelRightOpen class="h-3.5 w-3.5" />
          <span>{{ t('creatorAiTitle') }}</span>
        </DfButton>
      </div>
    </header>

    <!-- 3-Pane AI-Native Studio Workbench -->
    <div class="flex flex-col lg:flex-row gap-3 lg:h-[calc(100vh-148px)] lg:min-h-[580px]">
      <!-- Left: File Tree -->
      <CreatorFileTreePane
        :files="projectFiles"
        :selected-path="selectedFileKey"
        :recently-updated="recentlyAiUpdated"
        :disabled="Boolean(runningAction)"
        @select="selectFile($event)"
        @create="createFileOpen = true"
        @delete="deleteProjectFile($event)"
      />

      <!-- Center: Visual / Source Editor + Collapsible Output Drawer -->
      <section class="flex-1 min-w-0 flex flex-col min-h-0 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/95 overflow-hidden">
        <div class="shrink-0 px-3.5 py-2.5 border-b border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2 bg-[var(--bg-surface-2)]/40">
          <h3 class="text-xs font-mono font-semibold text-[var(--text-primary)] truncate">
            {{ selectedFileKey }}<span v-if="isDirty" class="text-[var(--accent-strong)]"> *</span>
          </h3>
          <div class="flex items-center gap-1.5">
            <DfButton size="xs" variant="accent-soft" @click="askAiAboutCurrentFile">
              <Sparkles class="h-3.5 w-3.5" />
              <span>{{ t('creatorAiEditFileBtn') }}</span>
            </DfButton>
            <DfButton size="xs" variant="primary" :disabled="Boolean(runningAction) || !isDirty" :loading="runningAction === 'save'" @click="saveCurrentFile">
              {{ t('saveAction') }}
            </DfButton>
          </div>
        </div>

        <div
          v-if="externalUpdateConflict"
          class="shrink-0 px-3.5 py-2 border-b border-[var(--accent-border)] bg-[var(--accent-soft)]/50 flex flex-wrap items-center justify-between gap-2 text-xs"
        >
          <span class="text-[var(--accent-strong)]">{{ t('creatorAiFileConflictHint') }}</span>
          <div class="flex items-center gap-1.5">
            <DfButton size="xs" variant="primary" @click="reloadFromDisk">{{ t('creatorAiReloadLatest') }}</DfButton>
            <DfButton size="xs" variant="ghost" @click="externalUpdateConflict = false">{{ t('cancel') }}</DfButton>
          </div>
        </div>

        <div class="flex-1 min-h-0 overflow-y-auto p-3.5">
          <CreatorVisualEditor v-model="editorContent" :file-path="selectedFileKey" />
        </div>

        <!-- Collapsible Bottom Diagnostics / Output Drawer -->
        <div class="shrink-0 border-t border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/35">
          <button
            type="button"
            class="w-full h-8 px-3.5 flex items-center justify-between text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
            @click="outputOpen = !outputOpen"
          >
            <span class="inline-flex items-center gap-1.5">
              <Terminal class="h-3.5 w-3.5" :class="hasOutputError ? 'text-[var(--danger)]' : 'text-[var(--accent-strong)]'" />
              <span>{{ t('runtimeLogs') }}</span>
              <span v-if="hasOutputError" class="px-1.5 py-0.5 rounded-full bg-[var(--danger-soft)] text-[var(--danger)] text-[10px]">
                {{ t('testFailed') }}
              </span>
            </span>
            <ChevronDown v-if="outputOpen" class="h-3.5 w-3.5" />
            <ChevronUp v-else class="h-3.5 w-3.5" />
          </button>
          <div v-if="outputOpen" class="px-3.5 pb-3 max-h-56 overflow-y-auto border-t border-[var(--border-subtle)]/60 pt-2.5">
            <CreatorOutputPanel :result="lastResult" @ask-ai-fix="askAiFixDiagnostics" />
          </div>
        </div>
      </section>

      <!-- Desktop Resize Handle -->
      <div
        v-if="aiOpen"
        class="hidden lg:block w-1.5 -mx-1.5 shrink-0 cursor-col-resize rounded-full hover:bg-[var(--accent)]/45 transition-colors"
        :class="draggingAi ? 'bg-[var(--accent)]/60' : ''"
        @pointerdown="startAiResize"
      />

      <!-- Right: Embedded Project-Scoped AI Copilot -->
      <div
        v-if="aiOpen"
        class="shrink-0 w-full lg:w-[var(--creator-ai-w)] min-h-[460px] lg:min-h-0 lg:h-full"
        :style="{ '--creator-ai-w': `${aiWidth}px` }"
      >
        <CreatorCopilotPane
          ref="copilotRef"
          :project-id="projectId"
          :project-kind="projectKind"
          :active-file-path="selectedFileKey"
          :initial-prompt="initialPrompt"
          @files-changed="handleAiFilesChanged"
          @collapse="aiOpen = false"
        />
      </div>
    </div>

    <!-- Create File Modal -->
    <DfModal :open="createFileOpen" :title="t('creatorAddFileTitle')" width="max-w-md" @close="createFileOpen = false">
      <div class="space-y-2 text-xs">
        <label class="text-[var(--text-secondary)] font-medium">{{ t('creatorFilePathLabel') }}</label>
        <DfInput v-model="newFilePath" placeholder="manuscript/02-chapter.md" @keydown.enter.prevent="createNewFile" />
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="createFileOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="runningAction === 'save'" :disabled="!newFilePath.trim()" @click="createNewFile">
          {{ t('create') }}
        </DfButton>
      </template>
    </DfModal>

    <!-- Submission Wizard Modal -->
    <DfModal :open="submissionOpen" :title="t('creatorSubmissionBtn')" width="max-w-xl" @close="submissionOpen = false">
      <SubmissionWizard
        :plugin-id="manifestMeta.id"
        :version="manifestMeta.version"
        :file-name="manifestMeta.fileName"
      />
      <template #footer>
        <DfButton variant="primary" @click="submissionOpen = false">{{ t('close') }}</DfButton>
      </template>
    </DfModal>
  </DfPageShell>
</template>
