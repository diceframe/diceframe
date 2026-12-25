import { describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import {
  cleaveIntent,
  defenseLabelKey,
  explorationItemPayload,
  formatCombatError,
  formatCombatEventSummary,
  formatSpellBlockedReason,
  itemActivationPayload,
  itemReadyToStage,
  itemSpellKey,
  itemTakesTarget,
  itemTargetsFor,
  lightExtraIntent,
  lightRowsForTab,
  remainingAttacks,
} from '../combatSupport'

function t(key: string, params?: Record<string, unknown>): string {
  return params ? String(i18n.global.t(key, params)) : String(i18n.global.t(key))
}

describe('combatSupport item & granted-attack helpers', () => {
  it('filters item targets cleanly for ally vs creature', () => {
    const targets = [
      { actor_id: 'player:a', side: 'party' },
      { actor_id: 'enemy:b', side: 'enemy' },
    ]
    expect(itemTakesTarget({ target: 'ally' })).toBe(true)
    expect(itemTakesTarget({ target: 'self' })).toBe(false)
    expect(itemTargetsFor(targets, { target: 'ally' })).toHaveLength(1)
    expect(itemTargetsFor(targets, { target: 'creature' })).toHaveLength(2)
    const selfPotion = {
      target: 'creature',
      spells: [{ spell: 'spell:haste', charge_cost: 0, self_only: true }],
    }
    expect(itemTakesTarget(selfPotion, 'spell:haste@0')).toBe(false)
    expect(itemTakesTarget(selfPotion)).toBe(true)
  })

  it('keys item spells by spell@slot_level and validates staging readiness', () => {
    const staff = {
      item_ref: 'item:staff_of_healing',
      target: 'ally',
      spells: [
        { spell: 'spell:cure_wounds', charge_cost: 1, slot_level: 1 },
        { spell: 'spell:cure_wounds', charge_cost: 2, slot_level: 2 },
      ],
    }
    expect(itemSpellKey(staff.spells[1]!)).toBe('spell:cure_wounds@2')
    expect(itemReadyToStage(staff, '', 'spell:cure_wounds@2')).toBe(false)
    expect(itemReadyToStage(staff, 'player:a', '')).toBe(false)
    expect(itemReadyToStage(staff, 'player:a', 'spell:cure_wounds@2')).toBe(true)

    expect(itemActivationPayload({
      type: 'activate_item',
      actorId: 'player:a',
      itemRef: staff.item_ref,
      needsTarget: true,
      targetId: 'player:b',
      spell: 'spell:cure_wounds',
      slotLevel: 2,
    })).toEqual({
      type: 'activate_item',
      actor_id: 'player:a',
      item_ref: 'item:staff_of_healing',
      target_id: 'player:b',
      spell: 'spell:cure_wounds',
      slot_level: 2,
    })

    const selfPotion = {
      target: 'creature',
      spells: [{ spell: 'spell:haste', charge_cost: 0, self_only: true }],
    }
    expect(itemReadyToStage(selfPotion, '', 'spell:haste@0')).toBe(true)
    expect(itemActivationPayload({
      type: 'activate_item',
      actorId: 'player:a',
      itemRef: 'item:potion_of_speed',
      needsTarget: itemTakesTarget(selfPotion, 'spell:haste@0'),
      targetId: '',
      spell: 'spell:haste',
    })).toEqual({
      type: 'activate_item',
      actor_id: 'player:a',
      item_ref: 'item:potion_of_speed',
      spell: 'spell:haste',
    })
  })

  it('builds exploration item, light extra attack, and cleave intents', () => {
    expect(explorationItemPayload({ item_ref: 'item:potion', name: 'Potion', target: 'ally' }, 'player:a', 'item:potion', 'player:b')).toEqual({
      type: 'exploration.activate_item',
      actor_id: 'player:a',
      item_ref: 'item:potion',
      target_id: 'player:b',
    })

    const lightRow = {
      type: 'light_attack',
      actor_id: 'player:rogue',
      cost: 'bonus_action',
      weapons: [{ weapon_ref: 'weapon:dagger', name: 'Dagger' }],
    }
    expect(lightRowsForTab([lightRow], 'bonus')).toHaveLength(1)
    expect(lightRowsForTab([lightRow], 'action')).toHaveLength(0)
    expect(lightExtraIntent(lightRow, 'enemy:1')).toEqual({
      type: 'attack',
      actor_id: 'player:rogue',
      target_id: 'enemy:1',
      weapon_ref: 'weapon:dagger',
      light_extra_attack: true,
    })

    const cleaveRow = {
      type: 'cleave',
      actor_id: 'player:fighter',
      cleave_from: 'enemy:1',
      weapons: [{ weapon_ref: 'weapon:greataxe', name: 'Greataxe' }],
    }
    expect(cleaveIntent(cleaveRow, 'enemy:2')).toEqual({
      type: 'attack',
      actor_id: 'player:fighter',
      target_id: 'enemy:2',
      weapon_ref: 'weapon:greataxe',
      cleave_from: 'enemy:1',
    })
    expect(remainingAttacks({ economy: { attacks_remaining: 2 } })).toBe(2)
  })
})

describe('formatCombatError teleport refusals (S0-MV S3-FE)', () => {
  it('translates every teleport refusal and refills its parameters', () => {
    i18n.global.locale.value = 'zh-CN'
    const cases: Array<[string, string[]]> = [
      ['grid move needs target_cell', ['棋盘', '落点']],
      ['teleport target is the current cell', ['当前']],
      ['teleport target is 35 feet away, range is 30', ['35', '30', '射程']],
      ['another creature occupies that cell', ['格子', '占据']],
      ['teleport distance must be a non-zero integer', ['非零整数']],
      ['teleport distance exceeds the spell range', ['射程']],
      ['teleport passenger must be within 5 feet of the caster', ['5', '施法者']],
      ['teleport passenger must arrive within range of the destination', ['目的地']],
      ['this teleport carries at most 1 creature(s)', ['1', '最多']],
      ['only a willing allied creature can travel with a teleport', ['盟友']],
      ['a dead creature cannot travel as a passenger', ['死亡']],
      ['the caster cannot travel as a passenger', ['施法者']],
      ['teleport passengers must be a list', ['同行者']],
      ['teleport passenger must be an object', ['同行者']],
      ['teleport passenger needs an actor_id', ['同行者']],
      ['a grid teleport passenger needs a target_cell', ['落点']],
      ['teleport passenger is listed twice', ['重复']],
      ['teleport passenger has unknown field', ['字段']],
      ['a teleport passenger target_cell is grid only', ['棋盘']],
      ['this teleport does not carry passengers', ['不能携带']],
      ['teleport passengers is not valid for this spell', ['不能携带']],
      ['teleport distance is not valid for this spell', ['距离']],
    ]
    for (const [raw, keywords] of cases) {
      const text = formatCombatError(new Error(raw), t)
      expect(text, raw).not.toBe(raw)
      expect(text.length, raw).toBeGreaterThan(0)
      for (const word of keywords) expect(text, raw).toContain(word)
    }
    expect(formatCombatError(new Error('teleport passenger is weird'), t)).toBe('这次施法的传送参数无效。')
    expect(formatCombatError(new Error('unrelated refusal'), t)).toBe('unrelated refusal')
  })
})

const SPELL_BLOCKED_REASONS: Array<[string, string]> = [
  ['not_your_turn', 'combatSpellBlockedNotYourTurn'],
  ['not_automated', 'combatSpellBlockedNotAutomated'],
  ['requires_melee_hit', 'combatSpellBlockedRequiresMeleeHit'],
  ['finish_melee_hit', 'combatSpellBlockedFinishMeleeHit'],
  ['action_spent', 'combatSpellBlockedActionSpent'],
  ['slot_already_spent', 'combatSpellBlockedSlotAlreadySpent'],
  ['no_spell_slot', 'combatSpellBlockedNoSpellSlot'],
  ['requires_being_hit', 'combatSpellBlockedRequiresBeingHit'],
  ['raging', 'combatSpellBlockedRaging'],
  ['requires_dim_light', 'combatSpellBlockedRequiresDimLight'],
  ['light_unknown', 'combatSpellBlockedLightUnknown'],
]

describe('formatSpellBlockedReason', () => {
  it('localizes every known blocked reason and leaves unknown text as sent', () => {
    i18n.global.locale.value = 'zh-CN'
    for (const [reason, key] of SPELL_BLOCKED_REASONS) {
      const text = formatSpellBlockedReason(reason, t)
      expect(text, reason).toBe(String(i18n.global.t(key)))
      expect(text, reason).not.toBe(reason)
    }
    expect(formatSpellBlockedReason('requires_melee_hit', t)).toBe('近战武器或徒手攻击命中后可用')
    expect(formatSpellBlockedReason('some new server reason', t)).toBe('some new server reason')
    expect(formatSpellBlockedReason('', t)).toBe('')
    expect(formatSpellBlockedReason(undefined, t)).toBe('')
  })

  it.each(['zh-CN', 'en', 'ja', 'de', 'ru'] as const)(
    'gives every blocked reason non-empty copy in %s',
    (locale) => {
      for (const [, key] of SPELL_BLOCKED_REASONS) {
        expect(i18n.global.te(key, locale), `${locale}:${key}`).toBe(true)
        expect(String(i18n.global.t(key, {}, { locale })).trim().length, `${locale}:${key}`).toBeGreaterThan(0)
      }
    },
  )
})

const DEFENSE_RESISTANCE_CASES: Array<[string, string]> = [
  ['statblock:immune', 'defenseImmune'],
  ['item_immunity:ring_of_fire', 'defenseImmune'],
  ['statblock:vulnerable', 'defenseVulnerable'],
  ['statblock:resist', 'defenseResisted'],
  ['item_resistance:cloak_of_cold', 'defenseResisted'],
  ['fiendish_resilience', 'defenseResisted'],
]

describe('combat event defenses', () => {
  it('maps every resistance source tag to its defense label key', () => {
    for (const [resistance, key] of DEFENSE_RESISTANCE_CASES) {
      expect(defenseLabelKey(resistance), resistance).toBe(key)
    }
    expect(defenseLabelKey('')).toBeNull()
    expect(defenseLabelKey(undefined)).toBeNull()
  })

  it('labels hp loss from resource.changed and leaves ordinary or healing events unchanged', () => {
    i18n.global.locale.value = 'zh-CN'
    const damage = (resistance?: string) => formatCombatEventSummary({
      type: 'resource.changed', resource: 'hp', target_id: 'player:ally',
      delta: -4, amount: 4, ...(resistance ? { resisted: true, resistance } : {}),
    }, t)
    expect(damage('statblock:immune')).toBe('资源变更 · -4 HP · 完全无效（免疫）')
    expect(damage('statblock:vulnerable')).toBe('资源变更 · -4 HP · 效果拔群（易伤）')
    expect(damage('statblock:resist')).toBe('资源变更 · -4 HP · 效果不佳（抗性）')
    expect(damage('rage')).toBe('资源变更 · -4 HP · 效果不佳（抗性）')
    expect(damage()).toBe('资源变更 · -4 HP')
    expect(formatCombatEventSummary({ type: 'resource.changed', resource: 'hp', delta: 5, amount: 5, healing: true }, t))
      .toBe('资源变更')
    expect(formatCombatEventSummary({ type: 'resource.changed', resource: 'spell_slot', delta: -1 }, t))
      .toBe('资源变更')
  })

  it('labels damage.applied events from the same resistance tag', () => {
    i18n.global.locale.value = 'zh-CN'
    expect(formatCombatEventSummary({
      type: 'dnd2024.damage.applied', amount: 7, resisted: true, resistance: 'statblock:resist',
    }, t)).toBe('受到伤害 · -7 HP · 效果不佳（抗性）')
  })

  it.each(['zh-CN', 'en', 'ja', 'de', 'ru'] as const)(
    'gives every defense label and transcript template non-empty copy in %s',
    (locale) => {
      for (const key of ['defenseImmune', 'defenseResisted', 'defenseVulnerable']) {
        expect(i18n.global.te(key, locale), `${locale}:${key}`).toBe(true)
        expect(String(i18n.global.t(key, {}, { locale })).trim().length, `${locale}:${key}`).toBeGreaterThan(0)
      }
      const line = String(i18n.global.t('combatTranscriptLine', { speaker: 'A', text: 'B' }, { locale }))
      expect(line, locale).toContain('A')
      expect(line, locale).toContain('B')
    },
  )
})
