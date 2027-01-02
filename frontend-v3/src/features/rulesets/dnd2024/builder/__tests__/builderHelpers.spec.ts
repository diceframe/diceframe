import { describe, expect, it } from 'vitest'
import {
  backgroundSwitchPatch,
  classSwitchPatch,
  computePointBuySpent,
  mergeSelectedFeatOptions,
  parseBuilderChoicesResponse,
  presetDraftPatch,
  pruneFeatChoiceAnswers,
  speciesSwitchPatch,
  STANDARD_ARRAY_VALUES,
  stepForIssueField,
  swapAbilityValue,
} from '../builderTypes'
import {
  builderChoiceSlots,
  mergeRecommendedFeatureChoices,
  recommendedSpellChoices,
} from '../builderChoiceSlots'

describe('dnd2024 builder helpers', () => {
  it('computes 27-point buy spend accurately', () => {
    expect(computePointBuySpent({ str: 8, dex: 8, con: 8, int: 8, wis: 8, cha: 8 })).toBe(0)
    expect(computePointBuySpent({ str: 15, dex: 15, con: 15, int: 8, wis: 8, cha: 8 })).toBe(27)
    expect(computePointBuySpent({ str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 })).toBe(27)
  })

  it('swaps standard array scores without creating duplicates', () => {
    const start = { str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 }
    const next = swapAbilityValue(start, 'int', 15, STANDARD_ARRAY_VALUES)
    expect(next.int).toBe(15)
    expect(next.str).toBe(12)
    expect(Object.values(next).sort((a, b) => b - a)).toEqual([...STANDARD_ARRAY_VALUES])
  })

  it('parses builderChoices response envelope safely', () => {
    const parsed = parseBuilderChoicesResponse({
      choices: {
        classes: [{ ref: 'class:wizard', name: 'Wizard' }],
        class_skill_count: 2,
        class_spells: {
          cantrips: [{ ref: 'spell:fire_bolt', name: 'Fire Bolt', level: 0 }],
          leveled_spells: [],
          requirements: { cantrip_count: 3, spellbook_minimum: 6, prepared_spell_count: 4 },
        },
      },
    })
    expect(parsed.classes).toHaveLength(1)
    expect(parsed.class_skill_count).toBe(2)
    expect(parsed.class_spells?.requirements.cantrip_count).toBe(3)
  })

  it('parses origin feats, background default feat ref, and level-1 fighting styles', () => {
    const parsed = parseBuilderChoicesResponse({
      choices: {
        origin_feats: [{ ref: 'feat:alert', name: 'Alert' }],
        default_background_feat_ref: 'feat:savage_attacker',
        fighting_styles: [
          { ref: 'feat:defense', name: 'Defense', summary: '+1 AC in armor', available: true },
        ],
      },
    })
    expect(parsed.origin_feats).toEqual([{ ref: 'feat:alert', name: 'Alert' }])
    expect(parsed.default_background_feat_ref).toBe('feat:savage_attacker')
    expect(parsed.fighting_styles).toEqual([
      { ref: 'feat:defense', name: 'Defense', summary: '+1 AC in armor', available: true },
    ])
  })

  it('routes issue fields to the right builder step', () => {
    expect(stepForIssueField('class_ref')).toBe(1)
    expect(stepForIssueField('base_abilities')).toBe(2)
    expect(stepForIssueField('background_ability_bonuses')).toBe(2)
    expect(stepForIssueField('class_skill_refs')).toBe(3)
    expect(stepForIssueField(null, 'cantrips')).toBe(3)
    expect(stepForIssueField('persona.backstory')).toBe(4)
    expect(stepForIssueField('class_feature_feat_choices')).toBe(1)
    expect(stepForIssueField('fighting_style')).toBe(1)
  })

  it('class switch clears fighting style and other class-scoped draft choices', () => {
    const patch = classSwitchPatch('class:paladin')
    expect(patch.class_ref).toBe('class:paladin')
    expect(patch.class_feature_feat_choices).toBeUndefined()
    expect(patch.feature_choices).toBeUndefined()
    expect(patch.class_spell_choices).toEqual({})
    expect(patch.class_skill_refs).toEqual([])
    expect(patch.class_tool_refs).toEqual([])
    expect(patch.known_form_refs).toBeUndefined()
    expect(patch.feat_choice_answers).toEqual({})
  })

  it('species switch clears species size, choices, skills, feats, and feat answers', () => {
    const patch = speciesSwitchPatch('species:elf')
    expect(patch.species_ref).toBe('species:elf')
    expect(patch).toHaveProperty('species_size', undefined)
    expect(patch.species_choice_answers).toEqual({})
    expect(patch.species_skill_refs).toEqual([])
    expect(patch.species_feat_refs).toEqual([])
    expect(patch.feat_choice_answers).toEqual({})
    expect(patch).toHaveProperty('feature_choices', undefined)
  })

  it('background switch clears ability bonuses, skills, tools, species feats, and feat answers', () => {
    const patch = backgroundSwitchPatch('background:soldier')
    expect(patch.background_ref).toBe('background:soldier')
    expect(patch.background_ability_bonuses).toEqual({})
    expect(patch.class_tool_refs).toEqual([])
    expect(patch.class_skill_refs).toEqual([])
    expect(patch.species_skill_refs).toEqual([])
    expect(patch.species_feat_refs).toEqual([])
    expect(patch.background_equipment_package_ref).toBe('')
    expect(patch).toHaveProperty('background_feat_ref', undefined)
    expect(patch.feat_choice_answers).toEqual({})
    expect(patch).toHaveProperty('feature_choices', undefined)
  })

  it('preset switch resets previous class/species/background choices before applying preset draft', () => {
    const previous = {
      name: '  Aria  ',
      class_feature_feat_choices: { fighting_style: 'feat:defense' },
      species_feat_refs: ['feat:alert'],
      species_skill_refs: ['skill:acrobatics'],
      species_choice_answers: { gnomish_lineage: 'forest_gnome' },
      feat_choice_answers: { 'feat:magic_initiate_wizard': { cantrips: ['mage_hand'] } },
      class_spell_choices: { cantrip_ids: ['light'] },
      class_tool_refs: ['tool:lute'],
      feature_choices: [{ owner: 'class:warlock', feature_id: 'eldritch_invocations', choice_id: 'invocation', selected_refs: [] }],
      known_form_refs: ['form:wolf'],
    }
    const patch = presetDraftPatch(previous, {
      id: 'lucky_scout',
      name: 'Lucky Scout',
      draft: {
        class_ref: 'class:rogue',
        species_ref: 'species:halfling',
        background_ref: 'background:criminal',
        class_skill_refs: ['skill:stealth'],
        species_size: 'small',
      },
    }, 'zh-CN')
    for (const key of [
      'class_feature_feat_choices',
      'feature_choices',
      'known_form_refs',
    ]) {
      expect(patch).toHaveProperty(key)
      expect(patch[key]).toBeUndefined()
    }
    for (const key of ['species_feat_refs', 'species_skill_refs', 'class_tool_refs']) {
      expect(patch[key]).toEqual([])
    }
    for (const key of ['species_choice_answers', 'feat_choice_answers', 'class_spell_choices', 'background_ability_bonuses']) {
      expect(patch[key]).toEqual({})
    }
    expect(patch.language_refs).toEqual(['language:common'])
    expect(patch.class_ref).toBe('class:rogue')
    expect(patch.class_skill_refs).toEqual(['skill:stealth'])
    expect(patch.locale).toBe('zh-CN')
    expect(patch.name).toBe('Aria')
  })

  it('preset switch keeps preset-supplied species and feat answers', () => {
    const patch = presetDraftPatch({}, {
      id: 'curious_arcanist',
      name: 'Curious Arcanist',
      draft: {
        class_ref: 'class:wizard',
        species_choice_answers: { gnomish_lineage: 'forest_gnome' },
        feat_choice_answers: { 'feat:magic_initiate_wizard': { spellcasting_ability: ['int'] } },
        class_spell_choices: { cantrip_ids: ['light'] },
      },
    }, 'en')
    expect(patch.species_choice_answers).toEqual({ gnomish_lineage: 'forest_gnome' })
    expect(patch.feat_choice_answers).toEqual({
      'feat:magic_initiate_wizard': { spellcasting_ability: ['int'] },
    })
    expect(patch.class_spell_choices).toEqual({ cantrip_ids: ['light'] })
    expect(patch.name).toBe('Curious Arcanist')
  })

  it('prunes guided answers for feats the draft no longer owns', () => {
    const answers = {
      'feat:magic_initiate_wizard': { cantrips: ['mage_hand'] },
      'feat:skilled': { skills: ['skill:arcana'] },
    }
    expect(pruneFeatChoiceAnswers(answers, ['feat:alert'])).toEqual({})
    expect(pruneFeatChoiceAnswers(answers, ['feat:magic_initiate_wizard'])).toEqual({
      'feat:magic_initiate_wizard': { cantrips: ['mage_hand'] },
    })
    expect(pruneFeatChoiceAnswers(undefined, ['feat:alert'])).toEqual({})
  })

  it('merges selected feat answers missing from server options as stale clickable entries', () => {
    const merged = mergeSelectedFeatOptions(
      [{ value: 'skill:arcana', name: 'Arcana', available: true }],
      ['tool:thieves_tools', 'skill:arcana'],
      v => v.replace('tool:', ''),
    )
    expect(merged).toEqual([
      { value: 'tool:thieves_tools', name: 'thieves_tools', available: false, stale: true },
      { value: 'skill:arcana', name: 'Arcana', available: true },
    ])
  })

  it('parses class feature branches, expertise, language slots and background granted proficiencies', () => {
    const parsed = parseBuilderChoicesResponse({
      choices: {
        backgrounds: [{
          ref: 'background:acolyte',
          name: 'Acolyte',
          granted_skills: ['Insight', 'Religion'],
          granted_skill_refs: ['skill:insight', 'skill:religion'],
          granted_tools: ["Calligrapher's Supplies"],
          granted_tool_refs: ['tool:calligraphers_supplies'],
        }],
        feature_option_choices: [{
          id: 'feature_choice:class:cleric:divine_order:divine_order_option',
          owner: 'class:cleric',
          feature_id: 'divine_order',
          choice_id: 'divine_order_option',
          name: 'Divine Order',
          count: 1,
          options: [
            { value: 'feature:divine_order_protector', name: 'Protector', available: true },
            { value: 'feature:divine_order_thaumaturge', name: 'Thaumaturge', available: true },
          ],
        }],
        skill_choices: [{
          id: 'feature_choice:class:rogue:expertise:expertise_skills',
          owner: 'class:rogue',
          feature_id: 'expertise',
          choice_id: 'expertise_skills',
          name: 'Expertise',
          count: 2,
          options: [
            { value: 'skill:stealth', name: 'Stealth', available: true },
            { value: 'skill:perception', name: 'Perception', available: true },
            {
              value: 'skill:arcana',
              name: 'Arcana',
              available: false,
              unavailable_reasons: ['not_proficient'],
            },
          ],
        }],
        language_choices: [{
          id: 'feature_choice:class:rogue:thieves_cant:thieves_cant_language',
          owner: 'class:rogue',
          feature_id: 'thieves_cant',
          choice_id: 'thieves_cant_language',
          name: "Thieves' Cant",
          count: 1,
          options: [
            { value: 'language:elvish', name: 'Elvish', available: true },
            { value: 'language:goblin', name: 'Goblin', available: true },
          ],
        }],
      },
    })

    expect(parsed.backgrounds[0]?.granted_skill_refs).toEqual(['skill:insight', 'skill:religion'])
    expect(parsed.backgrounds[0]?.granted_tools).toEqual(["Calligrapher's Supplies"])
    expect(builderChoiceSlots(parsed)).toHaveLength(3)
    expect(parsed.feature_option_choices[0]?.name).toBe('Divine Order')
    expect(parsed.skill_choices[0]?.options[2]?.unavailable_reasons).toEqual(['not_proficient'])
  })

  it('tops up recommended cantrips when a class branch raises the required count', () => {
    const catalog = parseBuilderChoicesResponse({
      choices: {
        class_spells: {
          cantrips: [
            { ref: 'spell:druidcraft', name: 'Druidcraft', level: 0 },
            { ref: 'spell:produce_flame', name: 'Produce Flame', level: 0 },
            { ref: 'spell:guidance', name: 'Guidance', level: 0 },
          ],
          leveled_spells: [
            { ref: 'spell:cure_wounds', name: 'Cure Wounds', level: 1 },
          ],
          requirements: { cantrip_count: 3, spellbook_minimum: 0, prepared_spell_count: 1 },
        },
        recommended_class_spells: {
          cantrip_ids: ['druidcraft', 'produce_flame'],
          prepared_spell_ids: ['cure_wounds'],
        },
      },
    })
    expect(recommendedSpellChoices(catalog)).toEqual({
      cantrip_refs: ['spell:druidcraft', 'spell:produce_flame', 'spell:guidance'],
      prepared_spell_refs: ['spell:cure_wounds'],
    })
    expect(recommendedSpellChoices(parseBuilderChoicesResponse({}))).toBeNull()
  })

  it('fills every choice slot while preserving valid selections and skipping blocked refs', () => {
    const catalog = parseBuilderChoicesResponse({
      choices: {
        feature_option_choices: [{
          id: 'feature_choice:class:cleric:divine_order:divine_order_option',
          owner: 'class:cleric',
          feature_id: 'divine_order',
          choice_id: 'divine_order_option',
          name: 'Divine Order',
          count: 1,
          options: [
            { value: 'feature:divine_order_protector', name: 'Protector', available: true },
            { value: 'feature:divine_order_thaumaturge', name: 'Thaumaturge', available: true },
          ],
        }],
        skill_choices: [{
          id: 'feature_choice:class:rogue:expertise:expertise_skills',
          owner: 'class:rogue',
          feature_id: 'expertise',
          choice_id: 'expertise_skills',
          name: 'Expertise',
          count: 2,
          options: [
            { value: 'skill:stealth', name: 'Stealth', available: true },
            { value: 'skill:perception', name: 'Perception', available: true },
            { value: 'skill:arcana', name: 'Arcana', available: false },
          ],
        }],
        language_choices: [{
          id: 'feature_choice:class:rogue:thieves_cant:thieves_cant_language',
          owner: 'class:rogue',
          feature_id: 'thieves_cant',
          choice_id: 'thieves_cant_language',
          name: "Thieves' Cant",
          count: 1,
          options: [
            { value: 'language:elvish', name: 'Elvish', available: true },
            { value: 'language:goblin', name: 'Goblin', available: true },
          ],
        }],
      },
    })
    const slots = builderChoiceSlots(catalog)

    const merged = mergeRecommendedFeatureChoices(
      slots,
      [
        {
          owner: 'class:cleric',
          feature_id: 'divine_order',
          choice_id: 'divine_order_option',
          selected_refs: ['feature:divine_order_thaumaturge'],
        },
        {
          owner: 'class:rogue',
          feature_id: 'thieves_cant',
          choice_id: 'thieves_cant_language',
          selected_refs: ['language:elvish'],
        },
        {
          owner: 'class:cleric',
          feature_id: 'stale_slot',
          choice_id: 'stale',
          selected_refs: ['feature:divine_order_protector'],
        },
      ],
      ['language:elvish'],
    )

    expect(merged).toEqual([
      {
        owner: 'class:cleric',
        feature_id: 'divine_order',
        choice_id: 'divine_order_option',
        selected_refs: ['feature:divine_order_thaumaturge'],
      },
      {
        owner: 'class:rogue',
        feature_id: 'expertise',
        choice_id: 'expertise_skills',
        selected_refs: ['skill:stealth', 'skill:perception'],
      },
      {
        owner: 'class:rogue',
        feature_id: 'thieves_cant',
        choice_id: 'thieves_cant_language',
        selected_refs: ['language:goblin'],
      },
    ])

    expect(mergeRecommendedFeatureChoices([], [])).toBeUndefined()
  })
})
