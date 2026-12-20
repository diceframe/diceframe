/**
 * Browser-local character card vault & account-free Player Passport store.
 *
 * Uses the same localStorage keys as frontend-v2 (`diceframe_local_card_vault_v1`,
 * `diceframe_player_passport_v1`) so players switching between v2 and v3 keep
 * their local vault and passport seamlessly, with read fallback from legacy v3 keys.
 */

import type { CharacterCard } from '@/api/types'
import { i18n } from '@/lib/i18n'

export const VAULT_STORAGE_KEY = 'diceframe_local_card_vault_v1'
export const PASSPORT_STORAGE_KEY = 'diceframe_player_passport_v1'
const LEGACY_V3_VAULT_KEY = 'df_v3_local_card_vault'
const LEGACY_V3_PASSPORT_KEY = 'df_v3_player_passport'
export const MAX_IMPORT_JSON_BYTES = 2 * 1024 * 1024

export interface LocalVaultCard extends CharacterCard {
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

function normalizeVaultEntry(raw: unknown): LocalVaultCard | null {
  if (!raw || typeof raw !== 'object') return null
  const item = raw as Record<string, unknown>
  if (typeof item.id !== 'string' || !item.id) return null
  const updatedAt = typeof item.updated_at === 'number'
    ? item.updated_at
    : Date.parse(String(item.updated_at || '')) || Date.now()
  return {
    ...(item as CharacterCard),
    id: item.id,
    character_name: String(item.character_name || ''),
    updated_at: updatedAt,
    source: 'local_vault',
  }
}

export function listLocalCards(): LocalVaultCard[] {
  const storage = safeStorage()
  if (!storage) return []
  try {
    const primary = storage.getItem(VAULT_STORAGE_KEY)
    const fallback = primary === null ? storage.getItem(LEGACY_V3_VAULT_KEY) : null
    const raw = JSON.parse(primary ?? fallback ?? '[]')
    if (!Array.isArray(raw)) return []
    return raw
      .map(normalizeVaultEntry)
      .filter((item): item is LocalVaultCard => item !== null)
      .sort((a, b) => Number(b.updated_at || 0) - Number(a.updated_at || 0))
  } catch {
    return []
  }
}

function newLocalCardId(): string {
  return `local_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`
}

function writeLocalCards(cards: LocalVaultCard[]): void {
  const storage = safeStorage()
  if (!storage) return
  try {
    storage.setItem(VAULT_STORAGE_KEY, JSON.stringify(cards))
  } catch {
    throw new Error(String(i18n.global.t('saveFailed')))
  }
}

export function saveLocalCard(card: CharacterCard, existingId = ''): LocalVaultCard {
  const cards = listLocalCards()
  const id = existingId || String((card as Record<string, unknown>).id || '') || newLocalCardId()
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

export function exportLocalCardJson(card: CharacterCard): string {
  return JSON.stringify(card, null, 2)
}

export function importLocalCardJson(rawJson: string): LocalVaultCard {
  if (rawJson.length > MAX_IMPORT_JSON_BYTES) {
    throw new Error(String(i18n.global.t('importFailed')))
  }
  const parsed = JSON.parse(rawJson) as unknown
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error(String(i18n.global.t('importFailed')))
  }
  const clean = { ...(parsed as Record<string, unknown>) }
  // Strip trusted server metadata & allocate a fresh local ID so imports never overwrite existing cards.
  delete clean.id
  delete clean.card_id
  delete clean.owner_scope
  delete clean.source_plugin
  delete clean.plugin_id
  delete clean.plugin_content_id
  const sheet = clean as CharacterCard
  if (!String(sheet.character_name || clean.name || '').trim()) {
    throw new Error(String(i18n.global.t('importFailed')))
  }
  if (!sheet.character_name && typeof clean.name === 'string') {
    sheet.character_name = String(clean.name)
  }
  return saveLocalCard(sheet, newLocalCardId())
}

export function getStoredPlayerPassport(): StoredPlayerPassport | null {
  const storage = safeStorage()
  if (!storage) return null
  try {
    const primary = storage.getItem(PASSPORT_STORAGE_KEY)
    const rawStr = primary ?? storage.getItem(LEGACY_V3_PASSPORT_KEY)
    const raw = JSON.parse(rawStr || 'null') as Record<string, unknown> | null
    if (raw && typeof raw === 'object' && typeof raw.token === 'string' && raw.token.startsWith('dfp_')) {
      return {
        token: raw.token,
        scope: String(raw.scope || (raw.passport_id ? `passport:${raw.passport_id}` : '')),
        passport_id: String(raw.passport_id || raw.id || ''),
        label: String(raw.label || raw.alias || ''),
      }
    }
  } catch {
    // ignore corrupted value
  }
  return null
}

export function setStoredPlayerPassport(passport: StoredPlayerPassport | null): void {
  const storage = safeStorage()
  if (!storage) return
  try {
    if (!passport) {
      storage.removeItem(PASSPORT_STORAGE_KEY)
      storage.removeItem(LEGACY_V3_PASSPORT_KEY)
    } else {
      storage.setItem(PASSPORT_STORAGE_KEY, JSON.stringify(passport))
    }
  } catch {
    throw new Error(String(i18n.global.t('saveFailed')))
  }
}
