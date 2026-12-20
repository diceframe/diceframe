import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  FLAG_STORAGE_KEY,
  flagEnvName,
  getFlagOverrides,
  isFlagEnabled,
  resetFlagOverrides,
  setFlagOverride,
} from '@/lib/flags'
import { WORKBENCH_FLAG, isCharacterWorkbenchEnabled } from '../flags'

describe('feature flags', () => {
  beforeEach(() => {
    localStorage.clear()
    resetFlagOverrides()
  })

  afterEach(() => {
    vi.unstubAllEnvs()
    localStorage.clear()
    resetFlagOverrides()
  })

  it('defaults every flag to off', () => {
    expect(isFlagEnabled(WORKBENCH_FLAG)).toBe(false)
    expect(isFlagEnabled('some_other_flag')).toBe(false)
    expect(isCharacterWorkbenchEnabled()).toBe(false)
  })

  it('derives env names and reads truthy/falsey env values', () => {
    expect(flagEnvName('character_workbench')).toBe('VITE_FLAG_CHARACTER_WORKBENCH')
    expect(flagEnvName('foo-bar baz')).toBe('VITE_FLAG_FOO_BAR_BAZ')
    expect(flagEnvName('__lead__')).toBe('VITE_FLAG_LEAD')

    vi.stubEnv('VITE_FLAG_CHARACTER_WORKBENCH', '1')
    expect(isCharacterWorkbenchEnabled()).toBe(true)
    vi.stubEnv('VITE_FLAG_CHARACTER_WORKBENCH', 'TRUE')
    expect(isFlagEnabled(WORKBENCH_FLAG)).toBe(true)
    vi.stubEnv('VITE_FLAG_CHARACTER_WORKBENCH', '0')
    expect(isFlagEnabled(WORKBENCH_FLAG)).toBe(false)
    vi.stubEnv('VITE_FLAG_CHARACTER_WORKBENCH', 'maybe')
    expect(isFlagEnabled(WORKBENCH_FLAG)).toBe(false)
  })

  it('lets a localStorage override win over env and default', () => {
    vi.stubEnv('VITE_FLAG_CHARACTER_WORKBENCH', '1')
    setFlagOverride(WORKBENCH_FLAG, false)
    expect(isFlagEnabled(WORKBENCH_FLAG)).toBe(false)
    expect(getFlagOverrides()).toEqual({ character_workbench: false })
    expect(JSON.parse(localStorage.getItem(FLAG_STORAGE_KEY) || '{}')).toEqual({ character_workbench: false })

    vi.unstubAllEnvs()
    setFlagOverride(WORKBENCH_FLAG, true)
    expect(isCharacterWorkbenchEnabled()).toBe(true)
  })

  it('removes an override with null and resets everything', () => {
    vi.stubEnv('VITE_FLAG_CHARACTER_WORKBENCH', '1')
    setFlagOverride(WORKBENCH_FLAG, false)
    setFlagOverride(WORKBENCH_FLAG, null)
    expect(getFlagOverrides()).toEqual({})
    expect(localStorage.getItem(FLAG_STORAGE_KEY)).toBeNull()
    expect(isFlagEnabled(WORKBENCH_FLAG)).toBe(true)

    setFlagOverride('other_flag', true)
    resetFlagOverrides()
    expect(getFlagOverrides()).toEqual({})
    expect(isFlagEnabled('other_flag')).toBe(false)
  })

  it('ignores corrupted override storage without throwing', () => {
    localStorage.setItem(FLAG_STORAGE_KEY, '{broken')
    expect(isFlagEnabled(WORKBENCH_FLAG)).toBe(false)
    localStorage.setItem(FLAG_STORAGE_KEY, '["not","an","object"]')
    expect(isFlagEnabled(WORKBENCH_FLAG)).toBe(false)
    localStorage.setItem(FLAG_STORAGE_KEY, '{"character_workbench":"yes","other":true}')
    expect(isFlagEnabled(WORKBENCH_FLAG)).toBe(false)
    expect(isFlagEnabled('other')).toBe(true)
    setFlagOverride(WORKBENCH_FLAG, true)
    expect(isCharacterWorkbenchEnabled()).toBe(true)
    expect(JSON.parse(localStorage.getItem(FLAG_STORAGE_KEY) || '{}')).toEqual({ character_workbench: true, other: true })
  })
})
