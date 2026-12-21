import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { displayedAppUpdateState, useUpdateStore } from '../useUpdateStore'

const mocks = vi.hoisted(() => ({
  uiBundleCheck: vi.fn(),
  uiBundleStatus: vi.fn(),
  uiBundleDownload: vi.fn(),
  uiBundleApplyStaged: vi.fn(),
  updateCheck: vi.fn(),
  updateStatus: vi.fn(),
}))

vi.mock('@/api/endpoints', () => ({
  systemApi: {
    uiBundleCheck: mocks.uiBundleCheck,
    uiBundleStatus: mocks.uiBundleStatus,
    uiBundleDownload: mocks.uiBundleDownload,
    uiBundleApplyStaged: mocks.uiBundleApplyStaged,
    updateCheck: mocks.updateCheck,
    updateStatus: mocks.updateStatus,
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
