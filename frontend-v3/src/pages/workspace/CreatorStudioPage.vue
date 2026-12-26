<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ChevronDown, ChevronUp, Sparkles, Terminal } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import CreatorCopilotPane from './CreatorCopilotPane.vue'
import CreatorOutputPanel from './CreatorOutputPanel.vue'
import CreatorVisualEditor from './CreatorVisualEditor.vue'
import SubmissionWizard from './SubmissionWizard.vue'
import CreatorAddModuleModal from './studio/CreatorAddModuleModal.vue'
import CreatorAssetsGallery from './studio/CreatorAssetsGallery.vue'
import CreatorBlueprintRail from './studio/CreatorBlueprintRail.vue'
import CreatorOverviewDashboard from './studio/CreatorOverviewDashboard.vue'
import CreatorRuleDesigner from './studio/CreatorRuleDesigner.vue'
import CreatorSceneFlowCanvas from './studio/CreatorSceneFlowCanvas.vue'
import CreatorStudioHeader from './studio/CreatorStudioHeader.vue'
import CreatorToolkitPanel from './studio/CreatorToolkitPanel.vue'
import { useCreatorStudioGuide } from './useCreatorStudioGuide'
import { detectStudioProjectKind, type CreatorFileChange } from './useCreatorCopilot'
import { catalogApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { CharacterCard } from '@/api/types'
import {
  buildProjectBlueprint,
  resolveViewForPath,
  type BlueprintNavItem,
  type StudioViewKind,
} from '@/features/creator/blueprintNav'
import {
  buildBatchImportInjection, buildBatchModuleInjection, buildImportedCharacterInjection,
  buildImportedLorebookInjection, buildModuleInjection, type AddableModuleKind, type ModuleInjectionResult,
} from '@/features/creator/moduleAdders'
import { useUnsavedGuard } from '@/composables'
import { useResizablePane } from '@/composables/useResizablePane'
import { downloadResponse } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const toast = useToastStore()
useCreatorStudioGuide()

const projectId = computed(() => String(route.params.projectId || ''))
const initialPrompt = computed(() => String(route.query.prompt || ''))
const project = ref<Record<string, unknown> | null>(null)
const activeView = ref<StudioViewKind>('overview')
const selectedFileKey = ref('plugin.json')
const editorContent = ref('')
const originalContent = ref('')
const loading = ref(false)
const runningAction = ref('')
const lastResult = ref<Record<string, unknown> | null>(null)
const outputOpen = ref(false)
const aiOpen = ref(true)
const { width: aiWidth, dragging: draggingAi, startResize: startAiResize } = useResizablePane({
  storageKey: 'df_v3_creator_ai_width',
  defaultWidth: 380,
  minWidth: 300,
  maxWidth: 560,
})
const recentlyAiUpdated = ref<Set<string>>(new Set())
const lastAiChange = ref<CreatorFileChange | null>(null)
const externalUpdateConflict = ref(false)
const newFilePath = ref('')
const createFileOpen = ref(false)
const addModuleOpen = ref(false)
const submissionOpen = ref(false)
const validatedOk = ref(false)
const playtestedOk = ref(false)
const copilotRef = ref<{ ask: (prompt: string, opts?: { includeActiveFile?: boolean }) => void } | null>(null)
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
  return out.sort((a, b) => (a.path === 'plugin.json' ? -1 : b.path === 'plugin.json' ? 1 : a.path.localeCompare(b.path)))
})
const blueprint = computed(() =>
  buildProjectBlueprint(projectFiles.value, { validated: validatedOk.value, playtested: playtestedOk.value }),
)
const projectKind = computed(() => detectStudioProjectKind(projectFiles.value))
const isDirty = computed(() => activeView.value !== 'overview' && activeView.value !== 'assets' && activeView.value !== 'toolkit' && editorContent.value !== originalContent.value)
const unsavedGuard = useUnsavedGuard({ isDirty, save: saveCurrentFile, canSave: () => !runningAction.value, discard: () => { editorContent.value = originalContent.value; externalUpdateConflict.value = false }, beforeUnload: true, routeLeave: true, routeUpdate: true })
const manifestContent = computed(() => projectFiles.value.find(f => f.path === 'plugin.json')?.content || '{}')
const assetsFilePath = computed(() => projectFiles.value.find(f => /(^|\/)content\/assets\/[^/]+\.json$/i.test(f.path))?.path || 'content/assets/gallery.json')
const assetsContent = computed(() => projectFiles.value.find(f => f.path === assetsFilePath.value)?.content || '{"schema_version":1,"items":[]}')

