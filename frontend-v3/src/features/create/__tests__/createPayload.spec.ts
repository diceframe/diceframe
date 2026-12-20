import { describe, expect, it } from 'vitest'
import { buildCreateGamePayload, type BuildCreatePayloadInput } from '../createDraftStorage'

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
  })

  it('preserves world_id returned from /generate-world in custom mode', () => {
    const payload = buildCreateGamePayload(baseInput({
      launchMode: 'custom',
      generatedWorldId: 'gen_world_42',
    }))
    expect(payload.world_id).toBe('gen_world_42')
    expect(payload.custom_world).toBeUndefined()
  })
})
