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
import { planInputs } from '../workbench/draft'
import type { WorkbenchApi } from '../workbench/api'
import type { Evaluation, PlanRequest } from '../workbench/types.gen'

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

  function mockWorkbenchApi(
    character: Record<string, unknown>,
    readiness: Evaluation['readiness'] = 'ready',
  ) {
    const plan = vi.fn(async (req: PlanRequest) => ({
      plan_id: 'plan-1',
      rule_id: 'ruleset:dnd2024',
      mode: req.mode,
      target_level: req.target_level ?? 1,
      content_version: 'content-1',
      projection_revision: 'rev-1',
      inputs: { ...planInputs(req.draft) },
      requirements: [],
    }))
    const evaluate = vi.fn(async (req: { plan_id: string; draft_revision: number }) => ({
      rule_id: 'ruleset:dnd2024',
      plan_id: req.plan_id,
      draft_revision: req.draft_revision,
      content_version: 'content-1',
      projection_revision: 'rev-1',
      sheet: { sections: [] },
      readiness,
      ability_status: 'not_applicable',
    }))
    const commit = vi.fn(async (req: { plan_id: string; operation_id: string }) => ({
      mode: 'creation',
      plan_id: req.plan_id,
      operation_id: req.operation_id,
      content_version: 'content-1',
      projection_revision: 'rev-1',
      character,
      sheet: { sections: [] },
    }))
    return {
      plan,
      evaluate,
      commit,
      sheet: vi.fn(),
      roll: vi.fn(),
    } as unknown as WorkbenchApi & { plan: typeof plan; evaluate: typeof evaluate; commit: typeof commit }
  }

  it('finalizes presets through the workbench creation commit and keeps the story canonical only', async () => {
    const api = mockWorkbenchApi({
      name: 'Aria',
      background: 'Soldier',
      ruleset_character: canonicalCharacter().ruleset_character,
    })

    const result = await finalizeAuthoritativeCharacter('ruleset:dnd2024', discovery(), {
      presetId: 'preset-1',
      name: '  Aria  ',
      background: '  Sailor turned adventurer  ',
      portrait: { url: '/api/portraits/aria.png' },
      language: 'zh-CN',
      api,
    })

    expect(mockApi).not.toHaveBeenCalled()
    expect(api.plan).toHaveBeenCalledTimes(1)
    expect(api.plan.mock.calls[0]![0]).toMatchObject({
      mode: 'creation',
      target_level: 1,
      draft: {
        class_ref: 'class:fighter',
        species_ref: 'species:human',
        background_ref: 'background:soldier',
        name: 'Aria',
      },
    })
    expect(api.evaluate).toHaveBeenCalledTimes(1)
    expect(api.commit).toHaveBeenCalledTimes(1)
    expect(result).toMatchObject({
      character_name: 'Aria',
      background: 'Soldier',
      portrait: { url: '/api/portraits/aria.png' },
      ruleset_character: {
        profile: { personality: 'Steady', backstory: 'Sailor turned adventurer' },
      },
    })
  })

  it('returns null without committing when the creation evaluation is not ready', async () => {
    const api = mockWorkbenchApi({ name: 'Aria', ruleset_character: {} }, 'incomplete')
    const result = await finalizeAuthoritativeCharacter('ruleset:dnd2024', discovery(), {
      presetId: 'preset-1',
      name: 'Aria',
      api,
    })
    expect(result).toBeNull()
    expect(api.plan).toHaveBeenCalledTimes(1)
    expect(api.commit).not.toHaveBeenCalled()
    expect(mockApi).not.toHaveBeenCalled()
  })

  it('keeps the legacy finalize request for generic-choices rules without presets', async () => {
    mockApi.mockResolvedValue({
      ok: true,
      character: { name: 'Aria', background: 'Soldier' },
    })
    const result = await finalizeAuthoritativeCharacter('ruleset:legacy', discovery({
      quickPresets: [],
      genericChoices: {
        attributes: [{ key: 'STR', name: 'STR', options: [10, 12] }],
        attribute_total: 22,
        classes: [{ name: 'Fighter' }],
        class_levels_total: 1,
      },
    }), { name: 'Aria', background: 'Old story', language: 'en' })

    expect(mockApi).toHaveBeenCalledWith(
      '/rules/ruleset%3Alegacy/builder/finalize?language=en',
      expect.objectContaining({ method: 'POST' }),
    )
    expect(result).toMatchObject({ character_name: 'Aria', name: 'Aria', background: 'Old story' })
  })

  it('returns null without requesting finalize or a workbench plan for unsupported rules', async () => {
    const api = mockWorkbenchApi({})
    const result = await finalizeAuthoritativeCharacter('ruleset:x', discovery({
      supported: false,
      quickPresets: [],
      genericChoices: null,
    }), { name: 'Aria', background: 'Story', api })
    expect(result).toBeNull()
    expect(mockApi).not.toHaveBeenCalled()
    expect(api.plan).not.toHaveBeenCalled()
  })
})
