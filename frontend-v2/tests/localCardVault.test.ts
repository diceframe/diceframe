import { beforeEach, describe, expect, it, vi } from 'vitest'

const memStore = new Map<string, string>()
vi.stubGlobal('localStorage', {
  getItem: (key: string) => memStore.get(key) ?? null,
  setItem: (key: string, value: string) => { memStore.set(key, String(value)) },
  removeItem: (key: string) => { memStore.delete(key) },
  clear: () => { memStore.clear() },
})

import {
  deleteLocalCard,
  exportLocalCardJson,
  getStoredPlayerPassport,
  importLocalCardJson,
  listLocalCards,
  saveLocalCard,
  setStoredPlayerPassport,
} from '../src/utils/localCardVault'

describe('localCardVault', () => {
  beforeEach(() => {
    memStore.clear()
  })

  it('saves, updates, lists and deletes cards in the browser local vault', () => {
    const saved = saveLocalCard({ character_name: '林恩', race: '精灵', class: '游侠' })
    expect(saved.source).toBe('local_vault')
    expect(listLocalCards()).toHaveLength(1)

    saveLocalCard({ character_name: '林恩·进阶', race: '精灵', class: '游侠' }, saved.id)
    expect(listLocalCards()).toHaveLength(1)
    expect(listLocalCards()[0].character_name).toBe('林恩·进阶')

    deleteLocalCard(saved.id)
    expect(listLocalCards()).toHaveLength(0)
  })

  it('exports and imports character card JSON safely', () => {
    const json = exportLocalCardJson({ character_name: '米拉', background: '流浪诗人' })
    const imported = importLocalCardJson(json)
    expect(imported.character_name).toBe('米拉')
    expect(imported.background).toBe('流浪诗人')
    expect(() => importLocalCardJson('{}')).toThrow()
  })

  it('stores and clears player passport tokens', () => {
    expect(getStoredPlayerPassport()).toBeNull()
    setStoredPlayerPassport({
      token: 'dfp_1234567890abcdef1234567890abcdef',
      scope: 'passport:abc123',
      passport_id: 'abc123',
      label: 'Web Player',
    })
    expect(getStoredPlayerPassport()?.scope).toBe('passport:abc123')
    setStoredPlayerPassport(null)
    expect(getStoredPlayerPassport()).toBeNull()
  })
})
