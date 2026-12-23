import { describe, expect, it } from 'vitest'
import {
  buildCanonicalBookBindings,
  buildCreateGamePayload,
  buildSeatPlayerPayload,
  hydrateSeatFromCard,
  syncSeatBackstory,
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
      profile: { personality: 'Quietly observant', ideals: 'Truth first', backstory: 'Old story' },
    }
    hydrateSeatFromCard(seat, card, 'coc7e')
    expect(seat.character_name).toBe('Arthur')
    expect(seat.level).toBe(3)
    expect(seat.hp).toBe(14)
    expect(seat.max_hp).toBe(16)
    expect(seat.attributes?.INT).toBe(80)
    expect(seat.skills?.[0]?.name).toBe('Spot Hidden')
    expect(seat.profile).toEqual({
      pronouns: '',
      appearance: '',
      personality: 'Quietly observant',
      backstory: 'Old story',
      ideals: 'Truth first',
      bonds: '',
      flaws: '',
    })

    const player = buildSeatPlayerPayload(seat, card, 'coc7e', 'human', 'Arthur')
    expect(player.hp).toBe(14)
    expect(player.max_hp).toBe(16)
    expect(player.level).toBe(3)
    expect(player.attributes).toEqual({ STR: 55, INT: 80, POW: 65 })
    expect(player.skills).toEqual([{ name: 'Spot Hidden', value: 75 }])
    expect(player.portrait).toEqual({ url: '/api/portraits/arthur.png' })
    expect(player.profile).toEqual(seat.profile)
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
    expect(seat.profile).toBeUndefined()
  })

  it('syncs inline backstory edits into the authoritative seat canonical profile', () => {
    const seat: PartyDraft = {
      id: 'seat-3',
      character_name: 'Aria',
      race: 'Human',
      class: 'Fighter',
      background: 'Old story',
      control: 'human',
      ruleset_character: {
        build: { level: 1 },
        profile: { personality: 'Steady', backstory: 'Old story' },
      },
    }
    syncSeatBackstory(seat, 'dnd2024_srd', 'New story')
    expect(seat.background).toBe('New story')
    expect((seat.ruleset_character as Record<string, unknown>).profile).toEqual({
      personality: 'Steady',
      backstory: 'New story',
    })

    syncSeatBackstory(seat, 'dnd2024_srd', '   ')
    expect(seat.background).toBe('   ')
    expect((seat.ruleset_character as Record<string, unknown>).profile).toEqual({ personality: 'Steady' })
    expect('backstory' in ((seat.ruleset_character as Record<string, unknown>).profile as Record<string, unknown>)).toBe(false)
  })

  it('keeps non-authoritative seat backstory at top level only', () => {
    const seat: PartyDraft = { id: 'seat-4', character_name: 'Bob', race: '', class: '', background: '', control: 'human' }
    syncSeatBackstory(seat, 'dnd2024_srd', 'Traveling bard')
    expect(seat.background).toBe('Traveling bard')
    expect(seat.ruleset_character).toBeUndefined()
  })

  it('adopts compatible shared-card canonical when syncing a seat whose canonical was not hydrated yet', () => {
    const seat: PartyDraft = { id: 'seat-5', character_name: 'Cara', race: '', class: '', background: '', control: 'human', card_id: 'card-5' }
    const card = {
      id: 'card-5',
      card_id: 'card-5',
      character_name: 'Cara',
      background: 'Soldier',
      ruleset_character: {
        rule_binding: { rule_id: 'dnd2024_srd' },
        profile: { personality: 'Bold', backstory: 'Old story' },
      },
    } as unknown as CharacterCard
    syncSeatBackstory(seat, 'dnd2024_srd', 'Fresh story', [card])
    expect(seat.background).toBe('Fresh story')
    expect((seat.ruleset_character as Record<string, unknown>).profile).toEqual({
      personality: 'Bold',
      backstory: 'Fresh story',
    })

    const otherSeat: PartyDraft = { id: 'seat-6', character_name: 'Dan', race: '', class: '', background: '', control: 'human', card_id: 'card-6' }
    const otherCard = {
      id: 'card-6',
      card_id: 'card-6',
      character_name: 'Dan',
      ruleset_character: { rule_binding: { rule_id: 'other_rule' }, profile: { backstory: 'Old story' } },
    } as unknown as CharacterCard
    syncSeatBackstory(otherSeat, 'dnd2024_srd', 'Ignored', [otherCard])
    expect(otherSeat.background).toBe('Ignored')
    expect(otherSeat.ruleset_character).toBeUndefined()
  })

  it('attaches creation-time AI seat settings only when the seat is AI-controlled', () => {
    const seat: PartyDraft = {
      id: 'seat-ai',
      character_name: 'Aria',
      race: '',
      class: '',
      background: '',
      control: 'ai',
      ai_seat: {
        provider_ref: 'p1',
        model: 'chat-a',
        style: 'bold',
        speech_mode: 'action_only',
        custom_note: '  Protect the gate  ',
      },
    }
    const ai = buildSeatPlayerPayload(seat, null, 'freeform_fantasy', 'ai', 'Aria')
    expect(ai.ai_seat).toEqual({
      provider_ref: 'p1',
      model: 'chat-a',
      style: 'bold',
      speech_mode: 'action_only',
      custom_note: 'Protect the gate',
    })
    const human = buildSeatPlayerPayload(seat, null, 'freeform_fantasy', 'human', 'Aria')
    expect(human.ai_seat).toBeUndefined()
  })
})
