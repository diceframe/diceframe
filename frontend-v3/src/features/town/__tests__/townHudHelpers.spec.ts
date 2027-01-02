import { describe, expect, it } from 'vitest'
import {
  formatTownClock,
  formatTownLocation,
  minimapBackgroundUrl,
  orderedWardrobeList,
  townClockWeatherIcon,
} from '../composables/townHudHelpers'
import type { TownWardrobeItem } from '../types'

function wardrobeItem(id: string, worldId: string): TownWardrobeItem {
  return {
    id,
    worldId,
    label: id,
    roleTitle: id,
    spriteSheetUrl: `${id}.png`,
    portraitUrl: `${id}-portrait.png`,
  }
}

describe('town HUD helpers', () => {
  it('formats standard and ancient chinese clocks', () => {
    expect(formatTownClock(null)).toBe('08:00')
    expect(formatTownClock({ minutesOfDay: 8 * 60, timeFormat: 'modern' })).toBe('08:00')
    expect(formatTownClock({ minutesOfDay: 23 * 60 + 5, timeFormat: 'modern' })).toBe('23:05')
    expect(formatTownClock({ minutesOfDay: 0, timeFormat: 'ancient_chinese' })).toBe(
      '子时正 · 00:00',
    )
    expect(formatTownClock({ minutesOfDay: 7 * 60, timeFormat: 'ancient_chinese' })).toBe(
      '辰时初 · 07:00',
    )
  })

  it('derives the clock weather icon', () => {
    expect(townClockWeatherIcon(null)).toBe('sun')
    expect(townClockWeatherIcon({ weather: 'rainy', minutesOfDay: 12 * 60 })).toBe('rain')
    expect(townClockWeatherIcon({ weather: 'sunny', minutesOfDay: 12 * 60 })).toBe('sun')
    expect(townClockWeatherIcon({ weather: 'sunny', minutesOfDay: 23 * 60 })).toBe('moon')
    expect(townClockWeatherIcon({ weather: 'sunny', minutesOfDay: 2 * 60 })).toBe('moon')
  })

  it('resolves location names with theme and copy fallbacks', () => {
    const town = {
      locations: [{ id: 'square', name: 'Town Square' }],
      themeLabels: { landmarks: { dock: 'Docks' } },
    } as unknown as Parameters<typeof formatTownLocation>[0]
    expect(formatTownLocation(null, 'square', {})).toBe('square')
    expect(formatTownLocation(town, 'square', {})).toBe('Town Square')
    expect(formatTownLocation(town, 'dock', {})).toBe('Docks')
    expect(formatTownLocation(town, 'field', { field: 'Fields' })).toBe('Fields')
    expect(formatTownLocation(town, 'unknown', {})).toBe('unknown')
  })

  it('resolves the minimap background url', () => {
    expect(minimapBackgroundUrl(null, '')).toBe('')
    expect(minimapBackgroundUrl({ themeId: 'qingyun' }, '/hd2d.png')).toBe('/hd2d.png')
    expect(minimapBackgroundUrl({ mapUrl: '/api/town/custom-maps/a.png' }, '')).toBe(
      '/api/town/custom-maps/a.png',
    )
    expect(
      minimapBackgroundUrl({ thumbnailUrl: '/thumb.jpg', themeId: 'qingyun' }, ''),
    ).toBe('/thumb.jpg')
    expect(minimapBackgroundUrl({ themeId: 'qingyun' }, '')).toBe(
      '/shared-assets/town-assets/worlds/qingyun/thumbnail.jpg',
    )
  })

  it('orders matching-world wardrobe entries first without mutating input', () => {
    const list = [wardrobeItem('a', 'other'), wardrobeItem('b', 'qingyun')]
    const ordered = orderedWardrobeList(list, 'qingyun')
    expect(ordered.map((w) => w.id)).toEqual(['b', 'a'])
    expect(list.map((w) => w.id)).toEqual(['a', 'b'])
  })
})
