import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { systemApi } from '@/api/endpoints'
import { isAndroidApkHost, triggerAndroidApkUpdate } from '@/lib/androidHostBridge'

export interface AppUpdateInfo {
  ok?: boolean
  current_version?: string
  update_available?: boolean
  channel?: string
  latest?: {
    version?: string
    tag_name?: string
    name?: string
    body?: string
    html_url?: string
  }
  latest_version?: string
  release_notes?: string
  release_url?: string
  releases_url?: string
  source_url?: string
  error?: string
}

export interface AppDownloadState {
  state?: 'idle' | 'downloading' | 'verifying' | 'staged' | 'applying' | 'restarting' | 'done' | 'failed' | 'rolled-back'
  version?: string
  kind?: 'source' | 'portable' | 'docker'
  downloaded_bytes?: number
  total_bytes?: number
  mirror_used?: string
  release_notes?: string
  error?: string
  current_version?: string
  restart_needed?: boolean
  self_update?: { supported?: boolean; mode?: 'source' | 'portable' | 'docker'; reason?: string; hint?: string }
  rollback?: { available?: boolean; target_version?: string }
}

export interface UiRemoteCheckInfo {
  ok?: boolean
  current_version?: string
  latest_version?: string
  tag_name?: string
  release_name?: string
  release_notes?: string
  release_url?: string
  asset_name?: string
  asset_size?: number
  update_available?: boolean
  no_release?: boolean
  has_local_modifications?: boolean
  error?: string
}

export interface UiRemoteDownloadState {
  state?: 'idle' | 'downloading' | 'verifying' | 'conflict' | 'done' | 'failed'
  version?: string
  downloaded_bytes?: number
  total_bytes?: number
  mirror_used?: string
  installed_id?: string
  backup_id?: string | null
  auto_applied?: boolean
  needs_conflict_confirm?: boolean
  modification_report?: { modified_files?: string[]; added_files?: string[]; removed_files?: string[] } | null
  error_code?: string | null
  error?: string
  last_auto_error?: string
}

const NOTIFIED_KEY = 'df_v3_update_notified_fingerprint'
const AUTO_UPDATE_KEY = 'df_v3_auto_update_enabled'
const APP_RELOAD_DELAY_SECONDS = 5

function readStoredAutoUpdate(): boolean {
  try {
    const raw = localStorage.getItem(AUTO_UPDATE_KEY)
    if (raw === '0' || raw === 'false') return false
  } catch { /* ignore */ }
  return true
}

function normalizeVersion(value?: string): string {
  return String(value || '').trim().replace(/^v/i, '')
}

// Stale terminal states from a previous version must not masquerade as a ready
// package after upgrading: 'done'/'staged' only apply to the version now
// running or the version currently offered by the update check.
export function displayedAppUpdateState(
  status: Pick<AppDownloadState, 'state' | 'version'> | null,
  options: { currentVersion?: string; latestVersion?: string; hasUpdate?: boolean } = {},
): AppDownloadState['state'] {
  const raw = (status?.state || 'idle') as NonNullable<AppDownloadState['state']>
  if (raw === 'idle' || ACTIVE_APP_STATES.has(String(raw))) return raw
  const statusVersion = normalizeVersion(status?.version)
  if (!statusVersion) return raw
  const current = normalizeVersion(options.currentVersion)
  if (current && statusVersion === current) return 'idle'
  if ((raw === 'staged' || raw === 'done') && !options.hasUpdate) return 'idle'
  const target = options.hasUpdate ? normalizeVersion(options.latestVersion) : ''
  if (target && statusVersion !== target) return 'idle'
  return raw
}
const ACTIVE_APP_STATES = new Set(['downloading', 'verifying', 'applying', 'restarting'])
const ACTIVE_UI_STATES = new Set(['downloading', 'verifying'])

