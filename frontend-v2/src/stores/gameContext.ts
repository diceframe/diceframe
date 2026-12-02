import type { LocationQuery } from 'vue-router'

export const CURRENT_GAME_KEY = 'currentGame'
export const LEGACY_CURRENT_GAME_KEY = 'trpg_current_game'
export const LEGACY_CURRENT_GAME_NAME_KEY = 'trpg_current_game_name'
export const CURRENT_GAME_NAME_OWNER_KEY = 'trpg_current_game_name_key'

export function queryString(value: unknown): string {
  return Array.isArray(value) ? String(value[0] || '') : String(value || '')
}

export function gameFromQuery(query: LocationQuery): string {
  return queryString(query.game)
}

export function readCurrentGame(): string {
  return localStorage.getItem(CURRENT_GAME_KEY) || localStorage.getItem(LEGACY_CURRENT_GAME_KEY) || ''
}

export function readCurrentGameName(expectedGameKey?: string): string {
  const owner = localStorage.getItem(CURRENT_GAME_NAME_OWNER_KEY) || ''
  if (expectedGameKey && owner && owner !== expectedGameKey) return ''
  return localStorage.getItem(LEGACY_CURRENT_GAME_NAME_KEY) || ''
}

export function rememberCurrentGame(gameKey: string, worldName = '') {
  if (!gameKey) return
  const prevKey = readCurrentGame()
  localStorage.setItem(CURRENT_GAME_KEY, gameKey)
  localStorage.setItem(LEGACY_CURRENT_GAME_KEY, gameKey)
  if (worldName) {
    localStorage.setItem(LEGACY_CURRENT_GAME_NAME_KEY, worldName)
    localStorage.setItem(CURRENT_GAME_NAME_OWNER_KEY, gameKey)
  } else if (prevKey && prevKey !== gameKey) {
    localStorage.removeItem(LEGACY_CURRENT_GAME_NAME_KEY)
    localStorage.removeItem(CURRENT_GAME_NAME_OWNER_KEY)
  }
}

export function clearCurrentGame(gameKey?: string) {
  const current = readCurrentGame()
  if (gameKey && current && current !== gameKey) return
  localStorage.removeItem(CURRENT_GAME_KEY)
  localStorage.removeItem(LEGACY_CURRENT_GAME_KEY)
  localStorage.removeItem(LEGACY_CURRENT_GAME_NAME_KEY)
  localStorage.removeItem(CURRENT_GAME_NAME_OWNER_KEY)
}
