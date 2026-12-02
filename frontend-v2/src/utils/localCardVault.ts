/**
 * Browser-local character card vault (no account or server permission needed).
 *
 * Players can build, edit, import/export and bring characters from their own
 * browser into any table without opening up the host's server-wide library.
 */

import type { CharacterSheet } from '@/api/types'

const VAULT_STORAGE_KEY = 'diceframe_local_card_vault_v1'
const PASSPORT_STORAGE_KEY = 'diceframe_player_passport_v1'

export interface LocalVaultCard extends CharacterSheet {
  id: string
  updated_at: number
  source: 'local_vault'
}

export interface StoredPlayerPassport {
  token: string
  scope: string
  passport_id: string
  label: string
}

function safeStorage(): Storage | null {
  try {
    return typeof localStorage !== 'undefined' ? localStorage : null
  } catch {
    return null
  }
}

export function listLocalCards(): LocalVaultCard[] {
  const storage = safeStorage()
  if (!storage) return []
  try {
    const raw = JSON.parse(storage.getItem(VAULT_STORAGE_KEY) || '[]')
    if (!Array.isArray(raw)) return []
    return raw
      .filter((item): item is LocalVaultCard => Boolean(item) && typeof item === 'object' && typeof item.id === 'string')
      .sort((a, b) => Number(b.updated_at || 0) - Number(a.updated_at || 0))
  } catch {
    return []
  }
}

function writeLocalCards(cards: LocalVaultCard[]): void {
  const storage = safeStorage()
  if (!storage) return
  storage.setItem(VAULT_STORAGE_KEY, JSON.stringify(cards))
}

export function saveLocalCard(card: CharacterSheet, existingId = ''): LocalVaultCard {
  const cards = listLocalCards()
  const id = existingId || String((card as Record<string, unknown>).id || '') || `local_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`
  const entry: LocalVaultCard = {
    ...card,
    id,
    updated_at: Date.now(),
    source: 'local_vault',
  }
  const next = cards.filter(item => item.id !== id)
  next.unshift(entry)
  writeLocalCards(next)
  return entry
}

export function deleteLocalCard(cardId: string): void {
  writeLocalCards(listLocalCards().filter(item => item.id !== cardId))
}

export function exportLocalCardJson(card: CharacterSheet): string {
  return JSON.stringify(card, null, 2)
}

export function importLocalCardJson(rawJson: string): LocalVaultCard {
  const parsed = JSON.parse(rawJson)
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('Invalid character card JSON')
  }
  const sheet = parsed as CharacterSheet
  if (!String(sheet.character_name || (parsed as Record<string, unknown>).name || '').trim()) {
    throw new Error('Character card is missing a name')
  }
  if (!sheet.character_name && typeof (parsed as Record<string, unknown>).name === 'string') {
    sheet.character_name = String((parsed as Record<string, unknown>).name)
  }
  return saveLocalCard(sheet)
}

export function getStoredPlayerPassport(): StoredPlayerPassport | null {
  const storage = safeStorage()
  if (!storage) return null
  try {
    const raw = JSON.parse(storage.getItem(PASSPORT_STORAGE_KEY) || 'null')
    if (raw && typeof raw === 'object' && typeof raw.token === 'string' && raw.token.startsWith('dfp_')) {
      return raw as StoredPlayerPassport
    }
  } catch {
    // ignore corrupted value
  }
  return null
}

export function setStoredPlayerPassport(passport: StoredPlayerPassport | null): void {
  const storage = safeStorage()
  if (!storage) return
  if (!passport) storage.removeItem(PASSPORT_STORAGE_KEY)
  else storage.setItem(PASSPORT_STORAGE_KEY, JSON.stringify(passport))
}
