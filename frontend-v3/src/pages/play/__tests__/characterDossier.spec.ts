import { describe, expect, it } from 'vitest'
import type { GameDetail, PlayerSeat } from '@/api/types'
import {
  buildDossierAttrs,
  buildDossierFacts,
  buildDossierResources,
  hpToneClass,
  resolveServerLevel,
} from '../characterDossier'

const t = (key: string) => key

describe('characterDossier projections', () => {
  it('computes HP tone classes accurately', () => {
    expect(hpToneClass(20, 20)).toBe('tone-high')
    expect(hpToneClass(10, 20)).toBe('tone-mid')
    expect(hpToneClass(5, 20)).toBe('tone-low')
    expect(hpToneClass(0, 20)).toBe('tone-low')
  })

  it('omits level medal when server provides no level and never computes D&D modifiers client-side', () => {
    const cocPlayer: PlayerSeat = {
      user_id: 'u1',
      character_name: 'Chen Mo',
      character_sheet: {
        hp: 7,
        max_hp: 12,
        attributes: { STR: 50, CON: 60, SIZ: 55, DEX: 70, APP: 45, INT: 75, POW: 65, EDU: 80 },
      },
    }
    const game: GameDetail = { game_key: 'coc-1' }

    expect(resolveServerLevel(cocPlayer, game)).toBeNull()
    const attrs = buildDossierAttrs(cocPlayer, game, t)
    expect(attrs).toHaveLength(8)
    expect(attrs.every(a => a.modifier === undefined)).toBe(true)
    expect(attrs.find(a => a.key === 'EDU')?.prime).toBe(true)
    expect(attrs.find(a => a.key === 'STR')?.prime).toBe(false)
  })

  it('displays server-provided modifiers and key facts without guessing', () => {
    const player: PlayerSeat = {
      user_id: 'u2',
      character_name: 'Aerin',
      character_sheet: {
        level: 5,
        ac: 15,
        initiative: 3,
        speed: 30,
        gold: 124,
        hp: 9,
        max_hp: 38,
        attributes: { STR: 10, DEX: 18, CON: 14 },
        attribute_modifiers: { STR: 0, DEX: 4, CON: 2 },
        resources: {
          slots_1: { current: 2, max: 4 },
          focus: { current: 60, max: 100 },
          luck: { current: 55, max: 99 },
        },
      },
    }
    const game: GameDetail = { game_key: 'g2' }

    expect(resolveServerLevel(player, game)).toBe(5)
    const facts = buildDossierFacts(player, game, t)
    expect(facts.map(f => f.key)).toEqual(['ac', 'initiative', 'speed', 'currency'])
    expect(facts[1]?.value).toBe('+3')

    const attrs = buildDossierAttrs(player, game, t)
    expect(attrs.find(a => a.key === 'DEX')?.modifier).toBe(4)
    expect(attrs.find(a => a.key === 'DEX')?.prime).toBe(true)

    const resources = buildDossierResources(player, game)
    expect(resources).toHaveLength(3)
    expect(resources[2]?.wide).toBe(true)
  })

  it('switches attribute labels between localized and English using server rule_attrs and honors non-zh locales', () => {
    const player: PlayerSeat = {
      user_id: 'u3',
      character_name: 'Lin',
      character_sheet: {
        hp: 20,
        max_hp: 20,
        attributes: { str: 14, dex: 16 },
      },
    }
    const game: GameDetail = { game_key: 'g3' }
    const ruleAttrs = [
      { key: 'str', name: '力量', name_en: 'STR', max: 18 },
      { key: 'dex', name: '敏捷', name_en: 'DEX', max: 18 },
    ]
    const zhLocalized = buildDossierAttrs(player, game, t, { ruleAttrs, preferEnglish: false, locale: 'zh-CN' })
    expect(zhLocalized.map(a => a.label)).toEqual(['力量', '敏捷'])
    expect(zhLocalized.map(a => a.englishLabel)).toEqual(['STR', 'DEX'])

    const deT = (k: string) => ({ attrStrength: 'Stärke', attrDexterity: 'Geschicklichkeit' }[k] || k)
    const deLocalized = buildDossierAttrs(player, game, deT, { ruleAttrs, preferEnglish: false, locale: 'de' })
    expect(deLocalized.map(a => a.label)).toEqual(['Stärke', 'Geschicklichkeit'])
    expect(deLocalized.map(a => a.englishLabel)).toEqual(['STR', 'DEX'])

    const english = buildDossierAttrs(player, game, deT, { ruleAttrs, preferEnglish: true, locale: 'de' })
    expect(english.map(a => a.label)).toEqual(['STR', 'DEX'])
    expect(english.map(a => a.localizedLabel)).toEqual(['Stärke', 'Geschicklichkeit'])
  })
  it('localizes sanity and luck resource labels according to UI language', () => {
    const player: PlayerSeat = {
      user_id: 'u4',
      character_name: 'Investigator',
      character_sheet: {
        hp: 12,
        max_hp: 12,
        resources: {
          sanity: { current: 55, max: 99 },
          luck: { current: 60, max: 99 },
        },
      },
    }
    const game = {
      game_key: 'coc-4',
      table_surface: {
        actor_summaries: {
          u4: {
            resource_chips: [
              { key: 'sanity', label: 'Sanity', current: 55, max: 99 },
              { key: 'luck', label: 'Luck', current: 60, max: 99 },
            ],
          },
        },
      },
    } as unknown as GameDetail
    const zhT = (key: string) => ({ attrSan: '理智', attrLuck: '幸运' }[key] || key)
    expect(buildDossierResources(player, game, zhT).map(r => r.label)).toEqual(['理智', '幸运'])
    expect(buildDossierResources(player, game).map(r => r.label)).toEqual(['Sanity', 'Luck'])
  })

  it('localizes cyberpunk and wuxia built-in resource keys according to UI language', () => {
    const player: PlayerSeat = {
      user_id: 'u6',
      character_name: 'Runner',
      character_sheet: {
        hp: 10,
        max_hp: 10,
        resources: {
          humanity: { current: 100, max: 100 },
          cyberware_load: { current: 0, max: 10 },
          heat: { current: 0, max: 10 },
          qi: { current: 3, max: 5 },
        },
      },
    }
    const game = { game_key: 'cyber-6' } as unknown as GameDetail
    const zhT = (key: string) => ({
      resourceHumanity: '人性',
      resourceCyberwareLoad: '义体占用',
      resourceHeat: '热度',
      resourceQi: '内力',
    }[key] || key)
    expect(buildDossierResources(player, game, zhT).map(r => r.label)).toEqual(['人性', '义体占用', '热度', '内力'])
    expect(buildDossierResources(player, game).map(r => r.label)).toEqual(['humanity', 'cyberware_load', 'heat', 'qi'])
  })

  it('uses the rule and sheet currency label instead of always falling back to gold', () => {
    const game = {
      game_key: 'wuxia-1',
      rule_meta: { currency: '灵石', ui_schema: { currency_label: '灵石' } },
    } as unknown as GameDetail
    const sheetPlayer: PlayerSeat = {
      user_id: 'u5',
      character_name: 'Lin',
      character_sheet: { gold: 30, currency: { amount: 3000, label: '灵石', base_unit: 'unit' } },
    }
    expect(buildDossierFacts(sheetPlayer, game, t).find(f => f.key === 'currency')?.label).toBe('灵石')

    const metaOnly: PlayerSeat = {
      user_id: 'u6',
      character_name: 'Rui',
      character_sheet: { gold: 20, currency: { amount: 20 } },
    }
    expect(buildDossierFacts(metaOnly, game, t).find(f => f.key === 'currency')?.label).toBe('灵石')
  })
})
