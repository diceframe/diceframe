import { describe, expect, it } from 'vitest'
import type { CharacterCard } from '@/api/types'
import type { PartyDraft } from '../CreatePartyStep.vue'
import type { RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { seatNeedsCardReview } from '../useCreateSeats'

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
