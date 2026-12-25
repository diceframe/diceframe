<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertTriangle, Download, Package, RefreshCw, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'
import { selectReleaseNotes } from '@/lib/releaseNotes'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { useUpdateStore } from '@/stores/useUpdateStore'

const props = withDefaults(defineProps<{ enabled?: boolean }>(), { enabled: true })
const emit = defineEmits<{ settled: [] }>()

const QUIET_ROUTES = new Set(['login', 'join', 'create', 'play', 'town-play'])
const SENSITIVE_RELOAD_ROUTES = new Set(['login', 'join', 'create', 'play', 'town-play', 'creator-studio', 'lorebook'])
const RELOADED_BUNDLE_KEY = 'df_v3_reloaded_bundle_id'

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const settingsStore = useSettingsStore()
const toast = useToastStore()
const updateStore = useUpdateStore()

const appNotesHtml = computed(() =>
  renderMarkdown(selectReleaseNotes(updateStore.appReleaseNotes, locale.value).text, { images: false }),
)
const uiNotesHtml = computed(() =>
  renderMarkdown(selectReleaseNotes(updateStore.uiCheck?.release_notes, locale.value).text, { images: false }),
)

let settled = false
let checkStarted = false
let reloadTimer: ReturnType<typeof setTimeout> | null = null
let notifiedDeferredBundleId = ''

const isQuietRoute = computed(() => QUIET_ROUTES.has(String(route.name || '')))
const modalOpen = computed(() => props.enabled && !isQuietRoute.value && updateStore.shouldShowPrompt)

function isUserActivelyEditing(): boolean {
  const el = document.activeElement
  if (!el) return false
  const tag = el.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || (el as HTMLElement).isContentEditable
}

function handleSilentUiReload() {
  if (!updateStore.uiAppliedNeedsReload) return
  const targetId = updateStore.currentActiveBundleId
  if (!targetId) return
  try {
    if (sessionStorage.getItem(RELOADED_BUNDLE_KEY) === targetId) return
  } catch { /* ignore */ }
  const version = updateStore.currentActiveBundleVersion || targetId
  const unsafe = SENSITIVE_RELOAD_ROUTES.has(String(route.name || '')) || isUserActivelyEditing()
  if (unsafe) {
    if (notifiedDeferredBundleId !== targetId) {
      notifiedDeferredBundleId = targetId
      toast.info(t('uiSilentUpdatedWaitReload', { version }))
    }
    return
  }
  if (reloadTimer) return
  toast.info(t('uiSilentUpdatingReload', { version }))
  reloadTimer = setTimeout(() => {
    reloadTimer = null
    try { sessionStorage.setItem(RELOADED_BUNDLE_KEY, targetId) } catch { /* ignore */ }
    window.location.reload()
  }, 1500)
}

function settleOnce() {
  if (settled) return
  settled = true
  emit('settled')
}

function dismiss() {
  updateStore.markPromptNotified()
  settleOnce()
}

function goUpdate(focus: 'update' | 'ui-update') {
  updateStore.markPromptNotified()
  settleOnce()
  void router.push({
    name: 'settings',
    query: { section: 'about', focus },
  })
}

async function triggerCheckIfReady() {
  if (!props.enabled) return
  if (isQuietRoute.value) {
    settleOnce()
    return
  }
  if (checkStarted) {
    if (!updateStore.shouldShowPrompt) settleOnce()
    return
  }
  checkStarted = true
  try {
    if (!settingsStore.loaded) {
      await settingsStore.load().catch(() => undefined)
    }
    if (typeof settingsStore.config.auto_update_enabled === 'boolean') {
      updateStore.setAutoUpdateEnabled(settingsStore.config.auto_update_enabled)
    }
    await updateStore.checkAllOnce()
  } catch {
    // Keep update check failures quiet on startup
  }
  if (!updateStore.shouldShowPrompt) {
    settleOnce()
  }
}

function reloadNow() {
  window.location.reload()
}

function enableAutoUpdateAndProceed() {
  updateStore.setAutoUpdateEnabled(true)
  settingsStore.config.auto_update_enabled = true
  void settingsStore.savePatch({ auto_update_enabled: true }).catch(() => undefined)
  updateStore.markPromptNotified()
  settleOnce()
  void updateStore.checkUiUpdate({ autoApplyIfClean: true })
  void updateStore.checkAppUpdate(false, { autoDownloadIfClean: true })
}

onMounted(() => {
  void triggerCheckIfReady()
  handleSilentUiReload()
})
watch(() => [props.enabled, route.name], () => {
  void triggerCheckIfReady()
  handleSilentUiReload()
})
watch(() => [updateStore.uiAppliedNeedsReload, updateStore.currentActiveBundleId], () => {
  handleSilentUiReload()
})
onBeforeUnmount(() => {
  if (reloadTimer) {
    clearTimeout(reloadTimer)
    reloadTimer = null
  }
})
</script>

