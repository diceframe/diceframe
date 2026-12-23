import { describe, expect, it } from 'vitest'
import {
  isFeaturedLobbyTheme,
  lobbyThemeDisplayName,
  parseJoinCodeInput,
  sortTownSavesByUpdated,
} from '../composables/lobbyHelpers'
import type { TownSaveSummary, TownThemeSummary } from '../types'

function theme(partial: Partial<TownThemeSummary>): TownThemeSummary {
  return {
    id: 'qingyun',
    name: '青云镇',
    name_en: 'Qingyun',
    ...partial,
  } as TownThemeSummary
}

function save(id: string, updatedAt: number, themeId = 'qingyun'): TownSaveSummary {
  return { id, themeId, updatedAt } as TownSaveSummary
}

describe('lobby helpers', () => {
  it('filters featured lobby themes by flag or hd2d engine mode', () => {
    expect(isFeaturedLobbyTheme(theme({ featured: true }))).toBe(true)
    expect(isFeaturedLobbyTheme(theme({ engineMode: 'hd21' }))).toBe(true)
    expect(isFeaturedLobbyTheme(theme({ engineMode: 'worldx21' }))).toBe(true)
    expect(isFeaturedLobbyTheme(theme({ engineMode: 'classic' }))).toBe(false)
  })

  it('sorts saves by updatedAt descending without mutating input', () => {
    const input = [save('a', 10), save('b', 30), save('c', 0)]
    const sorted = sortTownSavesByUpdated(input)
    expect(sorted.map((s) => s.id)).toEqual(['b', 'a', 'c'])
    expect(input.map((s) => s.id)).toEqual(['a', 'b', 'c'])
  })

  it('picks localized theme display names', () => {
    expect(lobbyThemeDisplayName(theme({}), 'en')).toBe('Qingyun')
    expect(lobbyThemeDisplayName(theme({ name_en: '' }), 'en')).toBe('青云镇')
    expect(lobbyThemeDisplayName(theme({}), 'zh-CN')).toBe('青云镇')
  })

  it('parses join codes from share URLs and id:share pairs', () => {
    expect(parseJoinCodeInput('   ')).toEqual({ kind: 'empty' })
    expect(parseJoinCodeInput('town-1:abc123')).toEqual({
      kind: 'pair',
      worldId: 'town-1',
      share: 'abc123',
    })
    expect(parseJoinCodeInput('https://host/#/town/play/town%201?share=s%2B1')).toEqual({
      kind: 'url',
      worldId: 'town 1',
      share: 's+1',
    })
    expect(parseJoinCodeInput('no-separator')).toEqual({ kind: 'invalid' })
    expect(parseJoinCodeInput('town-1:')).toEqual({ kind: 'invalid' })
  })
})
