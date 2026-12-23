<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertTriangle, CheckCircle2, CloudDownload, History, MoreHorizontal, Package, RefreshCw, RotateCcw, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfPopover from '@/components/ui/DfPopover.vue'
import { systemApi } from '@/api/endpoints'
import { ApiError, errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'
import { selectReleaseNotes } from '@/lib/releaseNotes'
import { useToastStore } from '@/stores/useToastStore'
import { useUpdateStore } from '@/stores/useUpdateStore'

interface BundleEntry {
  id: string
  version: string
  source: string
  active: boolean
  available: boolean
}

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const toast = useToastStore()
const updateStore = useUpdateStore()

const uiReleaseNotesHtml = computed(() =>
  renderMarkdown(selectReleaseNotes(updateStore.uiCheck?.release_notes, locale.value).text, { images: false }),
)

const cardEl = ref<HTMLElement | null>(null)
const loading = ref(false)
const busy = ref(false)
const moreOpen = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)
let autoUiHandled = false

const statusData = computed(() => updateStore.uiStatus)
const remoteDl = computed(() => updateStore.uiRemoteDownload)
const bundles = computed<BundleEntry[]>(() => {
  const raw = statusData.value?.bundles
  return Array.isArray(raw) ? (raw as BundleEntry[]) : []
})

const modCheck = computed(() => {
  const raw = statusData.value?.modification_check
  return (raw && typeof raw === 'object' ? raw : {}) as {
    dirty?: boolean
    modified_files?: string[]
    added_files?: string[]
    removed_files?: string[]
  }
})

const dirtyFiles = computed(() => [
  ...(modCheck.value.modified_files || []),
  ...(modCheck.value.added_files || []),
  ...(modCheck.value.removed_files || []),
])

async function load() {
  loading.value = true
  try {
    await updateStore.refreshUiStatus()
  } finally {
    loading.value = false
  }
}

