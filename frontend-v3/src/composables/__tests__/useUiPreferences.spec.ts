import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  badgeStyleToIconStyle,
  iconStyleToBadgeStyle,
  pushUiPreferences,
  resetUiPreferencesForTest,
  sanitizeUiPreferencesPatch,
  syncUiPreferencesFromServer,
  useUiPreferences,
} from '../useUiPreferences'
import { setEffects, setIconStyle, setOrnaments, useThemeState } from '@/lib/theme'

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
    setIconStyle('etched', { silent: true })
  })

  it('maps iconStyle <-> badge_style and sanitizes patch bounds', () => {
    expect(iconStyleToBadgeStyle('etched')).toBe('emblem')
    expect(iconStyleToBadgeStyle('painterly')).toBe('illustrated')
    expect(badgeStyleToIconStyle('emblem')).toBe('etched')
    expect(badgeStyleToIconStyle('illustrated')).toBe('painterly')
    expect(badgeStyleToIconStyle('unknown')).toBeNull()

    expect(sanitizeUiPreferencesPatch({
      dock_side: 'right',
      dock_width: 999,
      ornaments_enabled: false,
      motion_level: 'low',
      badge_style: 'illustrated',
      completed_tours: ['intro', 'intro', '  ', 'play'],
      setup_wizard_done_at: '2026-12-20T00:00:00Z',
    })).toEqual({
      dock_side: 'right',
      dock_width: 560,
      ornaments_enabled: false,
      motion_level: 'low',
      badge_style: 'illustrated',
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
        badge_style: 'illustrated',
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
    expect(theme.iconStyle.value).toBe('painterly')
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

    updateMock.mockClear()
    setIconStyle('painterly')
    await Promise.resolve()
    expect(updateMock).toHaveBeenCalledWith({ badge_style: 'illustrated' })

    updateMock.mockRejectedValueOnce(new Error('403 forbidden'))
    const ok = await pushUiPreferences({ dock_side: 'right' }, { get: getMock, update: updateMock })
    expect(ok).toBe(false)
  })
})
