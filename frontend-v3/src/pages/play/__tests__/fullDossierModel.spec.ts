import { describe, expect, it } from 'vitest'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { buildFullDossierModel } from '../fullDossierModel'

const fakeT = (k: string) => k

function baseGame(extra: Partial<GameDetail> = {}): GameDetail {
  return {
    game_key: 'web:g1:bot',
    rule_id: 'dnd2024_srd',
    rule_name: '5E 2024',
    ...extra,
  } as GameDetail
}

describe('buildFullDossierModel', () => {
  it('projects authoritative ruleset saves, skills, spellcasting, features, and profile strictly from server data', () => {
    const player: PlayerSeat = {
      user_id: 'p1',
      character_name: 'Lyra',
      character_sheet: {
        race: 'Elf',
        class: 'Wizard',
        hp: 18,
        max_hp: 24,
        temp_hp: 4,
        attributes: { str: 8, dex: 14, con: 12, int: 17, wis: 13, cha: 10 },
        attribute_modifiers: { str: -1, dex: 2, con: 1, int: 3, wis: 1, cha: 0 },
        equipment: [{ name: 'Quarterstaff', damage_dice: '1d6' }],
        inventory: [{ name: 'Potion of Healing', qty: 2 }],
        key_items: [{ name: 'Signet Ring' }],
        class_features: [{ id: 'arcane_recovery', name: 'Arcane Recovery', summary: 'Recover spell slots on short rest.' }],
        class_resources: [{ id: 'arcane_recovery_uses', name: 'Arcane Recovery', current: 1, maximum: 1 }],
        ruleset_character: {
          progression: { level: 3, xp: 900 },
          build: {
            species_ref: 'srd2024:species:elf',
            background_ref: 'srd2024:background:sage',
            class_levels: [{ class_ref: 'srd2024:class:wizard', subclass_ref: 'srd2024:subclass:evoker', level: 3 }],
            origin_feat_refs: ['srd2024:feat:magic_initiate'],
            size: 'medium',
            alignment: 'neutral_good',
          },
          abilities: { str: 8, dex: 14, con: 12, int: 17, wis: 13, cha: 10 },
          resources: { hp: 18, max_hp: 24 },
          derived: {
            proficiency_bonus: 2,
            armor_class: 12,
            initiative: 2,
            speed: 30,
            saving_throws: { str: -1, dex: 2, con: 1, int: 5, wis: 3, cha: 0 },
          },
          proficiencies: {
            saving_throw_refs: ['int', 'wis'],
            skill_refs: ['arcana', 'investigation'],
            skill_values: { arcana: 7, investigation: 5, stealth: 2 },
            skill_parts: {
              arcana: { ability: 'int', contribution: 4 },
              investigation: { ability: 'int', contribution: 2 },
              stealth: { ability: 'dex', contribution: 0 },
            },
            language_refs: ['common', 'elvish'],
          },
          spellcasting: {
            class: {
              ability: 'int',
              attack_bonus: 5,
              save_dc: 13,
              slots_current: { '1': 3, '2': 2 },
              slots_max: { '1': 4, '2': 2 },
              cantrip_refs: ['srd2024:spell:fire_bolt'],
              prepared_spell_refs: ['srd2024:spell:shield', 'srd2024:spell:magic_missile'],
            },
            magic_initiate: [
              {
                feat_ref: 'srd2024:feat:magic_initiate_cleric',
                spellcasting_ability: 'wis',
                cantrip_ids: ['srd2024:spell:guidance'],
                level_1_spell_id: 'srd2024:spell:healing_word',
                free_cast_used: false,
              },
            ],
          },
          profile: {
            backstory: 'Raised in an observatory.',
            ideals: 'Knowledge illuminates all.',
          },
        },
      },
    }

    const model = buildFullDossierModel(player, baseGame(), fakeT, { locale: 'en' })
    expect(model.isAuthoritative).toBe(true)
    expect(model.level).toBe(3)
    expect(model.xp).toBe(900)
    expect(model.hp).toBe(18)
    expect(model.maxHp).toBe(24)
    expect(model.tempHp).toBe(4)
    expect(model.proficiencyBonus).toBe(2)

    expect(model.saves).toHaveLength(6)
    const intSave = model.saves.find(s => s.key === 'int')
    expect(intSave?.proficient).toBe(true)
    expect(intSave?.bonus).toBe('+5')

    const arcana = model.rulesetSkills.find(s => s.key === 'arcana')
    expect(arcana?.expertise).toBe(true)
    expect(arcana?.bonus).toBe('+7')
    const stealth = model.rulesetSkills.find(s => s.key === 'stealth')
    expect(stealth?.proficient).toBe(false)

    expect(model.spellcasting.hasSpells).toBe(true)
    expect(model.spellcasting.attackBonus).toBe('+5')
    expect(model.spellcasting.saveDc).toBe('13')
    expect(model.spellcasting.slots).toEqual([
      { level: '1', current: 3, max: 4 },
      { level: '2', current: 2, max: 2 },
    ])
    expect(model.spellcasting.featSpells).toHaveLength(1)
    expect(model.profile.backstory).toBe('Raised in an observatory.')
    expect(model.resources.some(r => r.key === 'arcane_recovery_uses')).toBe(true)
  })

  it('reads the current roleplay_profile schema and ignores legacy tone fields', () => {
    const player: PlayerSeat = {
      user_id: 'p3',
      character_name: 'Sera',
      character_sheet: {
        race: 'Human',
        class: 'Fighter',
        level: 1,
        hp: 12,
        max_hp: 12,
        voice_profile: 'calm_alt',
        roleplay_profile: {
          speech_styles: ['calm_terse', ' ', 'warm_polite', 7],
          catchphrase: '  Stay sharp.  ',
          social_tendency: 'Watches before speaking.',
          sample_lines: '"Hold the line."',
          tone: 'legacy tone',
          speaking_style: 'legacy style',
          quirks: 'legacy quirks',
          goals: 'legacy goals',
        },
      },
    }

    const model = buildFullDossierModel(player, baseGame(), fakeT, { locale: 'en' })
    expect(model.profile.voiceProfile).toBe('calm_alt')
    expect(model.profile.roleplaySpeechStyles).toEqual(['calm_terse', 'warm_polite'])
    expect(model.profile.roleplayCatchphrase).toBe('Stay sharp.')
    expect(model.profile.roleplaySocialTendency).toBe('Watches before speaking.')
    expect(model.profile.roleplaySampleLines).toBe('"Hold the line."')
  })

  it('handles standard non-authoritative characters cleanly without guessing missing fields', () => {
    const player: PlayerSeat = {
      user_id: 'p2',
      character_name: 'Arthur',
      character_sheet: {
        race: 'Human',
        class: 'Detective',
        level: 1,
        hp: 11,
        max_hp: 11,
        attributes: { str: 50, dex: 60, pow: 65 },
        skills: [{ name: 'Spot Hidden', value: 70, effect: 'Notice hidden clues' }],
        background: 'Former police inspector.',
      },
    }

    const model = buildFullDossierModel(player, baseGame({ rule_id: 'coc7e' }), fakeT, { locale: 'en' })
    expect(model.isAuthoritative).toBe(false)
    expect(model.saves).toEqual([])
    expect(model.rulesetSkills).toEqual([])
    expect(model.spellcasting.hasSpells).toBe(false)
    expect(model.genericSkills).toEqual([{ name: 'Spot Hidden', value: 70, effect: 'Notice hidden clues' }])
    expect(model.profile.backstory).toBe('Former police inspector.')
  })
})
