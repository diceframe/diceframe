import { describe, expect, it } from 'vitest'
import {
  CLIENT_REF_PATTERN,
  COMPENDIUM_FORMAT,
  compendiumClientRef,
  compendiumSyncItem,
} from '../modules/contentSync'

describe('contentSync helpers', () => {
  it('derives valid client_ref slugs from file names', () => {
    expect(compendiumClientRef('My Compendium Pack!.jsonl')).toBe('My-Compendium-Pack')
    expect(CLIENT_REF_PATTERN.test(compendiumClientRef('My Compendium Pack!.jsonl'))).toBe(true)
    expect(compendiumClientRef('---.json')).toBe('pack')
    expect(CLIENT_REF_PATTERN.test('bad ref with spaces')).toBe(false)
  })

  it('constructs lorebook compendium sync items', () => {
    const item = compendiumSyncItem('dnd-spells', '{"name":"Fireball"}')
    expect(item).toEqual({
      client_ref: 'dnd-spells',
      kind: 'lorebook',
      format: COMPENDIUM_FORMAT,
      document: '{"name":"Fireball"}',
    })
  })
})
