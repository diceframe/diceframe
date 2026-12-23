import { describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'
import { aimDegrees } from '../spellAim'
import { buildCastPayload, castRangeScope, fallbackAnchorName } from '../spellPayload'
import { useSpellPreview, type SpellPreviewResponse } from '../useSpellPreview'
import { useGridCombat, type PlaceableArea } from '../useGridCombat'
import { buildBattleTokens } from '../battleView'
import type { RulesetCombatAction, RulesetCombatState } from '@/features/rulesets/contracts/playContract'

describe('spellAim & spellPayload', () => {
  it('computes direction degrees cleanly', () => {
    expect(aimDegrees({ x: 1, y: 1 }, { x: 3, y: 1 })).toBe(0)
    expect(aimDegrees({ x: 1, y: 1 }, { x: 1, y: 4 })).toBe(90)
    expect(aimDegrees({ x: 1, y: 1 }, { x: 1, y: 1 })).toBeNull()
  })

  it('builds area point, angled cone, multi-target, and borrowed origin cast payloads', () => {
    const fireball = buildCastPayload({
      actorId: 'player:wiz',
      spell: { spell_ref: 'spell:fireball', mode: 'area' },
      slotLevel: 3,
      targets: ['enemy:g1'],
      origin: { x: 5.5, y: 3.5 },
      degrees: null,
      resistType: '',
      teleportDistance: 0,
      spendLuck: false,
      overchannel: true,
    })
    expect(fireball).toEqual({
      type: 'cast_spell',
      actor_id: 'player:wiz',
      spell_ref: 'spell:fireball',
      slot_level: 3,
      area_origin: { x: 5.5, y: 3.5 },
      overchannel: true,
    })

    const coneNoAngle = buildCastPayload({
      actorId: 'player:wiz',
      spell: { spell_ref: 'spell:burning_hands', mode: 'area', area_aim: 'angle' },
      slotLevel: 1,
      targets: [],
      origin: null,
      degrees: null,
      resistType: '',
      teleportDistance: 0,
      spendLuck: false,
      overchannel: false,
    })
    expect(coneNoAngle).toBeNull()

    const magicMissile = buildCastPayload({
      actorId: 'player:wiz',
      spell: { spell_ref: 'spell:magic_missile' },
      slotLevel: 1,
      targets: ['enemy:g1', 'enemy:g1', 'enemy:g2'],
      origin: null,
      degrees: null,
      resistType: '',
      teleportDistance: 0,
      spendLuck: true,
      overchannel: false,
      originActorId: 'companion:familiar',
    })
    expect(magicMissile).toEqual({
      type: 'cast_spell',
      actor_id: 'player:wiz',
      spell_ref: 'spell:magic_missile',
      slot_level: 1,
      target_ids: ['enemy:g1', 'enemy:g1', 'enemy:g2'],
      origin_actor_id: 'companion:familiar',
      spend_luck: true,
    })
  })

  it('builds summon payloads with form and theater/grid placement', () => {
    const spell = {
      spell_ref: 'spell:giant_insect',
      mode: 'summon',
      range: 60,
      summon_forms: [{ id: 'spider', name: 'Giant Spider' }],
    }
    const base = {
      actorId: 'player:wiz',
      spell,
      slotLevel: 4,
      targets: ['player:wiz'],
      origin: null,
      degrees: null,
      resistType: '',
      teleportDistance: 0,
      spendLuck: false,
      overchannel: false,
    }
    expect(buildCastPayload({ ...base, summonForm: '', summonDistance: 10 })).toBeNull()
    expect(buildCastPayload({ ...base, summonForm: 'dragonfly', summonDistance: 10 })).toBeNull()
    expect(buildCastPayload({ ...base, summonForm: 'spider', summonDistance: 0 })).toBeNull()
    expect(buildCastPayload({ ...base, summonForm: 'spider', summonDistance: 65 })).toBeNull()

    const theater = buildCastPayload({ ...base, summonForm: 'spider', summonDistance: 15 })
    expect(theater).toMatchObject({
      type: 'cast_spell',
      actor_id: 'player:wiz',
      spell_ref: 'spell:giant_insect',
      slot_level: 4,
      summon_form: 'spider',
      summon_distance: 15,
    })

    expect(buildCastPayload({ ...base, grid: true, summonForm: 'spider', summonCell: null })).toBeNull()
    const grid = buildCastPayload({ ...base, grid: true, summonForm: 'spider', summonCell: { x: 2, y: 3 } })
    expect(grid).toMatchObject({ target_cell: { x: 2, y: 3 }, summon_form: 'spider' })
    expect(grid?.summon_distance).toBeUndefined()
  })

  it('sends statblock summons with form_ref and requires a creature type per form', () => {
    const findFamiliar = {
      spell_ref: 'spell:find_familiar',
      mode: 'summon',
      range: 30,
      summon_kind: 'statblock',
      summon_forms: [
        { id: 'bat', name: 'Bat' },
        { id: 'imp', name: 'Imp', creature_type: 'fiend' },
      ],
      summon_creature_types: ['celestial', 'fey', 'fiend'],
    }
    const base = {
      actorId: 'player:gm',
      spell: findFamiliar,
      slotLevel: 0,
      targets: ['player:gm'],
      origin: null,
      degrees: null,
      resistType: '',
      teleportDistance: 0,
      spendLuck: false,
      overchannel: false,
      summonDistance: 5,
    }
    // A form without a creature type needs an explicit choice from the list.
    expect(buildCastPayload({ ...base, summonForm: 'bat' })).toBeNull()
    expect(buildCastPayload({ ...base, summonForm: 'bat', summonCreatureType: 'dragon' })).toBeNull()
    const bat = buildCastPayload({ ...base, summonForm: 'bat', summonCreatureType: 'fey' })
    expect(bat).toMatchObject({
      form_ref: 'bat',
      summon_creature_type: 'fey',
      summon_distance: 5,
    })
    expect(bat?.summon_form).toBeUndefined()

    // A special form carries its own creature type and never asks for one.
    const imp = buildCastPayload({ ...base, summonForm: 'imp' })
    expect(imp).toMatchObject({
      form_ref: 'imp',
      summon_creature_type: 'fiend',
    })
    expect(buildCastPayload({ ...base, summonForm: 'nope', summonCreatureType: 'fey' })).toBeNull()

    // A single declared type is optional.
    const single = {
      ...findFamiliar,
      summon_forms: [{ id: 'bat', name: 'Bat' }],
      summon_creature_types: ['beast'],
    }
    expect(buildCastPayload({ ...base, spell: single, summonForm: 'bat' })).toMatchObject({ form_ref: 'bat' })
    expect(buildCastPayload({ ...base, spell: single, summonForm: 'bat' })?.summon_creature_type).toBeUndefined()
    expect(buildCastPayload({ ...base, spell: single, summonForm: 'bat', summonCreatureType: 'fiend' })).toBeNull()
  })

  it('builds construct payloads with optional strike target and theater/grid placement', () => {
    const spell = {
      spell_ref: 'spell:spiritual_weapon',
      mode: 'construct',
      range: 60,
      range_base: 60,
    }
    const base = {
      actorId: 'player:cleric',
      spell,
      slotLevel: 2,
      targets: [] as string[],
      origin: null,
      degrees: null,
      resistType: '',
      teleportDistance: 0,
      spendLuck: false,
      overchannel: false,
    }
    expect(buildCastPayload({ ...base, constructDistance: 0 })).toBeNull()
    expect(buildCastPayload({ ...base, constructDistance: '' })).toBeNull()
    expect(buildCastPayload({ ...base, constructDistance: 1.5 })).toBeNull()
    expect(buildCastPayload({ ...base, constructDistance: 65 })).toBeNull()

    const theater = buildCastPayload({ ...base, constructDistance: -20 })
    expect(theater).toMatchObject({
      type: 'cast_spell',
      actor_id: 'player:cleric',
      spell_ref: 'spell:spiritual_weapon',
      slot_level: 2,
      construct_distance: -20,
    })
    expect(theater?.summon_distance).toBeUndefined()
    expect(theater?.target_id).toBeUndefined()

    // The strike rides target_id next to the placement.
    const strike = buildCastPayload({
      ...base,
      targets: ['enemy:g1'],
      constructDistance: 20,
    })
    expect(strike).toMatchObject({ construct_distance: 20, target_id: 'enemy:g1' })

    // Grid casts send the cell instead of the distance.
    expect(buildCastPayload({ ...base, grid: true, constructCell: null })).toBeNull()
    const grid = buildCastPayload({
      ...base,
      grid: true,
      constructCell: { x: 2, y: 3 },
      constructDistance: 30,
    })
    expect(grid).toMatchObject({ target_cell: { x: 2, y: 3 } })
    expect(grid?.construct_distance).toBeUndefined()
  })

  it('resolves borrowed origin range scopes and fallback anchor names', () => {
    const spell = {
      spell_ref: 'spell:fireball',
      range_scope: { kind: 'cells', cells: ['1,1'] },
      origin_range_scopes: { 'ally:1': { kind: 'cells', cells: ['4,4'] } },
      area_anchor: 'target',
    }
    expect(castRangeScope(spell, '')?.cells).toEqual(['1,1'])
    expect(castRangeScope(spell, 'ally:1')?.cells).toEqual(['4,4'])
    expect(fallbackAnchorName(spell, ['enemy:g1'], null, true, id => `Name(${id})`)).toBe('Name(enemy:g1)')
    expect(fallbackAnchorName(spell, ['enemy:g1'], { x: 1, y: 1 }, true, id => id)).toBe('')
  })
})

describe('useSpellPreview & useGridCombat', () => {
  it('debounces preview requests and ignores stale versions', async () => {
    vi.useFakeTimers()
    const send = vi.fn(async (): Promise<SpellPreviewResponse> => ({
      ok: true,
      version: 5,
      result: { affected: ['enemy:g1', 'enemy:g2'] },
    }))
    const scope = effectScope()
    const gameKey = ref('g1')
    const payload = ref<Record<string, unknown> | null>({ type: 'cast_spell', spell_ref: 'spell:fireball' })
    const version = ref(5)
    const enabled = ref(true)

    const preview = scope.run(() => useSpellPreview({
      gameKey,
      payload,
      version,
      enabled,
      send,
      describeError: e => String(e),
      delay: 100,
    }))!

    await vi.advanceTimersByTimeAsync(120)
    expect(send).toHaveBeenCalledTimes(1)
    expect(preview.affected).toEqual(['enemy:g1', 'enemy:g2'])

    // Stale version response must be cleared
    send.mockResolvedValueOnce({ ok: true, version: 4, result: { affected: ['enemy:old'] } })
    version.value = 6
    await nextTick()
    await vi.advanceTimersByTimeAsync(120)
    expect(preview.affected).toEqual([])

    scope.stop()
    vi.useRealTimers()
  })

  it('stages grid moves and gates area placement by server range cells', () => {
    const staged: Array<Record<string, unknown>> = []
    const combat = ref<RulesetCombatState>({
      position_mode: 'grid',
      current_actor_id: 'player:hero',
      board: { width: 6, height: 6, cell_size: 5 },
      reachable: { cells: { '1,0': 5, '2,0': 10 } },
    })
    const moveAction = ref<RulesetCombatAction>({
      type: 'move',
      actor_id: 'player:hero',
      movement_remaining: 30,
    })
    const tokens = ref(buildBattleTokens([
      { actor_id: 'player:hero', name: 'Hero', kind: 'player', hp: 20, max_hp: 20, spatial_position: { x: 0, y: 0 } },
    ], 'player:hero', 'hero'))
    const currentToken = ref(tokens.value[0]!)
    const placeable = ref<PlaceableArea | null>({
      shape: 'sphere',
      size_ft: 20,
      area_aim: 'point',
      range_scope: { kind: 'cells', cells: ['3,3'] },
    })

    const scope = effectScope()
    const grid = scope.run(() => useGridCombat({
      combat,
      moveAction,
      tokens,
      currentToken,
      isOwnTurn: ref(true),
      placeable,
      selectDockTab: vi.fn(),
      stage: p => staged.push(p),
      t: key => key,
    }))!

    grid.chooseCell({ x: 2, y: 0 })
    expect(grid.selectedCell).toEqual({ x: 2, y: 0 })
    expect(grid.moveCost).toBe(10)
    grid.stageMove()
    expect(staged[0]).toEqual({ type: 'move', actor_id: 'player:hero', target_cell: { x: 2, y: 0 } })

    grid.beginPlacement()
    expect(grid.selectedCell).toBeNull()
    grid.chooseOrigin({ x: 0, y: 0 }) // outside range_scope ['3,3'] -> rejected
    expect(grid.originPoint).toBeNull()
    grid.chooseOrigin({ x: 3, y: 3 }) // inside range_scope -> accepted
    expect(grid.originPoint).toEqual({ x: 3.5, y: 3.5 })
    expect(grid.overlay).toEqual({ kind: 'circle', cx: 3.5, cy: 3.5, r: 4 })

    scope.stop()
  })
})
