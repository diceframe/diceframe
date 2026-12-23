import { describe, expect, it, vi } from 'vitest'

vi.mock('@/api/client', () => ({
  api: vi.fn(),
}))

import { buildJoinPlayerPayload, withJoinBackstory } from '../joinHelpers'
import type { CharacterFormDraft } from '@/components/character/CharacterSheetForm.vue'
import type { CharacterCard } from '@/api/types'

function draft(overrides: Partial<CharacterFormDraft> = {}): CharacterFormDraft {
  return {
    character_name: '  Aria  ',
    race: 'Human',
    class: 'Fighter',
    level: 1,
    hp: '',
    max_hp: '',
    background: '  New story  ',
    portrait: null,
    attributes: {},
    skills: [],
    ...overrides,
  }
}

function card(overrides: Record<string, unknown> = {}): CharacterCard {
  return {
    id: 'card-1',
    card_id: 'card-1',
    character_name: 'Aria',
    background: 'Soldier',
    ruleset_character: {
      rule_binding: { rule_id: 'dnd2024_srd' },
      build: { level: 1 },
      profile: { personality: 'Steady', backstory: 'Old story' },
    },
    ...overrides,
  } as unknown as CharacterCard
}

describe('features/player/joinHelpers backstory', () => {
  it('writes the edited join-sheet story into the matched canonical profile without mutating the card', () => {
    const matched = card()
    const payload = buildJoinPlayerPayload(draft(), {
      selectedCardId: 'card-1',
      matchedCard: matched,
      hasCompatibleAuth: true,
    })

    expect(payload.background).toBe('New story')
    expect(payload.character_name).toBe('Aria')
    expect((payload.ruleset_character as Record<string, unknown>).profile).toEqual({
      personality: 'Steady',
      backstory: 'New story',
    })
    expect((matched.ruleset_character as Record<string, unknown>).profile).toEqual({
      personality: 'Steady',
      backstory: 'Old story',
    })
  })

  it('clears the canonical backstory when the join-sheet story is emptied', () => {
    const payload = buildJoinPlayerPayload(draft({ background: '   ' }), {
      selectedCardId: 'card-1',
      matchedCard: card(),
      hasCompatibleAuth: true,
    })

    expect(payload.background).toBeUndefined()
    expect((payload.ruleset_character as Record<string, unknown>).profile).toEqual({ personality: 'Steady' })
  })

  it('keeps non-authoritative cards free of canonical data', () => {
    const legacy = card({
      background: 'Soldier',
      ruleset_character: undefined,
      profile: { personality: 'Quietly observant', bonds: 'Her sister' },
    })
    const payload = buildJoinPlayerPayload(draft({ background: 'Old-style story', character_name: 'Bob' }), {
      selectedCardId: 'card-1',
      matchedCard: legacy,
      hasCompatibleAuth: false,
    })

    expect(payload.background).toBe('Old-style story')
    expect('ruleset_character' in payload).toBe(false)
    expect(payload.profile).toEqual({
      pronouns: '',
      appearance: '',
      personality: 'Quietly observant',
      backstory: '',
      ideals: '',
      bonds: 'Her sister',
      flaws: '',
    })
  })

  it('applies post-builder sheet edits to a built authoritative character copy', () => {
    const built: Record<string, unknown> = {
      character_name: 'Aria',
      background: 'Soldier',
      ruleset_character: {
        rule_binding: { rule_id: 'dnd2024_srd' },
        profile: { personality: 'Steady', backstory: 'Builder story' },
      },
    }
    const merged = withJoinBackstory(built, '  Edited after builder  ')
    expect((merged.ruleset_character as Record<string, unknown>).profile).toEqual({
      personality: 'Steady',
      backstory: 'Edited after builder',
    })
    expect(merged.background).toBe('Soldier')
    expect((built.ruleset_character as Record<string, unknown>).profile).toEqual({
      personality: 'Steady',
      backstory: 'Builder story',
    })

    const plain = { background: 'Top level story' }
    expect(withJoinBackstory(plain, 'Ignored')).toEqual(plain)
  })
})