async function checkRemoteUi() {
  try {
    const res = await updateStore.checkUiUpdate()
    if (res?.update_available) toast.success(`${t('updateUiTrack')}: v${res.latest_version}`)
    else if (res?.no_release) toast.info(t('uiNoReleaseYet'))
    else if (res?.ok) toast.info(t('uiUpdateUpToDate'))
    else if (res?.error) toast.error(String(res.error))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function startRemoteDownload() {
  busy.value = true
  try {
    await updateStore.startUiDownload('prompt')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function confirmStagedBackupApply() {
  const proceed = await toast.confirm({
    title: t('uiBundleConflictTitle'),
    content: t('uiBundleConflictBody'),
  })
  if (!proceed) return
  busy.value = true
  try {
    await updateStore.applyStagedUi('backup_and_replace')
    toast.info(t('updateUiDoneReload'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function uploadBundle(file: File, onConflict: 'prompt' | 'backup_and_replace' = 'prompt') {
  busy.value = true
  try {
    const form = new FormData()
    form.append('on_conflict', onConflict)
    form.append('file', file)
    updateStore.uiStatus = await systemApi.uiBundleInstall(form)
    toast.info(t('updateUiDoneReload'))
  } catch (err) {
    if (err instanceof ApiError && err.code === 'LOCAL_MODIFICATIONS_DETECTED' && onConflict === 'prompt') {
      const proceed = await toast.confirm({ title: t('uiBundleConflictTitle'), content: t('uiBundleConflictBody') })
      if (proceed) await uploadBundle(file, 'backup_and_replace')
      return
    }
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function onPickZip(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (file) await uploadBundle(file, 'prompt')
}

async function activateBundle(bundleId: string) {
  busy.value = true
  try {
    updateStore.uiStatus = await systemApi.uiBundleActivate(bundleId, 'prompt')
    toast.info(t('updateUiDoneReload'))
  } catch (err) {
    if (err instanceof ApiError && err.code === 'LOCAL_MODIFICATIONS_DETECTED') {
      const proceed = await toast.confirm({ title: t('uiBundleConflictTitle'), content: t('uiBundleConflictBody') })
      if (proceed) {
        updateStore.uiStatus = await systemApi.uiBundleActivate(bundleId, 'backup_and_replace')
        toast.info(t('updateUiDoneReload'))
      }
      return
    }
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function rollbackBundle() {
  const ok = await toast.confirm({ title: t('rollback'), content: t('rollbackConfirmBody'), danger: true })
  if (!ok) return
  busy.value = true
  try {
    updateStore.uiStatus = await systemApi.uiBundleRollback()
    toast.info(t('updateUiDoneReload'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

function runMoreAction(action: () => void | Promise<void>): void {
  moreOpen.value = false
  void action()
}

function reloadPage() {
  window.location.reload()
}

async function handleFocusAutoDownload() {
  if (String(route.query.focus || '') !== 'ui-update' || autoUiHandled) return
  autoUiHandled = true
  cardEl.value?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  await updateStore.checkUiUpdate()
  if (updateStore.hasUiUpdate && !updateStore.isUiBusy && remoteDl.value.state !== 'conflict' && remoteDl.value.state !== 'done') {
    await startRemoteDownload()
  }
  const nextQuery = { ...route.query }
  delete nextQuery.focus
  void router.replace({ query: nextQuery })
}

onMounted(() => {
  void load()
  if (!updateStore.uiCheck) void updateStore.checkUiUpdate()
  void handleFocusAutoDownload()
})

watch(() => route.query.focus, () => {
  if (String(route.query.focus || '') === 'ui-update') {
    autoUiHandled = false
    void handleFocusAutoDownload()
  }
})
</script>

<template>
  <section ref="cardEl" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
    <input ref="fileInput" type="file" accept=".zip,application/zip" class="hidden" @change="onPickZip" />
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <Package class="h-4 w-4 text-[var(--accent-strong)]" />
        <h3 class="text-sm font-bold text-[var(--text-primary)]">{{ t('uiBundleTitle') }}</h3>
        <span
          v-if="statusData"
          class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] font-mono text-[11px] text-[var(--text-secondary)]"
        >
          {{ statusData.active_version || 'builtin' }} · API v{{ statusData.api_contract_version ?? 1 }}
        </span>
      </div>
      <div class="flex flex-wrap items-center gap-1.5">
        <DfButton size="xs" variant="outline" :loading="updateStore.checkingUi" @click="checkRemoteUi">
          <CloudDownload class="h-3.5 w-3.5" />
          <span>{{ t('checkUiUpdate') }}</span>
        </DfButton>
        <DfButton size="xs" variant="primary" :loading="busy" @click="fileInput?.click()">
          <Upload class="h-3.5 w-3.5" />
          <span>{{ t('uiBundleUploadBtn') }}</span>
        </DfButton>
        <DfPopover v-model:open="moreOpen" align="end" width="w-48">
          <template #trigger>
            <DfButton size="xs" variant="outline" :aria-label="t('updateMoreActions')">
              <MoreHorizontal class="h-3.5 w-3.5" />
              <span>{{ t('updateMoreActions') }}</span>
            </DfButton>
          </template>
          <div class="space-y-0.5">
            <button
              type="button"
              :disabled="loading || busy"
              class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-45 disabled:pointer-events-none cursor-pointer"
              @click="runMoreAction(load)"
            >
              <RefreshCw class="h-3.5 w-3.5" />
              <span>{{ t('refresh') }}</span>
            </button>
            <div class="my-1 border-t border-[var(--border-subtle)]" />
            <button
              type="button"
              :disabled="busy"
              class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-45 disabled:pointer-events-none cursor-pointer"
              @click="runMoreAction(rollbackBundle)"
            >
              <RotateCcw class="h-3.5 w-3.5" />
              <span>{{ t('rollback') }}</span>
            </button>
          </div>
        </DfPopover>
      </div>
    </div>

    <p class="text-xs text-[var(--text-muted)] leading-relaxed">{{ t('uiBundleSubtitle') }} {{ t('uiSilentPolicyHint') }}</p>

    <!-- Remote UI Bundle Update Available Banner -->
    <div
      v-if="updateStore.hasUiUpdate"
      class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/35 p-3.5 space-y-2.5 text-xs"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <strong class="text-[var(--text-primary)]">{{ t('updateUiTrack') }}: v{{ updateStore.uiCheck?.latest_version }}</strong>
          <span v-if="updateStore.uiCheck?.tag_name" class="ml-2 font-mono text-[11px] text-[var(--text-muted)]">{{ updateStore.uiCheck.tag_name }}</span>
        </div>
        <DfButton
          v-if="remoteDl.state !== 'conflict' && remoteDl.state !== 'done'"
          size="xs"
          variant="primary"
          :loading="busy || updateStore.isUiBusy"
          @click="startRemoteDownload"
        >
          <CloudDownload class="h-3.5 w-3.5" />
          <span>{{ t('downloadAndHotUpdate') }}</span>
        </DfButton>
      </div>
      <div
        v-if="uiReleaseNotesHtml"
        class="df-prose text-xs rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 max-h-40 overflow-y-auto"
        v-html="uiReleaseNotesHtml"
      />
    </div>

    <!-- Live Remote UI Download Progress -->
    <div v-if="updateStore.isUiBusy" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-3 space-y-1.5 text-xs">
      <div class="flex items-center justify-between gap-2 text-[var(--accent-strong)] font-medium">
        <span>{{ remoteDl.state === 'verifying' ? t('updateVerifying') : t('updateDownloading') }}</span>
        <span class="font-mono tabular-nums">{{ updateStore.uiDownloadPercent }}%</span>
      </div>
      <div class="h-1.5 rounded-full bg-[var(--bg-surface-2)] overflow-hidden">
        <div class="h-full rounded-full bg-[var(--accent)] transition-all duration-300" :style="{ width: `${updateStore.uiDownloadPercent}%` }" />
      </div>
    </div>

    <!-- Staged Conflict Waiting for User Backup Confirmation -->
    <div
      v-else-if="remoteDl.state === 'conflict'"
      class="rounded-xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs"
    >
      <div class="space-y-1">
        <strong class="inline-flex items-center gap-1.5 text-[var(--warning)]">
          <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
          <span>{{ t('uiBundleConflictTitle') }}</span>
        </strong>
        <p class="text-[var(--text-secondary)]">{{ t('uiBundleConflictBody') }}</p>
        <div
          v-if="remoteDl.modification_report && ((remoteDl.modification_report.modified_files?.length || 0) + (remoteDl.modification_report.added_files?.length || 0) + (remoteDl.modification_report.removed_files?.length || 0)) > 0"
          class="flex flex-wrap gap-1 pt-1 font-mono text-[10.5px] text-[var(--text-secondary)]"
        >
          <span
            v-for="f in [...(remoteDl.modification_report.modified_files || []), ...(remoteDl.modification_report.added_files || []), ...(remoteDl.modification_report.removed_files || [])].slice(0, 6)"
            :key="f"
            class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-1)]/80"
          >
            {{ f }}
          </span>
        </div>
      </div>
      <DfButton size="xs" variant="primary" :loading="busy" @click="confirmStagedBackupApply">
        {{ t('applyBackupAndUpdate') }}
      </DfButton>
    </div>

    <!-- Remote Hot-Update Activated Successfully -->
    <div
      v-else-if="remoteDl.state === 'done'"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3.5 py-2.5 flex items-center justify-between gap-2 text-xs text-[var(--text-primary)]"
    >
      <span>{{ t('updateUiDoneReload') }}</span>
      <DfButton size="xs" variant="primary" @click="reloadPage">
        <RefreshCw class="h-3.5 w-3.5" />
        <span>{{ t('reloadNow') }}</span>
      </DfButton>
    </div>
    <p v-else-if="remoteDl.state === 'failed' && remoteDl.error" class="text-xs text-[var(--danger)]">{{ remoteDl.error }}</p>

    <!-- Local / AI Modification Detection Alert -->
    <div
      v-if="modCheck.dirty"
      class="rounded-xl border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] px-3.5 py-2.5 space-y-1.5 text-xs"
    >
      <div class="flex items-center gap-1.5 font-semibold text-[var(--warning)]">
        <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
        <span>{{ t('uiBundleDirtyBanner') }} ({{ dirtyFiles.length }})</span>
      </div>
      <div class="flex flex-wrap gap-1 font-mono text-[10.5px] text-[var(--text-secondary)]">
        <span v-for="f in dirtyFiles.slice(0, 6)" :key="f" class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-1)]/80">{{ f }}</span>
      </div>
    </div>
    <div v-else-if="statusData" class="flex items-center justify-between gap-2 text-xs text-[var(--text-secondary)]">
      <span class="inline-flex items-center gap-1.5 text-[var(--success)]">
        <CheckCircle2 class="h-3.5 w-3.5" />
        <span>{{ t('uiBundleCleanStatus') }}</span>
      </span>
      <DfButton size="xs" variant="ghost" @click="reloadPage">{{ t('refresh') }}</DfButton>
    </div>

    <!-- Installed & Backed-up Bundles -->
    <div v-if="bundles.length" class="space-y-1.5">
      <div
        v-for="b in bundles"
        :key="b.id"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-3 py-2 flex items-center justify-between gap-2 text-xs"
      >
        <div class="flex items-center gap-2 min-w-0">
          <strong class="text-[var(--text-primary)] truncate">{{ b.id }}</strong>
          <span class="font-mono text-[10.5px] text-[var(--text-muted)]">{{ b.version }}</span>
          <span
            v-if="b.active"
            class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] text-[10.5px] font-semibold"
          >
            {{ t('activeStatus') }}
          </span>
        </div>
        <DfButton v-if="!b.active" size="xs" variant="outline" :loading="busy" @click="activateBundle(b.id)">
          {{ t('apply') }}
        </DfButton>
      </div>
    </div>

    <!-- Discreet Frozen Legacy V2 Fallback Entry (Stage 2 Transition) -->
    <div class="pt-3 border-t border-[var(--border-subtle)]/70 flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--text-muted)]">
      <span class="leading-relaxed">{{ t('uiLegacyFallbackDesc') }}</span>
      <a
        href="/legacy/"
        class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--border-default)] transition-colors shrink-0"
      >
        <History class="h-3.5 w-3.5" />
        <span>{{ t('uiLegacyFallbackAction') }}</span>
      </a>
    </div>
  </section>
</template>