const manifestMeta = computed(() => ({
  id: blueprint.value.id || projectId.value || 'my-pack',
  name: blueprint.value.name || String(project.value?.name || projectId.value || 'my-pack'),
  description: blueprint.value.description,
  version: blueprint.value.version || '0.1.0',
  fileName: `${blueprint.value.id || projectId.value || 'my-pack'}-${blueprint.value.version || '0.1.0'}.dfplugin`,
}))

const hasOutputError = computed(() => Boolean(lastResult.value && (lastResult.value.ok === false || lastResult.value.valid === false)))
async function confirmDiscardIfDirty(nextPath?: string): Promise<boolean> {
  if (!isDirty.value || (nextPath && nextPath === selectedFileKey.value)) return true
  return unsavedGuard.confirmLeave({ reason: 'custom', title: selectedFileKey.value, content: t('unsavedChangesConfirm') })
}
async function selectFile(path: string, force = false, explicitView?: StudioViewKind) {
  if (!force && !(await confirmDiscardIfDirty(path))) return
  selectedFileKey.value = path
  activeView.value = explicitView || resolveViewForPath(path)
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
async function handleSelectNav(item: BlueprintNavItem) {
  if (item.view === 'overview' || item.view === 'assets' || item.view === 'toolkit') {
    if (!(await confirmDiscardIfDirty())) return
    activeView.value = item.view
    if (item.path) selectedFileKey.value = item.path
    return
  }
  if (item.path) await selectFile(item.path, false, item.view)
}
async function navigateToView(view: StudioViewKind, path?: string) {
  if (view === 'overview' || view === 'assets' || view === 'toolkit') {
    if (!(await confirmDiscardIfDirty())) return
    activeView.value = view
    return
  }
  if (path && projectFiles.value.some(f => f.path === path)) {
    await selectFile(path, false, view)
    return
  }
  if (view === 'scenes') {
    const adv = projectFiles.value.find(f => f.path.endsWith('adventure.json'))
    if (adv) { await selectFile(adv.path, false, 'scenes'); return }
  }
  await selectFile('plugin.json', false, 'manifest')
}
async function load(preserveSelected = false, respectDirty = false) {
  if (!projectId.value) return
  loading.value = true
  try {
    const res = await catalogApi.creatorDetail(projectId.value)
    project.value = res.project || (res as unknown as Record<string, unknown>)
    if (!preserveSelected) {
      activeView.value = 'overview'
      selectedFileKey.value = projectFiles.value[0]?.path || 'plugin.json'
      editorContent.value = projectFiles.value[0]?.content || ''
      originalContent.value = editorContent.value
      return
    }
    if (activeView.value === 'overview' || activeView.value === 'assets' || activeView.value === 'toolkit') return
    const target = projectFiles.value.some(f => f.path === selectedFileKey.value) ? selectedFileKey.value : (projectFiles.value[0]?.path || 'plugin.json')
    if (respectDirty && target === selectedFileKey.value && isDirty.value) {
      const latest = projectFiles.value.find(item => item.path === target)?.content || ''
      if (latest !== originalContent.value) externalUpdateConflict.value = true
      return
    }
    await selectFile(target, true, activeView.value)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}
async function patchFilesAndOpen(files: Record<string, string>, openPath?: string): Promise<boolean> {
  if (!projectId.value || runningAction.value) return false
  runningAction.value = 'save'
  const currentPath = selectedFileKey.value
  const sentCurrentContent = files[currentPath]
  try {
    const rev = typeof project.value?.revision === 'number' ? project.value.revision : undefined
    await catalogApi.saveCreatorProject(projectId.value, {
      ...(rev !== undefined ? { expected_revision: rev } : {}),
      files,
    })
    validatedOk.value = false
    toast.success(t('saved'))
    if (typeof sentCurrentContent === 'string') {
      originalContent.value = sentCurrentContent
      if (editorContent.value === sentCurrentContent) externalUpdateConflict.value = false
    }
    await load(true, true)
    if (openPath && (openPath !== currentPath || !isDirty.value)) await selectFile(openPath, true)
    return true
  } catch (err) {
    toast.error(errorMessage(err))
    return false
  } finally {
    runningAction.value = ''
  }
}

async function applyModuleInjection(inj: ModuleInjectionResult) {
  addModuleOpen.value = false
  if (Object.keys(inj.files).length) await patchFilesAndOpen(inj.files, inj.openPath)
}
const handleAddModule = (kind: AddableModuleKind, title: string) => applyModuleInjection(buildModuleInjection(kind, title, projectFiles.value, locale.value))
const handleAddAllModules = (items: Array<{ kind: AddableModuleKind; title: string }>) => applyModuleInjection(buildBatchModuleInjection(items, projectFiles.value, locale.value))
const handleImportLorebook = (bookId: string, doc: Record<string, unknown>) => applyModuleInjection(buildImportedLorebookInjection(bookId, doc, projectFiles.value))
const handleImportCharacter = (card: CharacterCard) => applyModuleInjection(buildImportedCharacterInjection(card, projectFiles.value))
const handleImportBatch = (payload: { lorebooks?: Array<{ bookId: string; doc: Record<string, unknown> }>; characters?: CharacterCard[] }) => applyModuleInjection(buildBatchImportInjection(payload, projectFiles.value))

async function handleSaveAssets(nextContent: string) {
  await patchFilesAndOpen({ [assetsFilePath.value]: nextContent })
}

async function handleAiFilesChanged(change: CreatorFileChange) {
  lastAiChange.value = change
  const next = new Set(recentlyAiUpdated.value)
  for (const p of change.paths) next.add(p)
  recentlyAiUpdated.value = next
  validatedOk.value = false
  await load(true, true)
  toast.success(t('creatorAiFilesSynced', { count: change.paths.length || 1 }))
}

function askAiPrompt(prompt: string, includeActiveFile = false) {
  aiOpen.value = true
  copilotRef.value?.ask(prompt, { includeActiveFile })
}

async function saveCurrentFile(): Promise<boolean> {
  if (!projectId.value || !selectedFileKey.value || runningAction.value) return false
  const ok = await patchFilesAndOpen({ [selectedFileKey.value]: editorContent.value }, selectedFileKey.value)
  if (ok) { originalContent.value = editorContent.value; externalUpdateConflict.value = false }
  return ok
}

async function createNewFile() {
  const path = newFilePath.value.trim().replace(/^\/+/, '')
  if (!path || path.includes('..')) { toast.error(t('requestFailed')); return }
  newFilePath.value = ''
  createFileOpen.value = false
  await patchFilesAndOpen({ [path]: path.endsWith('.json') ? '{}\n' : '' }, path)
}

async function deleteProjectFile(path: string) {
  if (!projectId.value || !path || path === 'plugin.json' || runningAction.value) return
  const ok = await toast.confirm({ title: t('delete'), content: path, danger: true })
  if (!ok) return
  runningAction.value = 'save'
  try {
    const rev = typeof project.value?.revision === 'number' ? project.value.revision : undefined
    await catalogApi.saveCreatorProject(projectId.value, { ...(rev !== undefined ? { expected_revision: rev } : {}), remove: [path] })
    toast.success(t('deleted'))
    if (selectedFileKey.value === path) activeView.value = 'overview'
    await load(true)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    runningAction.value = ''
  }
}

async function runAction(action: 'compile' | 'validate' | 'preview' | 'build' | 'install' | 'playtest' | 'undo' | 'submission') {
  if (!projectId.value || runningAction.value) return
  if (isDirty.value && action !== 'undo' && !(await saveCurrentFile())) return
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
    if (action === 'submission') { submissionOpen.value = true; return }
    if (action === 'validate' && res.ok !== false && res.valid !== false) validatedOk.value = true
    if (action === 'playtest' && res.game_key) {
      playtestedOk.value = true
      toast.success(t('playtestProject'))
      void router.push({ name: 'play', query: { game: res.game_key, from_studio: projectId.value } })
      return
    }
    if (action === 'undo') lastAiChange.value = null
    if (res.ok !== false && res.valid !== false) toast.success(res.message || t('testSucceeded'))
    else toast.error(res.message || t('testFailed'))
    await load(true)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    runningAction.value = ''
  }
}

function onGlobalKeydown(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
    e.preventDefault()
    if (isDirty.value) void saveCurrentFile()
  }
}

