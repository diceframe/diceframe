<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, CheckCircle2, Eye, FileCode2, Hammer, Package, Play, RefreshCw, RotateCcw, Upload, Wrench } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfCard from '@/components/ui/DfCard.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import { catalogApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { downloadResponse } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { t } = useAppLocale()
const toast = useToastStore()

const projectId = computed(() => String(route.params.projectId || ''))
const project = ref<Record<string, unknown> | null>(null)
const selectedFileKey = ref('manifest.json')
const editorContent = ref('')
const loading = ref(false)
const runningAction = ref('')
const lastResult = ref<Record<string, unknown> | null>(null)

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
  return out
})

const originalContent = ref('')
const isDirty = computed(() => editorContent.value !== originalContent.value)

async function selectFile(path: string, force = false) {
  if (!force && isDirty.value && path !== selectedFileKey.value) {
    const ok = await toast.confirm({ title: selectedFileKey.value, content: t('unsavedChangesConfirm'), danger: true })
    if (!ok) return
  }
  selectedFileKey.value = path
  const f = projectFiles.value.find(item => item.path === path)
  editorContent.value = f?.content || ''
  originalContent.value = editorContent.value
}

async function load(preserveSelected = false) {
  if (!projectId.value) return
  loading.value = true
  try {
    const res = await catalogApi.creatorDetail(projectId.value)
    project.value = res.project || (res as unknown as Record<string, unknown>)
    const target = preserveSelected && projectFiles.value.some(f => f.path === selectedFileKey.value)
      ? selectedFileKey.value
      : (projectFiles.value[0]?.path || 'manifest.json')
    await selectFile(target, true)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    loading.value = false
  }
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
    toast.success(t('settingsSaved'))
    await load(true)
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
      await downloadResponse(resp, `${projectId.value}.dfplugin`)
      toast.success(t('buildProject'))
      return
    }
    const res = await catalogApi.creatorAction(projectId.value, action, rev !== undefined ? { expected_revision: rev } : {})
    lastResult.value = { action, ...res }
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

watch(projectId, () => { void load(false) })
onMounted(() => void load(false))
</script>

<template>
  <DfPageShell
    eyebrow="CREATOR WORKBENCH"
    :title="String(project?.name || project?.title || projectId || t('creatorStudio'))"
    :subtitle="String(project?.description || project?.kind || '')"
  >
    <template #actions>
      <DfButton size="sm" variant="outline" @click="router.push('/creator')"><ArrowLeft class="h-4 w-4" /><span>{{ t('creatorStudio') }}</span></DfButton>
      <DfButton size="sm" :loading="loading" @click="load(true)"><RefreshCw class="h-4 w-4" /><span>{{ t('refresh') }}</span></DfButton>
    </template>

    <!-- Action Pipeline Bar -->
    <DfCard>
      <div class="flex flex-wrap items-center gap-2">
        <DfButton size="sm" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'compile'" @click="runAction('compile')"><Wrench class="h-3.5 w-3.5" /><span>{{ t('compileProject') }}</span></DfButton>
        <DfButton size="sm" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'validate'" @click="runAction('validate')"><CheckCircle2 class="h-3.5 w-3.5 text-[var(--success)]" /><span>{{ t('creatorValidate') }}</span></DfButton>
        <DfButton size="sm" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'preview'" @click="runAction('preview')"><Eye class="h-3.5 w-3.5" /><span>{{ t('open') }}</span></DfButton>
        <DfButton size="sm" variant="accent-soft" :disabled="Boolean(runningAction)" :loading="runningAction === 'build'" @click="runAction('build')"><Package class="h-3.5 w-3.5" /><span>{{ t('buildProject') }}</span></DfButton>
        <DfButton size="sm" variant="primary" :disabled="Boolean(runningAction)" :loading="runningAction === 'install'" @click="runAction('install')"><Upload class="h-3.5 w-3.5" /><span>{{ t('installProject') }}</span></DfButton>
        <DfButton size="sm" variant="accent-soft" :disabled="Boolean(runningAction)" :loading="runningAction === 'playtest'" @click="runAction('playtest')"><Play class="h-3.5 w-3.5" /><span>{{ t('playtestProject') }}</span></DfButton>
        <DfButton size="sm" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'submission'" @click="runAction('submission')"><FileCode2 class="h-3.5 w-3.5" /><span>{{ t('creatorSubmissionBtn') }}</span></DfButton>
        <DfButton size="sm" variant="ghost" :disabled="Boolean(runningAction)" :loading="runningAction === 'undo'" @click="runAction('undo')"><RotateCcw class="h-3.5 w-3.5" /><span>{{ t('undoChange') }}</span></DfButton>
      </div>
    </DfCard>

    <!-- 3-Pane IDE: File Tree / Editor / Output Console -->
    <div class="grid grid-cols-1 lg:grid-cols-[220px_minmax(0,1.4fr)_minmax(260px,1fr)] gap-4 items-start">
      <DfCard>
        <h3 class="text-xs font-semibold text-[var(--text-secondary)] mb-2.5">{{ t('creatorFilesTitle') }}</h3>
        <div v-if="!projectFiles.length" class="py-8 text-center text-xs text-[var(--text-muted)]">
          <Hammer class="h-6 w-6 mx-auto mb-2 text-[var(--accent-strong)]" />
          {{ t('noResults') }}
        </div>
        <div v-else class="space-y-1">
          <button
            v-for="f in projectFiles"
            :key="f.path"
            type="button"
            class="w-full flex items-center gap-2 px-2.5 py-2 rounded-lg text-xs text-left truncate cursor-pointer"
            :class="selectedFileKey === f.path ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]'"
            @click="selectFile(f.path)"
          >
            <FileCode2 class="h-3.5 w-3.5 shrink-0" />
            <span class="truncate">{{ f.path }}</span>
          </button>
        </div>
      </DfCard>

      <DfCard>
        <div class="flex items-center justify-between gap-2 mb-2.5">
          <h3 class="text-xs font-mono font-semibold text-[var(--text-primary)] truncate">{{ selectedFileKey }}<span v-if="isDirty" class="text-[var(--accent-strong)]"> *</span></h3>
          <DfButton size="xs" variant="primary" :disabled="Boolean(runningAction)" :loading="runningAction === 'save'" @click="saveCurrentFile">{{ t('saveAction') }}</DfButton>
        </div>
        <textarea
          v-model="editorContent"
          rows="18"
          class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/80 p-3.5 font-mono text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
        />
      </DfCard>

      <DfCard>
        <h3 class="text-xs font-semibold text-[var(--text-secondary)] mb-2.5">{{ t('runtimeLogs') }}</h3>
        <p v-if="!lastResult" class="py-10 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</p>
        <pre v-else class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/75 p-3.5 text-[11.5px] font-mono text-[var(--text-secondary)] overflow-auto max-h-[420px]">{{ JSON.stringify(lastResult, null, 2) }}</pre>
      </DfCard>
    </div>
  </DfPageShell>
</template>
