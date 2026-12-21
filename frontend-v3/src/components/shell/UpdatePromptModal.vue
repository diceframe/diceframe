<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AlertTriangle, Download, Package, RefreshCw, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'
import { selectReleaseNotes } from '@/lib/releaseNotes'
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
  toast.success(t('uiSilentUpdatingReload', { version }))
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
  <DfModal :open="modalOpen" :title="t('updateDialogTitle')" width="560px" @close="dismiss">
    <div class="space-y-4 text-xs">
      <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('updateDialogSubtitle') }}</p>

      <!-- Track 1: Application Core Update -->
      <section
        v-if="updateStore.hasAppUpdate"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/70 p-4 space-y-2.5"
      >
        <div class="flex items-center justify-between gap-2">
          <div class="inline-flex items-center gap-2 font-semibold text-[var(--text-primary)]">
            <Sparkles class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('updateAppTrack') }}</span>
          </div>
          <span class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] font-mono text-[11px] font-semibold text-[var(--accent-strong)]">
            v{{ updateStore.appCheck?.current_version }} → v{{ updateStore.appLatestVersion }}
          </span>
        </div>
        <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('updateAppRestartHint') }}</p>
        <div
          v-if="appNotesHtml"
          class="df-prose text-xs rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 max-h-44 overflow-y-auto"
          v-html="appNotesHtml"
        />
      </section>

      <!-- Track 2: Standalone Frontend UI Bundle Conflict Prompt -->
      <section
        v-if="updateStore.uiHasLocalConflict && (updateStore.hasUiUpdate || updateStore.uiRemoteDownload.state === 'conflict')"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-4 space-y-2.5"
      >
        <div class="flex items-center justify-between gap-2">
          <div class="inline-flex items-center gap-2 font-semibold text-[var(--text-primary)]">
            <Package class="h-4 w-4 text-[var(--info)]" />
            <span>{{ t('updateUiTrack') }}</span>
          </div>
          <span class="px-2 py-0.5 rounded-full bg-[var(--info-soft)] font-mono text-[11px] font-semibold text-[var(--info)]">
            v{{ updateStore.uiCheck?.current_version }} → v{{ updateStore.uiCheck?.latest_version || updateStore.uiRemoteDownload.version }}
          </span>
        </div>
        <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('uiSilentPausedConflictHint') }}</p>
        <div
          class="rounded-lg border border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)] px-3 py-2 text-[11px] text-[var(--warning)] inline-flex items-center gap-1.5"
        >
          <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
          <span>{{ t('uiBundleDirtyBanner') }}</span>
        </div>
        <div
          v-if="uiNotesHtml"
          class="df-prose text-xs rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 max-h-40 overflow-y-auto"
          v-html="uiNotesHtml"
        />
      </section>

      <!-- UI Hot-Update Ready Banner -->
      <div
        v-if="updateStore.uiRemoteDownload.state === 'done'"
        class="rounded-xl border border-[color-mix(in_srgb,var(--success)_45%,transparent)] bg-[var(--success-soft)] px-3.5 py-2.5 flex items-center justify-between gap-2 text-[var(--success)]"
      >
        <span>{{ t('updateUiDoneReload') }}</span>
        <DfButton size="xs" variant="primary" @click="reloadNow">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('reloadNow') }}</span>
        </DfButton>
      </div>
    </div>

    <template #footer>
      <DfButton size="sm" variant="ghost" @click="dismiss">{{ t('laterAction') }}</DfButton>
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
