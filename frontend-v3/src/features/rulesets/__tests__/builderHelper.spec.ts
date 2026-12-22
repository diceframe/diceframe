import { beforeEach, describe, expect, it, vi } from 'vitest'

const mockApi = vi.hoisted(() => vi.fn())

vi.mock('@/api/client', () => ({
  api: (...args: unknown[]) => mockApi(...args),
}))

import {
  characterBackstoryOf,
  finalizeAuthoritativeCharacter,
  withCanonicalBackstory,
  withRulesetBackstory,
  type RuleBuilderDiscovery,
} from '../builderHelper'

function discovery(overrides: Partial<RuleBuilderDiscovery> = {}): RuleBuilderDiscovery {
  return {
    supported: true,
    quickPresets: [{
      id: 'preset-1',
      name: 'Fighter',
      draft: { class_ref: 'class:fighter', species_ref: 'species:human', background_ref: 'background:soldier' },
    }],
    genericChoices: null,
    ...overrides,
  }
}

function canonicalCharacter(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    name: 'Aria',
    background: 'Soldier',
    ruleset_character: {
      build: { level: 1 },
      profile: { personality: 'Steady', backstory: 'Old story' },
      ...overrides,
    },
  }
}

describe('builderHelper background story', () => {
  beforeEach(() => {
    mockApi.mockReset()
  })

  it('reads canonical profile backstory for authoritative cards and ignores top-level background', () => {
    expect(characterBackstoryOf(canonicalCharacter())).toBe('Old story')
    expect(characterBackstoryOf({ background: 'Former journalist' })).toBe('Former journalist')
    expect(characterBackstoryOf({ ruleset_character: { profile: {} }, background: 'Soldier' })).toBe('')
    expect(characterBackstoryOf(null)).toBe('')
  })

  it('merges the story into canonical profile without overriding top-level background or mutating input', () => {
    const source = canonicalCharacter()
    const result = withCanonicalBackstory(source, '  New story  ')
    expect(result.background).toBe('Soldier')
    expect(result.ruleset_character).toEqual({
      build: { level: 1 },
      profile: { personality: 'Steady', backstory: 'New story' },
    })
    expect((source.ruleset_character as Record<string, unknown>).profile).toEqual({
      personality: 'Steady',
      backstory: 'Old story',
    })
  })

  it('falls back to top-level background only when no canonical character exists', () => {
    const legacy = withCanonicalBackstory({ background: 'Soldier', name: 'Aria' }, 'New story')
    expect(legacy).toEqual({ background: 'New story', name: 'Aria' })
    expect(withCanonicalBackstory({ ruleset_character: { profile: {} } }, '   ')).toEqual({
      ruleset_character: { profile: {} },
    })
  })

  it('replaces or clears canonical profile backstory without mutating the source', () => {
    const canonical = canonicalCharacter().ruleset_character as Record<string, unknown>
    expect(withRulesetBackstory(canonical, '  Edited story  ')).toEqual({
      build: { level: 1 },
      profile: { personality: 'Steady', backstory: 'Edited story' },
    })
    expect(withRulesetBackstory(canonical, '   ')).toEqual({
      build: { level: 1 },
      profile: { personality: 'Steady' },
    })
    expect(withRulesetBackstory({ build: { level: 1 }, profile: { backstory: 'Only story' } }, '')).toEqual({
      build: { level: 1 },
    })
    expect(withRulesetBackstory(null, 'Story')).toBeNull()
    expect((canonical.profile as Record<string, unknown>).backstory).toBe('Old story')
  })

  it('finalizes presets with the story only in canonical profile.backstory', async () => {
    mockApi.mockResolvedValue({
      ok: true,
      character: {
        name: 'Aria',
        background: 'Soldier',
        ruleset_character: canonicalCharacter().ruleset_character,
      },
    })

    const result = await finalizeAuthoritativeCharacter('ruleset:dnd2024', discovery(), {
      presetId: 'preset-1',
      name: '  Aria  ',
      background: '  Sailor turned adventurer  ',
      portrait: { url: '/api/portraits/aria.png' },
      language: 'zh-CN',
    })

    expect(mockApi).toHaveBeenCalledWith(
      '/rules/ruleset%3Adnd2024/builder/finalize?language=zh-CN',
      {
        method: 'POST',
        body: JSON.stringify({
          class_ref: 'class:fighter',
          species_ref: 'species:human',
          background_ref: 'background:soldier',
          name: 'Aria',
          character_name: 'Aria',
        }),
      },
    )
    expect(result).toMatchObject({
      character_name: 'Aria',
      background: 'Soldier',
      portrait: { url: '/api/portraits/aria.png' },
      ruleset_character: {
        profile: { personality: 'Steady', backstory: 'Sailor turned adventurer' },
      },
    })
  })

  it('returns null without requesting finalize for unsupported rules', async () => {
    const result = await finalizeAuthoritativeCharacter('ruleset:x', discovery({
      supported: false,
      quickPresets: [],
      genericChoices: null,
    }), { name: 'Aria', background: 'Story' })
    expect(result).toBeNull()
    expect(mockApi).not.toHaveBeenCalled()
  })
})
