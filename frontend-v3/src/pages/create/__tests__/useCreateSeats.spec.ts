import { describe, expect, it, vi } from 'vitest'
import { ref, type Ref } from 'vue'
import type { CharacterCard } from '@/api/types'
import type { PartyDraft } from '../CreatePartyStep.vue'
import { finalizeAuthoritativeCharacter, type RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { seatNeedsCardReview, useCreateSeats } from '../useCreateSeats'
import type { CreateWizardState } from '../useCreateWizardState'

vi.mock('@/lib/i18n', () => ({ useAppLocale: () => ({ t: (key: string) => key }) }))
vi.mock('@/stores/useToastStore', () => ({ useToastStore: () => ({ error: vi.fn(), success: vi.fn() }) }))
vi.mock('@/features/rulesets/builderHelper', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/features/rulesets/builderHelper')>()
  return { ...actual, finalizeAuthoritativeCharacter: vi.fn() }
})

const supported: RuleBuilderDiscovery = { supported: true, quickPresets: [], genericChoices: null }
const unsupported: RuleBuilderDiscovery = { supported: false, quickPresets: [], genericChoices: null }

function seat(overrides: Partial<PartyDraft> = {}): PartyDraft {
  return { id: 'seat-1', character_name: '', race: '', class: '', background: '', control: 'human', ...overrides }
}

describe('seatNeedsCardReview', () => {
  it('skips seats without cards, with decisions, or with compatible canonical rules', () => {
    expect(seatNeedsCardReview(seat(), 'rule-a', [], supported)).toBe(false)
    expect(seatNeedsCardReview(seat({ card_id: 'c1', conversionDecision: 'keep' }), 'rule-a', [], supported)).toBe(false)
    expect(seatNeedsCardReview(
      seat({ card_id: 'c1', ruleset_character: { rule_binding: { rule_id: 'rule-a' } } }),
      'rule-a',
      [{ card_id: 'c1', name: 'Card', character_name: 'Card', rule_id: 'rule-b' } as CharacterCard],
      supported,
    )).toBe(false)
  })

  it('flags cards that belong to another rule or lack authoritative support', () => {
    const card = { card_id: 'c1', name: 'Card', character_name: 'Card', rule_id: 'rule-b' } as CharacterCard
    expect(seatNeedsCardReview(seat({ card_id: 'c1' }), 'rule-a', [card], unsupported)).toBe(true)

    const sameRuleCard = { card_id: 'c1', name: 'Card', character_name: 'Card', rule_id: 'rule-a' } as CharacterCard
    expect(seatNeedsCardReview(seat({ card_id: 'c1' }), 'rule-a', [sameRuleCard], unsupported)).toBe(false)
    expect(seatNeedsCardReview(seat({ card_id: 'c1' }), 'rule-a', [sameRuleCard], supported)).toBe(true)

    const boundCard = { card_id: 'c1', name: 'Card', character_name: 'Card', rule_id: 'rule-a', ruleset_character: { rule_binding: { rule_id: 'rule-a' } } } as CharacterCard
    expect(seatNeedsCardReview(seat({ card_id: 'c1' }), 'rule-a', [boundCard], supported)).toBe(false)
  })
})

function fakeState(overrides: Record<string, unknown> = {}): CreateWizardState {
  const store = new Map<string, Ref<unknown>>()
  for (const [key, val] of Object.entries(overrides)) store.set(key, ref(val))
  return new Proxy({} as CreateWizardState, {
    get(_target, key: string) {
      if (!store.has(key)) store.set(key, ref(''))
      return store.get(key)
    },
  })
}

describe('buildPlayersPayload', () => {
  it.each(['ai', 'human'] as const)('keeps the chosen seat control on the finalized preset path (%s)', async (control) => {
    vi.mocked(finalizeAuthoritativeCharacter).mockResolvedValue({
      character_name: 'Aria',
      ruleset_character: { rule_binding: { rule_id: 'rule-a' } },
    })
    const state = fakeState({
      selectedRuleId: 'rule-a',
      gameLanguage: 'zh-CN',
      cards: [],
      party: [{
        id: 'seat-1',
        character_name: 'Aria',
        race: '',
        class: '',
        background: '',
        control,
        preset_id: 'preset-1',
        ai_seat: control === 'ai' ? { style: 'bold' } : undefined,
      } satisfies PartyDraft],
    })
    const seats = useCreateSeats(state, { createGame: async () => {} })
    const disc: RuleBuilderDiscovery = {
      supported: true,
      quickPresets: [{ id: 'preset-1' } as unknown as RuleBuilderDiscovery['quickPresets'][number]],
      genericChoices: null,
    }
    const out = await seats.buildPlayersPayload(disc)
    expect(out).toHaveLength(1)
    expect(out![0]!.character_name).toBe('Aria')
    expect(out![0]!.control).toBe(control)
    if (control === 'ai') expect(out![0]!.ai_seat).toEqual({ style: 'bold' })
    else expect(out![0]!.ai_seat).toBeUndefined()
  })
})
