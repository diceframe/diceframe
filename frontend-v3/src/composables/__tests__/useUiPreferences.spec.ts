import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  hasCompletedTour,
  markTourCompleted,
  pushUiPreferences,
  resetUiPreferencesForTest,
  sanitizeUiPreferencesPatch,
  syncUiPreferencesFromServer,
  useUiPreferences,
} from '../useUiPreferences'
import type { UiPreferencesPayload } from '@/api/modules/system'
import { setEffects, setOrnaments, useThemeState } from '@/lib/theme'

describe('useUiPreferences', () => {
  const getMock = vi.fn()
  const updateMock = vi.fn()

  beforeEach(() => {
    getMock.mockReset()
    updateMock.mockReset()
    resetUiPreferencesForTest({
      get: getMock,
      update: updateMock,
    })
    setOrnaments(true, { silent: true })
    setEffects('full', { silent: true })
  })

  it('sanitizes patch bounds', () => {
    expect(sanitizeUiPreferencesPatch({
      dock_side: 'right',
      dock_width: 999,
      ornaments_enabled: false,
      motion_level: 'low',
      completed_tours: ['intro', 'intro', '  ', 'play'],
      setup_wizard_done_at: '2026-12-20T00:00:00Z',
    })).toEqual({
      dock_side: 'right',
      dock_width: 560,
      ornaments_enabled: false,
      motion_level: 'low',
      completed_tours: ['intro', 'play'],
      setup_wizard_done_at: '2026-12-20T00:00:00Z',
    })

    expect(sanitizeUiPreferencesPatch({ dock_width: 100 })).toEqual({ dock_width: 280 })
  })

  it('hydrates local theme state from server without echoing POST back', async () => {
    getMock.mockResolvedValue({
      ok: true,
      preferences: {
        dock_side: 'right',
        dock_width: 360,
        ornaments_enabled: false,
        motion_level: 'low',
        completed_tours: ['overview'],
        setup_wizard_done_at: '2026-12-20',
      },
    })

    const ok = await syncUiPreferencesFromServer({ get: getMock, update: updateMock })
    expect(ok).toBe(true)
    expect(updateMock).not.toHaveBeenCalled()

    const theme = useThemeState()
    expect(theme.ornaments.value).toBe(false)
    expect(theme.effects.value).toBe('low')
  })

  it('merges local tour completion with server preferences after startup sync', async () => {
    let resolveGet!: (value: { ok: true; preferences: UiPreferencesPayload }) => void
    getMock.mockImplementation(() => new Promise<{ ok: true; preferences: UiPreferencesPayload }>((resolve) => { resolveGet = resolve }))
    updateMock.mockImplementation(async (patch: Record<string, unknown>) => ({ ok: true, preferences: patch }))

    const pending = syncUiPreferencesFromServer({ get: getMock, update: updateMock })
    markTourCompleted('local-guide')
    expect(hasCompletedTour('local-guide')).toBe(true)
    resolveGet({ ok: true, preferences: { completed_tours: ['server-guide'] } })
    await pending
    await Promise.resolve()
    await Promise.resolve()

    expect(hasCompletedTour('server-guide')).toBe(true)
    expect(hasCompletedTour('local-guide')).toBe(true)
    expect(updateMock).toHaveBeenCalledWith({
      completed_tours: ['server-guide', 'local-guide'],
    })
  })

  it('pushes theme mutations to server and degrades gracefully on error', async () => {
    updateMock.mockResolvedValue({ ok: true, preferences: { ornaments_enabled: false } })
    useUiPreferences()

    setOrnaments(false)
    await Promise.resolve()
    expect(updateMock).toHaveBeenCalledWith({ ornaments_enabled: false })

    updateMock.mockClear()
    setEffects('low')
    await Promise.resolve()
    expect(updateMock).toHaveBeenCalledWith({ motion_level: 'low' })

    updateMock.mockRejectedValueOnce(new Error('403 forbidden'))
    const ok = await pushUiPreferences({ dock_side: 'right' }, { get: getMock, update: updateMock })
    expect(ok).toBe(false)
  })
})