watch(projectId, () => {
  recentlyAiUpdated.value = new Set()
  lastAiChange.value = null
  validatedOk.value = false
  playtestedOk.value = false
  void load(false)
})

onMounted(() => { void load(false); window.addEventListener('keydown', onGlobalKeydown) })
onBeforeUnmount(() => { window.removeEventListener('keydown', onGlobalKeydown) })
</script>

<template>
  <DfPageShell hide-header dense>
    <!-- Top Unified Studio Bar -->
    <CreatorStudioHeader
      :project-name="manifestMeta.name"
      :readiness-done="blueprint.readinessDoneCount"
      :readiness-total="blueprint.readiness.length"
      :running-action="runningAction"
      :loading="loading"
      :ai-open="aiOpen"
      @back="router.push('/creator')"
      @action="runAction($event)"
      @refresh="load(true, true)"
      @open-ai="aiOpen = true"
    />

    <!-- 3-Pane Unified Creator Workbench -->
    <div class="flex flex-col lg:flex-row gap-3 lg:h-[calc(100vh-148px)] lg:min-h-[580px]">
      <CreatorBlueprintRail
        :groups="blueprint.groups"
        :files="projectFiles"
        :active-view="activeView"
        :selected-path="selectedFileKey"
        :recently-updated="recentlyAiUpdated"
        :disabled="Boolean(runningAction)"
        @select-nav="handleSelectNav"
        @select-file="selectFile($event)"
        @add-module="addModuleOpen = true"
        @create-file="createFileOpen = true"
        @delete-file="deleteProjectFile"
      />

      <section data-guide-target="studio-workspace" class="flex-1 min-w-0 flex flex-col min-h-0 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/95 overflow-hidden">
        <div v-if="activeView !== 'overview' && activeView !== 'assets' && activeView !== 'toolkit'" class="shrink-0 px-3.5 py-2.5 border-b border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2 bg-[var(--bg-surface-2)]/40">
          <h3 class="text-xs font-mono font-semibold text-[var(--text-primary)] truncate">
            {{ selectedFileKey }}<span v-if="isDirty" class="text-[var(--accent-strong)]"> *</span>
          </h3>
          <div class="flex items-center gap-1.5">
            <DfButton size="xs" variant="accent-soft" @click="askAiPrompt(t('creatorAiImproveFilePrompt', { path: selectedFileKey }), true)">
              <Sparkles class="h-3.5 w-3.5" /><span>{{ t('creatorAiEditFileBtn') }}</span>
            </DfButton>
            <DfButton size="xs" variant="primary" :disabled="Boolean(runningAction) || !isDirty" :loading="runningAction === 'save'" @click="saveCurrentFile">
              {{ t('saveAction') }}
            </DfButton>
          </div>
        </div>

        <div v-if="externalUpdateConflict" class="shrink-0 px-3.5 py-2 border-b border-[var(--accent-border)] bg-[var(--accent-soft)]/50 flex flex-wrap items-center justify-between gap-2 text-xs">
          <span class="text-[var(--accent-strong)]">{{ t('creatorAiFileConflictHint') }}</span>
          <div class="flex items-center gap-1.5">
            <DfButton size="xs" variant="primary" @click="selectFile(selectedFileKey, true)">{{ t('creatorAiReloadLatest') }}</DfButton>
            <DfButton size="xs" variant="ghost" @click="externalUpdateConflict = false">{{ t('cancel') }}</DfButton>
          </div>
        </div>

        <div class="flex-1 min-h-0 overflow-y-auto p-4">
          <CreatorOverviewDashboard
            v-if="activeView === 'overview'"
            :blueprint="blueprint"
            :busy="Boolean(runningAction)"
            @navigate="navigateToView"
            @ask-ai="askAiPrompt($event, false)"
            @quick-add="handleAddModule($event, '')"
            @open-add-modal="addModuleOpen = true"
            @validate="runAction('validate')"
            @playtest="runAction('playtest')"
            @publish="runAction('submission')"
          />
          <CreatorSceneFlowCanvas
            v-else-if="activeView === 'scenes'"
            v-model="editorContent"
            @ask-ai="askAiPrompt($event, true)"
          />
          <CreatorRuleDesigner
            v-else-if="activeView === 'rule'"
            v-model="editorContent"
            @ask-ai="askAiPrompt($event, true)"
          />
          <CreatorAssetsGallery
            v-else-if="activeView === 'assets'"
            :content="assetsContent"
            :busy="Boolean(runningAction)"
            @save="handleSaveAssets"
          />
          <CreatorToolkitPanel
            v-else-if="activeView === 'toolkit'"
            :project-id="projectId"
            :revision="typeof project?.revision === 'number' ? project.revision : undefined"
            :manifest-content="manifestContent"
          />
          <CreatorVisualEditor v-else v-model="editorContent" :file-path="selectedFileKey" />
        </div>

        <!-- Collapsible Bottom Diagnostics Drawer -->
        <div data-guide-target="studio-diagnostics" class="shrink-0 border-t border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/35">
          <button type="button" class="w-full h-8 px-3.5 flex items-center justify-between text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer" @click="outputOpen = !outputOpen">
            <span class="inline-flex items-center gap-1.5">
              <Terminal class="h-3.5 w-3.5" :class="hasOutputError ? 'text-[var(--danger)]' : 'text-[var(--accent-strong)]'" />
              <span>{{ t('runtimeLogs') }}</span>
              <span v-if="hasOutputError" class="px-1.5 py-0.5 rounded-full bg-[var(--danger-soft)] text-[var(--danger)] text-[10px]">{{ t('testFailed') }}</span>
            </span>
            <ChevronDown v-if="outputOpen" class="h-3.5 w-3.5" /><ChevronUp v-else class="h-3.5 w-3.5" />
          </button>
          <div v-if="outputOpen" class="px-3.5 pb-3 max-h-56 overflow-y-auto border-t border-[var(--border-subtle)]/60 pt-2.5">
            <CreatorOutputPanel :result="lastResult" @ask-ai-fix="askAiPrompt(t('creatorAiFixPrompt', { details: $event }), false)" />
          </div>
        </div>
      </section>

      <div v-if="aiOpen" class="hidden lg:block w-1.5 -mx-1.5 shrink-0 cursor-col-resize rounded-full hover:bg-[var(--accent)]/45 transition-colors" :class="draggingAi ? 'bg-[var(--accent)]/60' : ''" @pointerdown="startAiResize" />

      <div v-if="aiOpen" class="shrink-0 w-full lg:w-[var(--creator-ai-w)] min-h-[460px] lg:min-h-0 lg:h-full" :style="{ '--creator-ai-w': `${aiWidth}px` }">
        <CreatorCopilotPane
          ref="copilotRef"
          :project-id="projectId"
          :project-kind="projectKind"
          :active-file-path="selectedFileKey"
          :active-view="activeView"
          :last-change="lastAiChange"
          :initial-prompt="initialPrompt"
          @files-changed="handleAiFilesChanged"
          @jump-file="selectFile($event)"
          @undo-ai="runAction('undo')"
          @collapse="aiOpen = false"
        />
      </div>
    </div>

    <CreatorAddModuleModal
      :open="addModuleOpen"
      :busy="Boolean(runningAction)"
      @close="addModuleOpen = false"
      @add-module="handleAddModule"
      @add-all-modules="handleAddAllModules"
      @import-lorebook="handleImportLorebook"
      @import-character="handleImportCharacter"
      @import-batch="handleImportBatch"
    />

    <DfModal :open="createFileOpen" :title="t('creatorAddFileTitle')" width="max-w-md" @close="createFileOpen = false">
      <div class="space-y-2 text-xs">
        <label class="text-[var(--text-secondary)] font-medium">{{ t('creatorFilePathLabel') }}</label>
        <DfInput v-model="newFilePath" placeholder="manuscript/02-chapter.md" @keydown.enter.prevent="createNewFile" />
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="createFileOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="runningAction === 'save'" :disabled="!newFilePath.trim()" @click="createNewFile">{{ t('create') }}</DfButton>
      </template>
    </DfModal>

    <DfModal :open="submissionOpen" :title="t('creatorSubmissionBtn')" width="max-w-2xl" @close="submissionOpen = false">
      <SubmissionWizard
        :plugin-id="manifestMeta.id"
        :plugin-name="manifestMeta.name"
        :description="manifestMeta.description"
        :version="manifestMeta.version"
        :file-name="manifestMeta.fileName"
        :suite="blueprint.suite"
      />
      <template #footer>
        <DfButton variant="primary" @click="submissionOpen = false">{{ t('close') }}</DfButton>
      </template>
    </DfModal>
  </DfPageShell>
</template>
