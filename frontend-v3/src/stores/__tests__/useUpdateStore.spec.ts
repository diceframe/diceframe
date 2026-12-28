import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { resetAndroidHostBridgeForTests } from '@/lib/androidHostBridge'
import { displayedAppUpdateState, useUpdateStore } from '../useUpdateStore'

const mocks = vi.hoisted(() => ({
  uiBundleCheck: vi.fn(),
  uiBundleStatus: vi.fn(),
  uiBundleDownload: vi.fn(),
  uiBundleApplyStaged: vi.fn(),
  updateCheck: vi.fn(),
  updateStatus: vi.fn(),
  updateDownload: vi.fn(),
  updateApply: vi.fn(),
  updateRollback: vi.fn(),
  updateHealth: vi.fn(),
}))

vi.mock('@/api/endpoints', () => ({
  systemApi: {
    uiBundleCheck: mocks.uiBundleCheck,
    uiBundleStatus: mocks.uiBundleStatus,
    uiBundleDownload: mocks.uiBundleDownload,
    uiBundleApplyStaged: mocks.uiBundleApplyStaged,
    updateCheck: mocks.updateCheck,
    updateStatus: mocks.updateStatus,
    updateDownload: mocks.updateDownload,
    updateApply: mocks.updateApply,
    updateRollback: mocks.updateRollback,
    updateHealth: mocks.updateHealth,
  },
}))

describe('useUpdateStore silent UI hot-update', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    localStorage.clear()
    vi.clearAllMocks()
  })

  it('silently downloads clean UI updates without prompting and flags reload when active_id changes', async () => {
    mocks.uiBundleCheck.mockResolvedValue({
      ok: true,
      update_available: true,
      current_version: '3.0.0',
      latest_version: '3.2.0',
      tag_name: 'ui-v3.2.0',
      has_local_modifications: false,
    })
    mocks.uiBundleStatus
      .mockResolvedValueOnce({
        ok: true,
        active_id: 'builtin',
        active_version: '3.0.0',
        remote_download: { state: 'idle' },
      })
      .mockResolvedValueOnce({
        ok: true,
        active_id: 'ui-3.2.0',
        active_version: '3.2.0',
        remote_download: { state: 'done', installed_id: 'ui-3.2.0', auto_applied: true },
      })
    mocks.uiBundleDownload.mockResolvedValue({ ok: true })

    const store = useUpdateStore()
    await store.checkUiUpdate()

    expect(mocks.uiBundleDownload).toHaveBeenCalledWith('prompt', true)
    expect(store.shouldShowPrompt).toBe(false)
    expect(store.uiAppliedNeedsReload).toBe(true)
    expect(store.currentActiveBundleId).toBe('ui-3.2.0')
  })

  it('pauses silent update and prompts user when local UI signature is dirty', async () => {
    mocks.uiBundleCheck.mockResolvedValue({
      ok: true,
      update_available: true,
      current_version: '3.1.0',
      latest_version: '3.2.0',
      tag_name: 'ui-v3.2.0',
      has_local_modifications: true,
    })
    mocks.uiBundleStatus.mockResolvedValue({
      ok: true,
      active_id: 'ui-3.1.0',
      active_version: '3.1.0',
      remote_download: { state: 'conflict', version: '3.2.0', needs_conflict_confirm: true },
    })

    const store = useUpdateStore()
    await store.checkUiUpdate()

    expect(mocks.uiBundleDownload).not.toHaveBeenCalled()
    expect(store.uiHasLocalConflict).toBe(true)
    expect(store.shouldShowPrompt).toBe(true)
    expect(store.uiAppliedNeedsReload).toBe(false)
  })

  it('silently downloads core app updates when auto-update is enabled and local UI is clean', async () => {
    mocks.updateCheck.mockResolvedValue({
      ok: true,
      update_available: true,
      current_version: '5.0.0',
      latest_version: '5.1.0',
    })
    mocks.updateStatus.mockResolvedValue({
      state: 'idle',
      current_version: '5.0.0',
      self_update: { supported: true, mode: 'portable' },
    })
    mocks.updateDownload.mockResolvedValue({ ok: true })

    const store = useUpdateStore()
    store.setAutoUpdateEnabled(true)
    await store.checkAppUpdate(false)

    expect(mocks.updateDownload).toHaveBeenCalledWith('portable')
    expect(store.shouldShowPrompt).toBe(false)
  })

  it('prompts instead of silent download when auto-update is turned off', async () => {
    mocks.updateCheck.mockResolvedValue({
      ok: true,
      update_available: true,
      current_version: '5.0.0',
      latest_version: '5.1.0',
    })
    mocks.updateStatus.mockResolvedValue({
      state: 'idle',
      current_version: '5.0.0',
      self_update: { supported: true, mode: 'portable' },
    })

    const store = useUpdateStore()
    store.setAutoUpdateEnabled(false)
    await store.checkAppUpdate(false)

    expect(mocks.updateDownload).not.toHaveBeenCalled()
    expect(store.shouldShowPrompt).toBe(true)
  })
})

