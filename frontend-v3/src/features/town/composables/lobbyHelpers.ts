import type { TownSaveSummary, TownThemeSummary } from '../types'

export function isFeaturedLobbyTheme(theme: TownThemeSummary): boolean {
  return Boolean(theme.featured || theme.engineMode === 'hd21' || theme.engineMode === 'worldx21')
}

export function sortTownSavesByUpdated(saves: TownSaveSummary[]): TownSaveSummary[] {
  return [...saves].sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0))
}

export function lobbyThemeDisplayName(theme: TownThemeSummary, locale: string): string {
  return locale === 'en' ? theme.name_en || theme.name : theme.name
}

export type ParsedJoinCode =
  | { kind: 'empty' }
  | { kind: 'url'; worldId: string; share: string }
  | { kind: 'pair'; worldId: string; share: string }
  | { kind: 'invalid' }

export function parseJoinCodeInput(rawInput: string): ParsedJoinCode {
  const raw = rawInput.trim()
  if (!raw) return { kind: 'empty' }
  const urlMatch = raw.match(/\/town\/play\/([^/?#]+).*?[?&]share=([^&#]+)/)
  if (urlMatch) {
    return {
      kind: 'url',
      worldId: decodeURIComponent(urlMatch[1]),
      share: decodeURIComponent(urlMatch[2]),
    }
  }
  const [tid, sc] = raw.split(':')
  if (tid && sc) {
    return { kind: 'pair', worldId: tid.trim(), share: sc.trim() }
  }
  return { kind: 'invalid' }
}
