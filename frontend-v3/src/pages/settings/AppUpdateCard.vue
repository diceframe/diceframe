<script setup lang="ts">
import DfProgressBar from '@/components/ui/DfProgressBar.vue'
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { CheckCircle2, Download, ExternalLink, Power, RefreshCw, RotateCcw } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfMoreMenu from '@/components/ui/DfMoreMenu.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
import DfSelect from '@/components/ui/DfSelect.vue'
import { systemApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { isAndroidApkHost, restartAndroidHostApp } from '@/lib/androidHostBridge'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'
import { selectReleaseNotes } from '@/lib/releaseNotes'
import { useSettingsStore } from '@/stores/useSettingsStore'
import { useToastStore } from '@/stores/useToastStore'
import { displayedAppUpdateState, useUpdateStore } from '@/stores/useUpdateStore'

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const settingsStore = useSettingsStore()
const toast = useToastStore()
const updateStore = useUpdateStore()

const releaseNotesHtml = computed(() =>
  renderMarkdown(selectReleaseNotes(updateStore.appReleaseNotes, locale.value).text, { images: false }),
)

const cardEl = ref<HTMLElement | null>(null)
const actionBusy = ref(false)
let autoDownloadHandled = false

const appState = computed(() => displayedAppUpdateState(updateStore.appStatus, {
  currentVersion: updateStore.appCheck?.current_version || updateStore.appStatus?.current_version || '',
  latestVersion: updateStore.appLatestVersion,
  hasUpdate: updateStore.hasAppUpdate,
}))
const canSelfUpdate = computed(() => updateStore.appStatus?.self_update?.supported !== false)
const selfUpdateHint = computed(() => String(updateStore.appStatus?.self_update?.hint || ''))
const isStaged = computed(() => appState.value === 'staged')
const isDone = computed(() => appState.value === 'done')
const isFailed = computed(() => appState.value === 'failed')
const releasePageUrl = computed(() => String(
  updateStore.appCheck?.release_url
  || updateStore.appCheck?.latest?.html_url
  || updateStore.appCheck?.releases_url
  || updateStore.appCheck?.source_url
  || '',
))

const moreItems = computed<DfMoreMenuItem[]>(() => {
  const items: DfMoreMenuItem[] = [
    {
      id: 'auto-update-toggle',
      label: updateStore.autoUpdateEnabled ? t('autoUpdateDisableAction') : t('autoUpdateEnableAction'),
      icon: RefreshCw,
      disabled: actionBusy.value,
      onSelect: () => onAutoUpdateToggle(!updateStore.autoUpdateEnabled),
    },
  ]
  if (releasePageUrl.value) {
    items.push({ id: 'release', label: t('openReleasePage'), icon: ExternalLink, onSelect: openReleasePage })
  }
  if (updateStore.appStatus?.rollback?.available !== false) {
    items.push({
      id: 'rollback',
      label: t('rollbackAction'),
      icon: RotateCcw,
      disabled: actionBusy.value,
      busy: actionBusy.value,
      onSelect: () => applyAction('rollback'),
    })
  }
  items.push({
    id: 'restart',
    label: t('restartProgram'),
    icon: Power,
    danger: true,
    dividerBefore: true,
    disabled: actionBusy.value,
    busy: actionBusy.value,
    onSelect: restartApp,
  })
  return items
})

async function checkUpdates() {
  try {
    const res = await updateStore.checkAppUpdate(true)
    if (res && res.ok === false) toast.error(String(res.error || t('error')))
    else toast.success(t('checkUpdate'))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function onChannelChange(nextChannel: string) {
  settingsStore.config.update_channel = nextChannel
  try {
    await settingsStore.savePatch({ update_channel: nextChannel })
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function onAutoUpdateToggle(enabled: boolean) {
  const prev = !enabled
  settingsStore.config.auto_update_enabled = enabled
  updateStore.setAutoUpdateEnabled(enabled)
  try {
    await settingsStore.savePatch({ auto_update_enabled: enabled })
    toast.success(t('settingsSaved'))
    if (enabled) {
      void updateStore.checkAppUpdate(false, { autoDownloadIfClean: true })
    }
  } catch (err) {
    settingsStore.config.auto_update_enabled = prev
    updateStore.setAutoUpdateEnabled(prev)
    toast.error(errorMessage(err))
  }
}

async function startDownload() {
  actionBusy.value = true
  try {
    const res = await updateStore.startAppDownload()
    if (res && res.ok === false) toast.error(String(res.error || t('error')))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    actionBusy.value = false
  }
}

async function applyAction(kind: 'apply' | 'rollback') {
  if (kind === 'rollback') {
    const ok = await toast.confirm({ title: t('rollbackAction'), content: t('rollbackConfirmBody'), danger: true })
    if (!ok) return
  }
  actionBusy.value = true
  try {
    const res = kind === 'apply' ? await updateStore.applyAppUpdate() : await updateStore.rollbackAppUpdate()
    if (res && res.ok === false) toast.error(String(res.error || t('error')))
    else toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    actionBusy.value = false
  }
}

function openReleasePage() {
  const url = releasePageUrl.value
  if (!/^https?:\/\//i.test(url)) return
  window.open(url, '_blank', 'noopener,noreferrer')
}

async function restartApp() {
  if (isAndroidApkHost()) {
    actionBusy.value = true
    try {
      const res = await restartAndroidHostApp()
      if (!res.ok) toast.error(res.error || t('error'))
    } finally {
      actionBusy.value = false
    }
    return
  }
  const ok = await toast.confirm({ title: t('restartProgram'), content: t('restartProgramConfirm'), danger: true })
  if (!ok) return
  actionBusy.value = true
  try {
    const result = await systemApi.restart()
    toast.info(t('restartProgramStarted'))
    const ready = await updateStore.waitForApplicationRestart(String(result?.boot_id || ''))
    if (ready) {
      window.location.reload()
      return
    }
    toast.warning(t('restartProgramTimeout'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    actionBusy.value = false
  }
}

async function handleFocusAutoDownload() {
  if (String(route.query.focus || '') !== 'update' || autoDownloadHandled) return
  autoDownloadHandled = true
  cardEl.value?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  await updateStore.checkAppUpdate(false)
  if (updateStore.hasAppUpdate && canSelfUpdate.value && !updateStore.isAppBusy && appState.value !== 'staged') {
    await startDownload()
  }
  const nextQuery = { ...route.query }
  delete nextQuery.focus
  void router.replace({ query: nextQuery })
}

watch(
  () => settingsStore.config.auto_update_enabled,
  (val) => {
    if (typeof val === 'boolean') {
      updateStore.setAutoUpdateEnabled(val)
    }
  },
  { immediate: true },
)

onMounted(() => {
  void updateStore.refreshAppStatus()
  if (!updateStore.appCheck) void updateStore.checkAppUpdate(false)
  void handleFocusAutoDownload()
})

watch(() => route.query.focus, () => {
  if (String(route.query.focus || '') === 'update') {
    autoDownloadHandled = false
    void handleFocusAutoDownload()
  }
})
</script>

<template>
  <div ref="cardEl" class="px-4 py-3.5 space-y-3">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <strong class="block text-[13px] font-semibold">{{ t('versionUpdate') }}</strong>
        <small class="text-xs text-[var(--text-muted)] inline-flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
          <span>{{ updateStore.appCheck?.current_version || updateStore.appStatus?.current_version || t('clickCheckVersion') }}</span>
          <span v-if="updateStore.appLatestVersion && updateStore.hasAppUpdate" class="text-[var(--accent-strong)] font-semibold">
            → {{ updateStore.appLatestVersion }}
          </span>
          <span class="opacity-60">·</span>
          <span :title="t('autoUpdateHint')">
            {{ updateStore.autoUpdateEnabled ? t('autoUpdateStatusOn') : t('autoUpdateStatusOff') }}
          </span>
        </small>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <div class="w-28">
          <DfSelect :model-value="settingsStore.config.update_channel || 'stable'" size="xs" @update:model-value="onChannelChange(String($event))">
            <option value="stable">{{ t('updateChannelStable') }}</option>
            <option value="preview">{{ t('updateChannelPreview') }}</option>
          </DfSelect>
        </div>
        <DfButton size="xs" :loading="updateStore.checkingApp" @click="checkUpdates">{{ t('checkUpdate') }}</DfButton>
        <DfButton
          v-if="updateStore.hasAppUpdate && canSelfUpdate && !isStaged"
          size="xs"
          variant="primary"
          :loading="actionBusy || updateStore.isAppBusy"
          @click="startDownload"
        >
          <Download class="h-3.5 w-3.5" /><span>{{ t('download') }}</span>
        </DfButton>
        <DfButton
          v-if="isStaged"
          size="xs"
          variant="primary"
          :loading="actionBusy"
          @click="applyAction('apply')"
        >
          <CheckCircle2 class="h-3.5 w-3.5" /><span>{{ t('apply') }}</span>
        </DfButton>
        <DfMoreMenu :items="moreItems" :busy="actionBusy" width="w-52" />
      </div>
    </div>

    <!-- Live Download / Verify Progress -->
    <div v-if="updateStore.isAppBusy" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/45 p-3 space-y-1.5 text-xs">
      <div class="flex items-center justify-between gap-2 text-[var(--accent-strong)] font-medium">
        <span>{{ appState === 'verifying' ? t('updateVerifying') : t('updateDownloading') }}</span>
        <span v-if="updateStore.appStatus?.total_bytes" class="font-mono tabular-nums">{{ updateStore.appDownloadPercent }}%</span>
      </div>
      <DfProgressBar
        :label="appState === 'verifying' ? t('updateVerifying') : t('updateDownloading')"
        :percent="updateStore.appStatus?.total_bytes ? updateStore.appDownloadPercent : undefined"
      />
    </div>

    <div v-else-if="isStaged || isDone" class="rounded-xl border border-[color-mix(in_srgb,var(--success)_40%,transparent)] bg-[var(--success-soft)] px-3 py-2 text-xs text-[var(--success)]">
      {{ isDone && updateStore.appStatus?.restart_needed ? t('updateRestartNeeded') : t('updateStagedReady') }}
    </div>
    <p v-else-if="isFailed && updateStore.appStatus?.error" class="text-xs text-[var(--danger)]">{{ updateStore.appStatus.error }}</p>
    <p v-else-if="!canSelfUpdate && selfUpdateHint" class="text-xs text-[var(--text-muted)]">{{ selfUpdateHint }}</p>

    <div
      v-if="releaseNotesHtml"
      class="df-prose rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3.5 text-xs max-h-56 overflow-y-auto"
      v-html="releaseNotesHtml"
    />
  </div>
</template>
