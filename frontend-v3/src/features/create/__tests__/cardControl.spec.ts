import { describe, expect, it } from 'vitest'
import {
  cardControlAt,
  cardControlModesAt,
  cardControlPayload,
  cycleCardControl,
  defaultCardControl,
  normalizeCardControl,
  removeCardControl,
  syncCardControls,
} from '../cardControl'

describe('features/create/cardControl', () => {
  it('defaults slot 0 to human and additional slots to unclaimed', () => {
    expect(defaultCardControl(0)).toBe('human')
    expect(defaultCardControl(1)).toBe('unclaimed')
    expect(defaultCardControl(5)).toBe('unclaimed')
  })

  it('restricts slot 0 to human <-> ai and allows three states for other slots', () => {
    expect(cardControlModesAt(0)).toEqual(['human', 'ai'])
    expect(cardControlModesAt(1)).toEqual(['human', 'ai', 'unclaimed'])

    let controls = syncCardControls(2, [])
    expect(controls).toEqual(['human', 'unclaimed'])

    // Slot 0 cycles human -> ai -> human (never unclaimed)
    controls = cycleCardControl(controls, 0)
    expect(controls).toEqual(['ai', 'unclaimed'])
    controls = cycleCardControl(controls, 0)
    expect(controls).toEqual(['human', 'unclaimed'])

    // Slot 1 cycles unclaimed -> human -> ai -> unclaimed
    controls = cycleCardControl(controls, 1)
    expect(controls).toEqual(['human', 'human'])
    controls = cycleCardControl(controls, 1)
    expect(controls).toEqual(['human', 'ai'])
    controls = cycleCardControl(controls, 1)
    expect(controls).toEqual(['human', 'unclaimed'])
  })

  it('promotes new slot 0 when deleting slot 0 (converting unclaimed -> human)', () => {
    expect(removeCardControl(['human', 'unclaimed', 'ai'], 0)).toEqual(['human', 'ai'])
    expect(removeCardControl(['human', 'ai', 'unclaimed'], 0)).toEqual(['ai', 'unclaimed'])
    expect(removeCardControl(['human', 'ai', 'unclaimed'], 1)).toEqual(['human', 'unclaimed'])
  })

  it('normalizes invalid values safely and ignores out-of-bounds operations', () => {
    expect(normalizeCardControl('unclaimed', 0)).toBe('human')
    expect(normalizeCardControl('bogus', 1)).toBe('unclaimed')
    expect(cardControlAt(['human'], 3)).toBe('unclaimed')
    expect(cardControlPayload(3, ['ai'])).toEqual(['ai', 'unclaimed', 'unclaimed'])
    expect(cycleCardControl(['human'], 5)).toEqual(['human'])
    expect(removeCardControl(['human', 'ai'], -1)).toEqual(['human', 'ai'])
  })
})
