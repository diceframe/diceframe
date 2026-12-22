import { describe, expect, it } from 'vitest'
import { extractStoryRecapText } from '../storyRecap'

describe('storyRecap', () => {
  it('reads prose from the structured recap card returned by the backend', () => {
    expect(extractStoryRecapText({
      ok: true,
      recap: { id: 'recap-1', text: '  Recap prose  ', from_round: 1, to_round: 3 },
    })).toBe('Recap prose')
  })

  it('supports legacy string recap/text payloads and ignores empty values', () => {
    expect(extractStoryRecapText({ recap: 'Legacy recap' })).toBe('Legacy recap')
    expect(extractStoryRecapText({ text: 'Fallback text' })).toBe('Fallback text')
    expect(extractStoryRecapText({ recap: { text: '' }, text: 'Flat text' })).toBe('Flat text')
    expect(extractStoryRecapText({ recap: { id: 'recap-2' } })).toBe('')
    expect(extractStoryRecapText(null)).toBe('')
  })
})
