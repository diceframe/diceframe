import { describe, expect, it } from 'vitest'
import {
  aiSeatReasonKey,
  hasRoleplayVoice,
  parseAISeatResponse,
  speechModeChoices,
} from '../aiSeats'

function samplePayload() {
  return {
    ok: true,
    revision: 3,
    defaults: { provider_ref: null, model: null, style: 'character' },
    seats: {
      p1: {
        ready: true,
        reason: '',
        provider_ref: 'prov',
        provider_name: 'Provider',
        model: 'm1',
        style: 'bold',
        speech_mode: 'action_and_dialogue',
        custom_note: 'injured',
        settings: { provider_ref: null, model: null, style: 'bold' },
        inherits: false,
        generating: false,
        retry_reason: '',
        last_outcome: null,
        roleplay_profile: { speech_styles: ['terse'] },
      },
    },
    providers: [{ id: 'prov', name: 'Provider', models: ['m1'] }],
    styles: ['character', 'concise', 'cautious', 'bold', 'supportive', 'inquisitive', 'dramatic'],
    speech_modes: ['action_and_dialogue', 'action_only'],
  }
}

describe('AI seat response model', () => {
  it('parses a valid projection', () => {
    const parsed = parseAISeatResponse(samplePayload())
    expect(parsed.revision).toBe(3)
    expect(parsed.seats.p1?.style).toBe('bold')
    expect(speechModeChoices(parsed)).toEqual(['action_and_dialogue', 'action_only'])
    expect(hasRoleplayVoice(parsed.seats.p1?.roleplay_profile)).toBe(true)
  })

  it('rejects malformed projections', () => {
    expect(() => parseAISeatResponse({ ok: false })).toThrow()
    const bad = samplePayload()
    ;(bad as Record<string, unknown>).revision = '3'
    expect(() => parseAISeatResponse(bad)).toThrow()
    const badStyle = samplePayload()
    badStyle.seats.p1.style = 'chaotic'
    expect(() => parseAISeatResponse(badStyle)).toThrow()
  })

  it('maps only known reason codes and falls back for unknown ones', () => {
    expect(aiSeatReasonKey('provider_timeout')).toBe('aiSeat_provider_timeout')
    expect(aiSeatReasonKey('call_failed:boom')).toBe('aiSeat_call_failed')
    expect(aiSeatReasonKey('some_new_code')).toBe('aiSeat_unavailable')
    expect(hasRoleplayVoice(null)).toBe(false)
    expect(hasRoleplayVoice({ speech_styles: [''] })).toBe(false)
  })
})
