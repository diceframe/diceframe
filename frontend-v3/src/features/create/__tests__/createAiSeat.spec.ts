import { describe, expect, it } from 'vitest'
import { attachAiSeatSettings, normalizeCreateAiSeatDraft } from '../createAiSeat'

describe('createAiSeat helpers', () => {
  it('normalizes only non-empty override fields and trims custom notes', () => {
    expect(normalizeCreateAiSeatDraft({
      provider_ref: ' p1 ',
      model: ' chat-a ',
      style: 'bold',
      speech_mode: 'action_only',
      custom_note: '  keep the gate  ',
    })).toEqual({
      provider_ref: 'p1',
      model: 'chat-a',
      style: 'bold',
      speech_mode: 'action_only',
      custom_note: 'keep the gate',
    })
    expect(normalizeCreateAiSeatDraft({ provider_ref: '', model: ' ', custom_note: '   ' })).toBeUndefined()
  })

  it('attaches settings only to AI-controlled seats', () => {
    const ai = attachAiSeatSettings(
      { character_name: 'A' },
      { provider_ref: 'p1', model: 'chat-a' },
      'ai',
    )
    expect(ai).toEqual({
      character_name: 'A',
      ai_seat: { provider_ref: 'p1', model: 'chat-a' },
    })
    expect(attachAiSeatSettings(
      { character_name: 'H' },
      { provider_ref: 'p1', model: 'chat-a' },
      'human',
    )).toEqual({ character_name: 'H' })
  })
})