describe('useUpdateStore app update reload', () => {
  it('starts the reload countdown after a launcher-managed update reaches done', async () => {
    vi.useFakeTimers()
    try {
      mocks.updateApply.mockResolvedValue({ ok: true })
      mocks.updateCheck.mockResolvedValue({ ok: true, update_available: false, current_version: '5.0.0' })
      mocks.updateStatus
        .mockResolvedValueOnce({ state: 'staged', kind: 'portable', version: '5.0.0', current_version: '4.1.0' })
        .mockResolvedValueOnce({ state: 'restarting', kind: 'portable', version: '5.0.0', current_version: '4.1.0' })
        .mockResolvedValueOnce({ state: 'done', kind: 'portable', version: '5.0.0', current_version: '5.0.0' })
        .mockResolvedValue({ state: 'done', kind: 'portable', version: '5.0.0', current_version: '5.0.0' })

      const store = useUpdateStore()
      await store.refreshAppStatus()
      await store.applyAppUpdate()
      expect(store.appStatus?.state).toBe('restarting')
      await store.refreshAppStatus()
      expect(store.reloadCountdown).toBe(5)
    } finally {
      vi.clearAllTimers()
      vi.useRealTimers()
    }
  })

  it('delegates app download to native Android APK updater when window.__DF_ANDROID__ is present', async () => {
    const checkApkUpdate = vi.fn()
    const prevBridge = window.__DF_ANDROID__
    window.__DF_ANDROID__ = { checkApkUpdate }
    try {
      mocks.updateCheck.mockResolvedValue({
        ok: true,
        update_available: true,
        current_version: '5.0.8-android.17',
        latest_version: '5.0.8-android.18',
      })
      mocks.updateStatus.mockResolvedValue({
        state: 'idle',
        current_version: '5.0.8-android.17',
        self_update: { supported: true, mode: 'android-apk' },
      })

      const store = useUpdateStore()
      store.setAutoUpdateEnabled(true)
      await store.checkAppUpdate(false)

      // Never trigger silent desktop zip download or silent native prompt during background check
      expect(mocks.updateDownload).not.toHaveBeenCalled()
      expect(checkApkUpdate).not.toHaveBeenCalled()
      expect(store.shouldShowPrompt).toBe(true)

      // Explicit user action routes directly to Android native APK updater
      const res = await store.startAppDownload()
      expect(res).toEqual({ ok: true, managed_by_host: true })
      expect(checkApkUpdate).toHaveBeenCalledTimes(1)
      expect(mocks.updateDownload).not.toHaveBeenCalled()
    } finally {
      resetAndroidHostBridgeForTests()
      window.__DF_ANDROID__ = prevBridge
    }
  })

  it('delegates app download through Android M1 postMessage bridge and surfaces host errors', async () => {
    const listeners = new Set<(ev: { data: string }) => void>()
    const prevBridge = window.__DF_ANDROID__
    let failNext = false
    const postMessage = vi.fn((raw: string) => {
      const req = JSON.parse(raw) as { id: string; method: string }
      const reply = failNext
        ? { type: 'response', id: req.id, ok: false, error: 'Updater busy' }
        : { type: 'response', id: req.id, ok: true, data: { started: true } }
      for (const fn of [...listeners]) fn({ data: JSON.stringify(reply) })
    })
    window.__DF_ANDROID__ = {
      postMessage,
      addEventListener: (_type, fn) => listeners.add(fn),
      removeEventListener: (_type, fn) => listeners.delete(fn),
    }

    try {
      mocks.updateCheck.mockResolvedValue({
        ok: true,
        update_available: true,
        current_version: '5.0.8-android.17',
        latest_version: '5.0.8-android.19',
      })
      mocks.updateStatus.mockResolvedValue({
        state: 'idle',
        current_version: '5.0.8-android.17',
        self_update: { supported: true, mode: 'android-apk' },
      })

      const store = useUpdateStore()
      store.setAutoUpdateEnabled(true)
      await store.checkAppUpdate(false)

      expect(mocks.updateDownload).not.toHaveBeenCalled()
      expect(postMessage).not.toHaveBeenCalled()
      expect(store.shouldShowPrompt).toBe(true)

      const okRes = await store.startAppDownload()
      expect(okRes).toEqual({ ok: true, managed_by_host: true })
      expect(postMessage).toHaveBeenCalledTimes(1)
      expect(JSON.parse(postMessage.mock.calls[0]![0])).toMatchObject({ method: 'checkApkUpdate' })

      failNext = true
      const errRes = await store.startAppDownload()
      expect(errRes).toEqual({ ok: false, error: 'Updater busy' })
    } finally {
      resetAndroidHostBridgeForTests()
      window.__DF_ANDROID__ = prevBridge
    }
  })
})

describe('displayedAppUpdateState', () => {
  it('hides a stale done/staged status after upgrading to that version', () => {
    expect(displayedAppUpdateState(
      { state: 'done', version: '4.5.0-beta.1' },
      { currentVersion: '4.5.0-beta.1', latestVersion: '4.5.0-beta.1', hasUpdate: false },
    )).toBe('idle')
    expect(displayedAppUpdateState(
      { state: 'staged', version: '4.5.0-beta.1' },
      { currentVersion: '4.5.0-beta.1', latestVersion: '4.5.0-beta.1', hasUpdate: true },
    )).toBe('idle')
  })

  it('keeps staged while the offered update matches and hides stale versions', () => {
    expect(displayedAppUpdateState(
      { state: 'staged', version: '4.5.0' },
      { currentVersion: '4.1.0', latestVersion: 'v4.5.0', hasUpdate: true },
    )).toBe('staged')
    expect(displayedAppUpdateState(
      { state: 'done', version: '4.4.0' },
      { currentVersion: '4.1.0', latestVersion: '4.5.0', hasUpdate: true },
    )).toBe('idle')
    expect(displayedAppUpdateState(
      { state: 'downloading', version: '4.5.0' },
      { currentVersion: '4.1.0', latestVersion: '4.5.0', hasUpdate: true },
    )).toBe('downloading')
  })
})