<template>
  <DfModal :open="modalOpen" :title="t('updateDialogTitle')" width="680px" @close="dismiss">
    <div class="space-y-4 text-xs">
      <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('updateDialogSubtitle') }}</p>

      <!-- Track 1: Application Core Update -->
      <section v-if="updateStore.hasAppUpdate" class="space-y-3">
        <div class="flex items-start justify-between gap-3">
          <div class="flex min-w-0 items-start gap-3">
            <span class="grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-[var(--accent-border)]/50 bg-[var(--accent-soft)] text-[var(--accent-strong)]">
              <Sparkles class="h-4 w-4" />
            </span>
            <div class="min-w-0">
              <div class="text-[13px] font-semibold text-[var(--text-primary)]">{{ t('updateAppTrack') }}</div>
              <p class="mt-0.5 text-[11.5px] text-[var(--text-muted)] leading-relaxed">{{ t('updateAppRestartHint') }}</p>
            </div>
          </div>
          <span class="shrink-0 whitespace-nowrap rounded-full border border-[var(--accent-border)]/50 bg-[var(--accent-soft)] px-2.5 py-0.5 font-mono text-[11px] font-semibold text-[var(--accent-strong)]">
            v{{ updateStore.appCheck?.current_version }} → v{{ updateStore.appLatestVersion }}
          </span>
        </div>
        <div
          v-if="appNotesHtml"
          class="df-prose text-[13px] leading-relaxed rounded-xl bg-[var(--bg-surface-2)]/55 px-4 py-3.5 max-h-[min(48vh,420px)] overflow-y-auto"
          v-html="appNotesHtml"
        />
      </section>

      <!-- Track 2: Standalone Frontend UI Bundle Prompt -->
      <section
        v-if="updateStore.hasUiUpdate || (updateStore.uiHasLocalConflict && updateStore.uiRemoteDownload.state === 'conflict')"
        class="space-y-3"
        :class="updateStore.hasAppUpdate ? 'border-t border-[var(--border-subtle)] pt-4' : ''"
      >
        <div class="flex items-start justify-between gap-3">
          <div class="flex min-w-0 items-start gap-3">
            <span class="grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-[var(--border-subtle)] bg-[var(--info-soft)] text-[var(--info)]">
              <Package class="h-4 w-4" />
            </span>
            <div class="min-w-0">
              <div class="text-[13px] font-semibold text-[var(--text-primary)]">{{ t('updateUiTrack') }}</div>
              <p v-if="updateStore.uiHasLocalConflict" class="mt-0.5 text-[11.5px] text-[var(--text-muted)] leading-relaxed">{{ t('uiSilentPausedConflictHint') }}</p>
            </div>
          </div>
          <span class="shrink-0 whitespace-nowrap rounded-full border border-[var(--border-subtle)] bg-[var(--info-soft)] px-2.5 py-0.5 font-mono text-[11px] font-semibold text-[var(--info)]">
            v{{ updateStore.uiCheck?.current_version }} → v{{ updateStore.uiCheck?.latest_version || updateStore.uiRemoteDownload.version }}
          </span>
        </div>
        <div v-if="updateStore.uiHasLocalConflict" class="flex items-center gap-2 rounded-xl border border-[color-mix(in_srgb,var(--warning)_35%,transparent)] bg-[var(--warning-soft)]/65 px-3 py-2 text-[11px] text-[var(--warning)]">
          <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
          <span>{{ t('uiBundleDirtyBanner') }}</span>
        </div>
        <div
          v-if="uiNotesHtml"
          class="df-prose text-[13px] leading-relaxed rounded-xl bg-[var(--bg-surface-2)]/55 px-4 py-3.5 max-h-[min(38vh,320px)] overflow-y-auto"
          v-html="uiNotesHtml"
        />
      </section>

      <!-- UI Bundle Ready -->
      <div
        v-if="updateStore.uiRemoteDownload.state === 'done'"
        class="flex flex-wrap items-center justify-between gap-3"
        :class="(updateStore.hasAppUpdate || updateStore.hasUiUpdate) ? 'border-t border-[var(--border-subtle)] pt-4' : ''"
      >
        <div class="flex min-w-0 items-center gap-2.5">
          <span class="grid h-8 w-8 shrink-0 place-items-center rounded-xl bg-[var(--info-soft)] text-[var(--info)]">
            <Package class="h-3.5 w-3.5" />
          </span>
          <span class="text-xs text-[var(--text-primary)] leading-snug">{{ t('updateUiDoneReload') }}</span>
        </div>
        <DfButton size="xs" variant="outline" class="shrink-0" @click="reloadNow">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('reloadNow') }}</span>
        </DfButton>
      </div>
    </div>

    <template #footer>
      <DfButton size="sm" variant="ghost" @click="dismiss">{{ t('laterAction') }}</DfButton>
      <DfButton
        v-if="!updateStore.autoUpdateEnabled && !updateStore.uiHasLocalConflict"
        size="sm"
        variant="outline"
        @click="enableAutoUpdateAndProceed"
      >
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ t('autoUpdateEnableNow') }}</span>
      </DfButton>
      <DfButton
        v-if="updateStore.hasAppUpdate && updateStore.uiHasLocalConflict && (updateStore.hasUiUpdate || updateStore.uiRemoteDownload.state === 'conflict')"
        size="sm"
        variant="outline"
        @click="goUpdate('ui-update')"
      >
        <Package class="h-3.5 w-3.5" />
        <span>{{ t('applyBackupAndUpdate') }}</span>
      </DfButton>
      <DfButton
        size="sm"
        variant="primary"
        @click="goUpdate(updateStore.hasAppUpdate ? 'update' : 'ui-update')"
      >
        <Download class="h-3.5 w-3.5" />
        <span>{{ t('goToUpdate') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>
