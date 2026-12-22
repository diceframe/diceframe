import { describe, expect, it } from 'vitest'
import {
  buildCanonicalBookBindings,
  buildCreateGamePayload,
  buildSeatPlayerPayload,
  hydrateSeatFromCard,
  type BuildCreatePayloadInput,
} from '../createDraftStorage'
import type { CharacterCard, LorebookCard } from '@/api/types'
import type { PartyDraft } from '@/pages/create/CreatePartyStep.vue'

function baseInput(overrides: Partial<BuildCreatePayloadInput> = {}): BuildCreatePayloadInput {
  return {
    launchMode: 'template',
    effectivePlayMode: 'free',
    effectiveSolo: false,
    nameTrim: 'Test Campaign',
    descTrim: 'A test world',
    selectedRuleId: 'dnd2024_srd',
    selectedWorldId: 'faerun',
    generatedWorldId: '',
    lorebookPolicy: 'world_default',
    bookBindings: [],
    adventureBinding: { adventure_id: '', adventure_source_kind: '', adventure_source_id: '' },
    moduleWorldApplies: false,
    moduleWorldId: '',
    recommendedWorldInstalled: false,
    recommendedWorldId: '',
    gameLanguage: 'zh-CN',
    difficulty: 'standard',
    narrativePerspective: 'immersive',
    storyMode: 'prose',
    supportsAdvancement: true,
    advancementMode: 'milestone',
    advancementAuthority: 'ai_gm',
    gmStyleFollowWorld: true,
    gmTone: '',
    gmVerbosity: 'normal',
    gmPace: 'normal',
    gmCustomInstructions: '',
    openRoom: false,
    roomPassword: '  pass12  ',
    mapBackground: { kind: 'auto' },
    players: [{ character_name: 'Hero', control: 'human' }],
    ...overrides,
  }
}

