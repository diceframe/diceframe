import { describe, expect, it } from 'vitest'
import { formatRuntimeBytes } from '../settingsFormat'
import {
  filterVoiceChoicesForProvider,
  normalizeVoiceChoices,
  voiceChoiceLabel,
} from '../voiceChoices'

describe('formatRuntimeBytes', () => {
  it('formats bytes, kilobytes and megabytes like the runtime logs summary', () => {
    expect(formatRuntimeBytes()).toBe('0 B')
    expect(formatRuntimeBytes(512)).toBe('512 B')
    expect(formatRuntimeBytes(2048)).toBe('2.0 KB')
    expect(formatRuntimeBytes(1024 * 1024 * 3.25)).toBe('3.3 MB')
  })
})

describe('voice choices helpers', () => {
  it('normalizes raw voice payloads and drops empty ids', () => {
    const choices = normalizeVoiceChoices([
      { id: 'alloy', name: 'Alloy', engine: 'openai-compatible', description: '  warm  ' },
      { voice_id: 'zh-CN-XiaoxiaoNeural', label: 'Xiaoxiao', engine: ' edge-tts ' },
      { name: '' },
    ])
    expect(choices).toEqual([
      { id: 'alloy', name: 'Alloy', engine: 'openai-compatible', description: 'warm' },
      { id: 'zh-CN-XiaoxiaoNeural', name: 'Xiaoxiao', engine: 'edge-tts', description: '' },
    ])
  })

  it('filters by provider, falls back to all choices and defaults provider to browser', () => {
    const choices = [
      { id: 'browser-voice', name: 'Browser Voice', engine: '', description: '' },
      { id: 'edge-voice', name: 'Edge Voice', engine: 'edge-tts', description: '' },
      { id: 'openai-voice', name: 'OpenAI Voice', engine: 'openai-compatible', description: '' },
    ]
    expect(filterVoiceChoicesForProvider(choices, '').map(c => c.id)).toEqual(['browser-voice'])
    expect(filterVoiceChoicesForProvider(choices, 'edge-tts').map(c => c.id)).toEqual(['browser-voice', 'edge-voice'])
    expect(filterVoiceChoicesForProvider(choices, 'openai-compatible').map(c => c.id)).toEqual(['browser-voice', 'openai-voice'])
    const engineOnly = choices.filter(c => c.engine)
    expect(filterVoiceChoicesForProvider(engineOnly, 'missing').map(c => c.id)).toEqual(['edge-voice', 'openai-voice'])
  })

  it('builds the option label only when a distinct name exists', () => {
    expect(voiceChoiceLabel({ id: 'alloy', name: 'Alloy', engine: '', description: '' })).toBe('Alloy (alloy)')
    expect(voiceChoiceLabel({ id: 'alloy', name: 'alloy', engine: '', description: '' })).toBe('alloy')
    expect(voiceChoiceLabel({ id: 'alloy', name: '', engine: '', description: '' })).toBe('alloy')
  })
})