export const useUpdateStore = defineStore('update', () => {
  const appCheck = ref<AppUpdateInfo | null>(null)
  const appStatus = ref<AppDownloadState | null>(null)
  const uiCheck = ref<UiRemoteCheckInfo | null>(null)
  const uiStatus = ref<Record<string, unknown> | null>(null)
  const reloadCountdown = ref<number | null>(null)

  const checkingApp = ref(false)
  const checkingUi = ref(false)
  const initialChecked = ref(false)
  const promptDismissed = ref(false)
  const bootActiveBundleId = ref<string | null>(null)
  const autoUpdateEnabled = ref<boolean>(readStoredAutoUpdate())
  let silentUiTriggerTag = ''
  let silentAppTriggerVersion = ''

  function setAutoUpdateEnabled(enabled: boolean) {
    autoUpdateEnabled.value = Boolean(enabled)
    try {
      localStorage.setItem(AUTO_UPDATE_KEY, autoUpdateEnabled.value ? '1' : '0')
    } catch { /* ignore */ }
  }

  let appPollTimer: ReturnType<typeof setTimeout> | null = null
  let uiPollTimer: ReturnType<typeof setTimeout> | null = null
  let reloadTimer: ReturnType<typeof setTimeout> | null = null
  let reloadAfterLauncherUpdate = false
  let uiPollErrors = 0
  let appCheckInFlight: Promise<AppUpdateInfo | null> | null = null
  let uiCheckInFlight: Promise<UiRemoteCheckInfo | null> | null = null

  const appLatestVersion = computed(() =>
    String(appCheck.value?.latest?.version || appCheck.value?.latest_version || ''),
  )
  const appReleaseNotes = computed(() =>
    String(appCheck.value?.latest?.body || appCheck.value?.release_notes || ''),
  )
  const hasAppUpdate = computed(() => Boolean(appCheck.value?.ok && appCheck.value.update_available))
  const hasUiUpdate = computed(() => Boolean(uiCheck.value?.ok && uiCheck.value.update_available))
  const hasAnyUpdate = computed(() => hasAppUpdate.value || hasUiUpdate.value)

  const uiRemoteDownload = computed<UiRemoteDownloadState>(() => {
    const raw = uiStatus.value?.remote_download
    return (raw && typeof raw === 'object' ? raw : { state: 'idle' }) as UiRemoteDownloadState
  })

  const currentActiveBundleId = computed(() => String(uiStatus.value?.active_id || ''))
  const currentActiveBundleVersion = computed(() => String(uiStatus.value?.active_version || uiRemoteDownload.value.version || ''))
  const uiHasLocalConflict = computed(() => Boolean(
    uiRemoteDownload.value.state === 'conflict' || uiCheck.value?.has_local_modifications,
  ))
  const uiAppliedNeedsReload = computed(() => Boolean(
    bootActiveBundleId.value
    && currentActiveBundleId.value
    && currentActiveBundleId.value !== bootActiveBundleId.value,
  ))

  const isAppBusy = computed(() => ACTIVE_APP_STATES.has(String(appStatus.value?.state || 'idle')))
  const isUiBusy = computed(() => ACTIVE_UI_STATES.has(String(uiRemoteDownload.value.state || 'idle')))

  const appDownloadPercent = computed(() => {
    const total = Number(appStatus.value?.total_bytes || 0)
    const done = Number(appStatus.value?.downloaded_bytes || 0)
    return total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0
  })

  const uiDownloadPercent = computed(() => {
    const total = Number(uiRemoteDownload.value.total_bytes || 0)
    const done = Number(uiRemoteDownload.value.downloaded_bytes || 0)
    return total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0
  })

  const canSilentAppDownload = computed(() => Boolean(
    autoUpdateEnabled.value
    && hasAppUpdate.value
    && !isAndroidApkHost()
    && appStatus.value?.self_update?.supported !== false
    && !uiHasLocalConflict.value,
  ))

  const availableFingerprint = computed(() => {
    const parts: string[] = []
    // When unified auto-update is on and local UI is clean, app updates download
    // silently in the background (then offer apply/restart via UpdateApplyConfirmModal)
    // instead of interrupting startup with a manual-download prompt.
    if (hasAppUpdate.value && appLatestVersion.value && !canSilentAppDownload.value) {
      parts.push(`app:${appLatestVersion.value}`)
    }
    // Clean UI updates are always silently downloaded & force-applied without prompting;
    // only prompt when local files fail signature check or a remote download hit conflict.
    if (uiHasLocalConflict.value && (hasUiUpdate.value || uiRemoteDownload.value.state === 'conflict')) {
      const ver = uiCheck.value?.latest_version || uiRemoteDownload.value.version || 'dirty'
      parts.push(`ui-conflict:${ver}`)
    }
    return parts.join('|')
  })

  const shouldShowPrompt = computed(() => {
    if (promptDismissed.value || !availableFingerprint.value) return false
    try {
      return localStorage.getItem(NOTIFIED_KEY) !== availableFingerprint.value
    } catch {
      return true
    }
  })

  function markPromptNotified() {
    promptDismissed.value = true
    try {
      if (availableFingerprint.value) localStorage.setItem(NOTIFIED_KEY, availableFingerprint.value)
    } catch { /* ignore */ }
  }

  function scheduleAppPoll() {
    if (appPollTimer) { clearTimeout(appPollTimer); appPollTimer = null }
    // During a portable/Docker switchover the old process and the launcher hand
    // off over a few seconds; keep polling through transient connection errors.
    if (isAppBusy.value) {
      appPollTimer = setTimeout(() => { void refreshAppStatus() }, 1200)
    }
  }

  function startReloadCountdown() {
    if (reloadTimer || typeof window === 'undefined') return
    reloadCountdown.value = APP_RELOAD_DELAY_SECONDS
    const tick = () => {
      const remaining = reloadCountdown.value
      if (remaining === null) return
      if (remaining <= 1) {
        reloadCountdown.value = 0
        reloadTimer = null
        window.location.reload()
        return
      }
      reloadCountdown.value = remaining - 1
      reloadTimer = setTimeout(tick, 1000)
    }
    reloadTimer = setTimeout(tick, 1000)
  }

  function observeLauncherUpdateCompletion() {
    if (!reloadAfterLauncherUpdate) return
    const state = appStatus.value?.state
    if (state === 'done') {
      reloadAfterLauncherUpdate = false
      startReloadCountdown()
    } else if (state === 'failed' || state === 'rolled-back') {
      reloadAfterLauncherUpdate = false
    }
  }

  function scheduleUiPoll() {
    if (uiPollTimer) { clearTimeout(uiPollTimer); uiPollTimer = null }
    if (isUiBusy.value && uiPollErrors < 5) {
      uiPollTimer = setTimeout(() => { void refreshUiStatus() }, 1000)
    }
  }

  async function refreshAppStatus() {
    const wasBusy = isAppBusy.value
    try {
      appStatus.value = await systemApi.updateStatus() as AppDownloadState
      observeLauncherUpdateCompletion()
      if (wasBusy && !isAppBusy.value && appStatus.value?.state === 'done') {
        void checkAppUpdate(true)
      }
    } catch {
      // Keep polling through transient connection errors while the app restarts.
    }
    scheduleAppPoll()
  }

  async function refreshUiStatus() {
    const wasBusy = isUiBusy.value
    try {
      uiStatus.value = await systemApi.uiBundleStatus()
      const activeId = String(uiStatus.value?.active_id || '')
      if (bootActiveBundleId.value === null && activeId) {
        bootActiveBundleId.value = activeId
      }
      uiPollErrors = 0
      if (wasBusy && !isUiBusy.value && uiRemoteDownload.value.state === 'done') {
        void checkUiUpdate()
      }
    } catch {
      uiPollErrors += 1
    }
    scheduleUiPoll()
  }

  async function checkAppUpdate(force = false, options?: { autoDownloadIfClean?: boolean }) {
    if (appCheckInFlight && !force) return appCheckInFlight
    const autoDownloadIfClean = options?.autoDownloadIfClean ?? autoUpdateEnabled.value
    checkingApp.value = true
    const req = (async () => {
      try {
        appCheck.value = await systemApi.updateCheck(force) as AppUpdateInfo
        await refreshAppStatus()
        const targetVer = normalizeVersion(appLatestVersion.value)
        const state = displayedAppUpdateState(appStatus.value, {
          currentVersion: appCheck.value?.current_version || appStatus.value?.current_version || '',
          latestVersion: appLatestVersion.value,
          hasUpdate: hasAppUpdate.value,
        })
        if (
          autoDownloadIfClean
          && hasAppUpdate.value
          && !isAndroidApkHost()
          && targetVer
          && appStatus.value?.self_update?.supported !== false
          && !uiHasLocalConflict.value
          && !isAppBusy.value
          && state !== 'staged'
          && state !== 'done'
          && state !== 'failed'
          && silentAppTriggerVersion !== targetVer
        ) {
          silentAppTriggerVersion = targetVer
          try {
            await startAppDownload()
          } catch {
            // Keep silent background app download resilient to transient network errors
          }
        }
        return appCheck.value
      } finally {
        checkingApp.value = false
        appCheckInFlight = null
      }
    })()
    appCheckInFlight = req
    return req
  }

  async function checkUiUpdate(options?: { autoApplyIfClean?: boolean }) {
    if (uiCheckInFlight) return uiCheckInFlight
    const autoApplyIfClean = options?.autoApplyIfClean ?? true
    checkingUi.value = true
    const req = (async () => {
      try {
        uiCheck.value = await systemApi.uiBundleCheck() as UiRemoteCheckInfo
        await refreshUiStatus()
        const tag = String(uiCheck.value?.tag_name || uiCheck.value?.latest_version || '')
        if (
          autoApplyIfClean
          && hasUiUpdate.value
          && !uiCheck.value?.has_local_modifications
          && !isUiBusy.value
          && uiRemoteDownload.value.state !== 'conflict'
          && tag
          && silentUiTriggerTag !== tag
        ) {
          silentUiTriggerTag = tag
          try {
            await startUiDownload('prompt', true)
          } catch {
            // Keep silent background UI hot-update resilient to transient network errors
          }
        }
        return uiCheck.value
      } finally {
        checkingUi.value = false
        uiCheckInFlight = null
      }
    })()
    uiCheckInFlight = req
    return req
  }

  async function checkAllOnce() {
    if (initialChecked.value) return
    initialChecked.value = true
    // Check UI bundle status first so app silent-download knows whether local UI has edits.
    await Promise.race([
      (async () => {
        await checkUiUpdate().catch(() => null)
        await checkAppUpdate(false).catch(() => null)
      })(),
      new Promise(resolve => setTimeout(resolve, 6000)),
    ])
  }

  async function startAppDownload(explicitKind?: 'source' | 'portable' | 'docker') {
    if (isAndroidApkHost()) {
      const hostRes = await triggerAndroidApkUpdate()
      if (!hostRes.ok) {
        return { ok: false, error: hostRes.error || 'Android host update failed' }
      }
      return { ok: true, managed_by_host: true }
    }
    if (isAppBusy.value) return { ok: true, already_running: true }
    if (!appStatus.value) await refreshAppStatus()
    const supported = appStatus.value?.self_update
    const kind = explicitKind || (supported?.supported && supported.mode ? supported.mode : 'source')
    const res = await systemApi.updateDownload(kind)
    await refreshAppStatus()
    return res
  }

  async function startUiDownload(onConflict: 'prompt' | 'backup_and_replace' = 'prompt', silent = false) {
    if (isUiBusy.value) return { ok: true, already_running: true }
    const res = await systemApi.uiBundleDownload(onConflict, silent)
    await refreshUiStatus()
    return res
  }

  async function applyStagedUi(onConflict: 'backup_and_replace' | 'force' = 'backup_and_replace') {
    const res = await systemApi.uiBundleApplyStaged(onConflict)
    await refreshUiStatus()
    return res
  }

  function launcherManagedUpdate(): boolean {
    const kind = appStatus.value?.kind || appStatus.value?.self_update?.mode
    return kind === 'portable' || kind === 'docker'
  }

  async function applyAppUpdate() {
    const res = await systemApi.updateApply()
    if (!res || res.ok !== false) {
      reloadAfterLauncherUpdate = launcherManagedUpdate()
      await refreshAppStatus()
    }
    return res
  }

  async function rollbackAppUpdate() {
    const res = await systemApi.updateRollback()
    if (!res || res.ok !== false) {
      reloadAfterLauncherUpdate = true
      await refreshAppStatus()
    }
    return res
  }

  async function waitForApplicationRestart(previousBootId: string, timeoutMs = 90_000): Promise<boolean> {
    const deadline = Date.now() + timeoutMs
    while (Date.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, 800))
      try {
        const health = await systemApi.updateHealth()
        if (health.ok && health.boot_id && health.boot_id !== previousBootId) return true
      } catch {
        // The connection is expected to fail while the old process releases the port.
      }
    }
    return false
  }

  return {
    appCheck,
    appStatus,
    uiCheck,
    uiStatus,
    reloadCountdown,
    checkingApp,
    checkingUi,
    appLatestVersion,
    appReleaseNotes,
    hasAppUpdate,
    hasUiUpdate,
    hasAnyUpdate,
    uiRemoteDownload,
    currentActiveBundleId,
    currentActiveBundleVersion,
    uiHasLocalConflict,
    uiAppliedNeedsReload,
    isAppBusy,
    isUiBusy,
    appDownloadPercent,
    uiDownloadPercent,
    shouldShowPrompt,
    autoUpdateEnabled,
    setAutoUpdateEnabled,
    markPromptNotified,
    refreshAppStatus,
    refreshUiStatus,
    checkAppUpdate,
    checkUiUpdate,
    checkAllOnce,
    startAppDownload,
    startUiDownload,
    applyStagedUi,
    applyAppUpdate,
    rollbackAppUpdate,
    waitForApplicationRestart,
  }
})