describe('features/create/buildCreateGamePayload', () => {
  it('preserves room password without trimming, supports openRoom empty string, and follows world gm_style', () => {
    const withPwd = buildCreateGamePayload(baseInput({ openRoom: false, roomPassword: '  secret  ' }))
    expect(withPwd.room_password).toBe('  secret  ')
    expect(withPwd.gm_style_override).toBeNull()

    const open = buildCreateGamePayload(baseInput({ openRoom: true, roomPassword: 'ignored' }))
    expect(open.room_password).toBe('')

    const autoPwd = buildCreateGamePayload(baseInput({ openRoom: false, roomPassword: '' }))
    expect(autoPwd.room_password).toBeNull()
  })

  it('submits adventure_binding with installed recommended world without falling into custom_world', () => {
    const payload = buildCreateGamePayload(baseInput({
      launchMode: 'adventure',
      effectivePlayMode: 'adventure',
      adventureBinding: {
        adventure_id: 'lost_mine',
        adventure_source_kind: 'plugin',
        adventure_source_id: 'mod_pack',
      },
      recommendedWorldInstalled: true,
      recommendedWorldId: 'sword_coast',
      moduleWorldApplies: false,
    }))
    expect(payload.adventure_id).toBe('lost_mine')
    expect(payload.adventure_source_kind).toBe('plugin')
    expect(payload.adventure_source_id).toBe('mod_pack')
    expect(payload.world_id).toBe('sword_coast')
    expect(payload.custom_world).toBeUndefined()
    expect(payload.book_bindings).toBeUndefined()
  })

  it('honors blank and partially excluded world_default lorebooks in adventure mode', () => {
    const blank = buildCreateGamePayload(baseInput({
      launchMode: 'adventure',
      effectivePlayMode: 'adventure',
      lorebookPolicy: 'blank',
      adventureBinding: {
        adventure_id: 'lost_mine',
        adventure_source_kind: 'plugin',
        adventure_source_id: 'mod_pack',
      },
      recommendedWorldInstalled: true,
      recommendedWorldId: 'sword_coast',
    }))
    expect(blank.world_id).toBe('sword_coast')
    expect(blank.blank_lorebook).toBe(true)
    expect(blank.create_lorebook).toBe(true)

    const books: LorebookCard[] = [
      { id: 'world:sc', name: 'Sword Coast', primary: true, ref: { source_kind: 'world', source_id: 'sword_coast', kind: 'lorebook', id: 'world:sc' } },
    ]
    const remaining = buildCanonicalBookBindings(['world:sc'], books, books)
    const partial = buildCreateGamePayload(baseInput({
      launchMode: 'adventure',
      effectivePlayMode: 'adventure',
      lorebookPolicy: 'world_default',
      hasExcludedDefaultLore: true,
      bookBindings: remaining,
      adventureBinding: {
        adventure_id: 'lost_mine',
        adventure_source_kind: 'plugin',
        adventure_source_id: 'mod_pack',
      },
      recommendedWorldInstalled: true,
      recommendedWorldId: 'sword_coast',
    }))
    expect(partial.book_bindings).toHaveLength(1)
  })

  it('preserves world_id returned from /generate-world in custom mode', () => {
    const payload = buildCreateGamePayload(baseInput({
      launchMode: 'custom',
      generatedWorldId: 'gen_world_42',
    }))
    expect(payload.world_id).toBe('gen_world_42')
    expect(payload.custom_world).toBeUndefined()
  })

  it('emits explicit remaining book_bindings when default world lorebooks are temporarily excluded', () => {
    const books: LorebookCard[] = [
      { id: 'world:arkham', name: 'Arkham', primary: true, ref: { source_kind: 'world', source_id: 'arkham', kind: 'lorebook', id: 'world:arkham' } },
      { id: 'user:extra', name: 'Extra', ref: { source_kind: 'user', source_id: 'user:extra', kind: 'lorebook', id: 'user:extra' } },
    ]
    const remainingBindings = buildCanonicalBookBindings(['world:arkham'], books, books)
    const excluded = buildCreateGamePayload(baseInput({
      launchMode: 'template',
      selectedWorldId: 'arkham',
      lorebookPolicy: 'world_default',
      hasExcludedDefaultLore: true,
      bookBindings: remainingBindings,
    }))
    expect(excluded.world_id).toBe('arkham')
    expect(excluded.book_bindings).toHaveLength(1)

    const untouched = buildCreateGamePayload(baseInput({
      launchMode: 'template',
      selectedWorldId: 'arkham',
      lorebookPolicy: 'world_default',
      hasExcludedDefaultLore: false,
      bookBindings: [],
    }))
    expect(untouched.book_bindings).toBeUndefined()
  })

  it('hydrates full character sheet fields from shared card and forwards them in player payload', () => {
    const seat: PartyDraft = { id: 'seat-1', character_name: '', race: '', class: '', background: '', control: 'human' }
    const card: CharacterCard = {
      id: 'card-1',
      card_id: 'card-1',
      character_name: 'Arthur',
      race: 'Human',
      class: 'Investigator',
      level: 3,
      hp: 14,
      max_hp: 16,
      background: 'Former journalist',
      portrait: { url: '/api/portraits/arthur.png' },
      attributes: { STR: 55, INT: 80, POW: 65 },
      skills: [{ name: 'Spot Hidden', value: 75 }],
    }
    hydrateSeatFromCard(seat, card, 'coc7e')
    expect(seat.character_name).toBe('Arthur')
    expect(seat.level).toBe(3)
    expect(seat.hp).toBe(14)
    expect(seat.max_hp).toBe(16)
    expect(seat.attributes?.INT).toBe(80)
    expect(seat.skills?.[0]?.name).toBe('Spot Hidden')

    const player = buildSeatPlayerPayload(seat, card, 'coc7e', 'human', 'Arthur')
    expect(player.hp).toBe(14)
    expect(player.max_hp).toBe(16)
    expect(player.level).toBe(3)
    expect(player.attributes).toEqual({ STR: 55, INT: 80, POW: 65 })
    expect(player.skills).toEqual([{ name: 'Spot Hidden', value: 75 }])
    expect(player.portrait).toEqual({ url: '/api/portraits/arthur.png' })
  })

  it('hydrates authoritative seat background from canonical profile.backstory instead of the legacy background name', () => {
    const seat: PartyDraft = { id: 'seat-2', character_name: '', race: '', class: '', background: '', control: 'human' }
    const card = {
      id: 'card-2',
      card_id: 'card-2',
      character_name: 'Aria',
      rule_id: 'dnd2024_srd',
      background: 'Soldier',
      ruleset_character: {
        build: { level: 1 },
        profile: { backstory: 'Raised by wolves' },
      },
    } as unknown as CharacterCard
    hydrateSeatFromCard(seat, card, 'dnd2024_srd')
    expect(seat.background).toBe('Raised by wolves')
    expect(seat.ruleset_character).toBeTruthy()
  })
})
