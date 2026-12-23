import type { PlanOption, Requirement } from '../types.gen'

export function option(ref: string, name: string, extra: Partial<PlanOption> = {}): PlanOption {
  return { ref, name, ...extra }
}

export function subclassRequirement(over: Partial<Requirement> = {}): Requirement {
  return {
    id: 'subclass_ref',
    kind: 'subclass',
    title: 'Subclass',
    required: true,
    min_selections: 1,
    max_selections: 1,
    options: [
      option('subclass:champion', 'Champion'),
      option('subclass:battle_master', 'Battle Master'),
    ],
    payload: { draft_key: 'choices.subclass_ref' },
    ...over,
  }
}

export function featRequirement(over: Partial<Requirement> = {}): Requirement {
  return {
    id: 'feat_ref',
    kind: 'feat',
    title: 'Feat',
    required: true,
    min_selections: 1,
    max_selections: 1,
    options: [
      option('feat:asi', 'Ability Score Improvement', {
        facts: { ability_increase: { points: 2, allowed: 'any', maximum: 20, pattern: '2_or_1_1', auto: null } },
      }),
      option('feat:resilient', 'Resilient', {
        facts: { ability_increase: { points: 1, allowed: ['con'], maximum: 20, pattern: '1', auto: { ability: 'con', points: 1 } } },
      }),
      option('feat:grappler', 'Grappler', { facts: { ability_increase: null } }),
      option('feat:weapon_master', 'Weapon Master', { facts: { ability_increase: { points: 1, allowed: ['str', 'dex'], maximum: 20, pattern: '1', auto: null } } }),
      option('feat:plain', 'Plain Feat', { facts: {} }),
      option('feat:locked', 'Locked Feat', {
        available: false,
        unavailable_reasons: [{ code: 'already_owned', severity: 'warning', message: 'Already owned' }],
      }),
    ],
    payload: { draft_key: 'choices.feat_ref' },
    ...over,
  }
}

export function asiRequirement(over: Partial<Requirement> = {}): Requirement {
  return {
    id: 'ability_score_increases',
    kind: 'asi',
    title: 'Ability Score Improvements',
    required: true,
    min_selections: 2,
    max_selections: 2,
    options: ['str', 'dex', 'con', 'int', 'wis', 'cha'].map((key) => option(key, key.toUpperCase())),
    payload: {
      draft_key: 'choices.ability_score_increases',
      total: 2,
      allowed: 'any',
      maximum_score: 20,
      pattern: '2_or_1_1',
      auto: null,
    },
    ...over,
  }
}

export function spellRequirement(over: Partial<Requirement> = {}): Requirement {
  return {
    id: 'class_spell_choices',
    kind: 'spell',
    title: 'Spells',
    required: true,
    min_selections: 0,
    max_selections: null,
    options: [
      option('spell:fire_bolt', 'Fire Bolt', { facts: { level: 0 } }),
      option('spell:mage_hand', 'Mage Hand', { facts: { level: 0 } }),
      option('spell:light', 'Light', { facts: { level: 0 } }),
      option('spell:ray_of_frost', 'Ray of Frost', { facts: { level: 0 } }),
      option('spell:magic_missile', 'Magic Missile', { facts: { level: 1 } }),
      option('spell:shield', 'Shield', { facts: { level: 1 } }),
      option('spell:detect_magic', 'Detect Magic', { facts: { level: 1 } }),
      option('spell:misty_step', 'Misty Step', { facts: { level: 2 } }),
    ],
    payload: {
      draft_key: 'choices.class_spell_choices',
      cantrip_count: 3,
      prepared_spell_count: 2,
      slot_profile: 'spellbook',
      spellbook_minimum: 2,
      spellbook_additions: 1,
      maximum_spell_level: 2,
      cantrip_replace_limit: 1,
      replace_limit: 1,
      previous_lists: {
        cantrip_refs: ['spell:fire_bolt', 'spell:mage_hand', 'spell:light'],
        prepared_spell_refs: ['spell:magic_missile'],
        spellbook_refs: ['spell:magic_missile', 'spell:shield'],
      },
    },
    ...over,
  }
}

export function freeCastSpellRequirement(over: Partial<Requirement> = {}): Requirement {
  return {
    id: 'class_spell_choices',
    kind: 'spell',
    title: 'Spells',
    required: false,
    min_selections: 0,
    max_selections: null,
    options: [
      option('spell:ray_of_frost', 'Ray of Frost', { facts: { level: 0 } }),
      option('spell:light', 'Light', { facts: { level: 0 } }),
      option('spell:magic_missile', 'Magic Missile', { facts: { level: 1 } }),
    ],
    payload: {
      draft_key: 'choices.class_spell_choices',
      cantrip_count: 0,
      prepared_spell_count: 0,
      slot_profile: 'list',
      cantrip_replace_limit: 0,
      replace_limit: 0,
      previous_lists: { cantrip_refs: [], prepared_spell_refs: [], spellbook_refs: [] },
      free_cast_slots: [
        {
          slot_id: 'slot_1',
          feature_id: 'magic_initiate',
          spell_level: 0,
          spell_ref: 'spell:ray_of_frost',
          source: 'chosen',
          options: [
            { ref: 'spell:ray_of_frost', name: 'Ray of Frost', level: 0 },
            { ref: 'spell:light', name: 'Light', level: 0 },
          ],
        },
        {
          slot_id: 'slot_fixed',
          feature_id: 'fixed_feature',
          spell_level: 1,
          spell_ref: 'spell:magic_missile',
          source: 'fixed',
          options: [],
        },
      ],
      grant_slots: [{ slot_id: 'grant_1', feature_id: 'magic_initiate', count: 1 }],
    },
    ...over,
  }
}

export function featureRequirement(over: Partial<Requirement> = {}): Requirement {
  return {
    id: 'feature_choice:class:fighting_style:style',
    kind: 'feature_option',
    title: 'Fighting Style',
    required: true,
    min_selections: 1,
    max_selections: 1,
    options: [
      option('feature:archery', 'Archery'),
      option('feature:defense', 'Defense'),
      option('feature:dueling', 'Dueling'),
    ],
    payload: {
      draft_key: 'choices.feature_choices',
      slot: { owner: 'class', feature_id: 'fighting_style', choice_id: 'style' },
      count: 1,
      required: true,
    },
    ...over,
  }
}

export function poolRequirement(over: Partial<Requirement> = {}): Requirement {
  return {
    id: 'feature_choice:class:invocations:invocation',
    kind: 'feature_option',
    title: 'Eldritch Invocations',
    required: true,
    min_selections: 1,
    max_selections: 1,
    options: [
      option('feature:agonizing_blast', 'Agonizing Blast', {
        facts: {
          bind_options: [
            { value: 'spell:eldritch_blast', name: 'Eldritch Blast', available: true, unavailable_reasons: [] },
            { value: 'spell:hex', name: 'Hex', available: false, unavailable_reasons: [{ code: 'already_bound', severity: 'warning', message: 'Already bound' }] },
          ],
        },
      }),
      option('feature:repelling_blast', 'Repelling Blast'),
      option('feature:pact_tome', 'Pact of the Tome', {
        facts: {
          bind_options: [
            { value: 'spell:guidance', name: 'Guidance', available: true, unavailable_reasons: [] },
          ],
        },
      }),
    ],
    payload: {
      draft_key: 'choices.feature_choices',
      slot: { owner: 'class', feature_id: 'invocations', choice_id: 'invocation' },
      count: 1,
      required: true,
      total: 3,
      owned: 1,
      shortfall: 1,
      replace: {
        count: 1,
        drop_options: [
          { ref: 'feature:armor_of_shadows', object_ref: null, name: 'Armor of Shadows' },
          { ref: 'feature:pact_blade', object_ref: 'spell:hex', name: 'Pact of the Blade', binding_name: 'Hex' },
        ],
        add_options: [
          { ref: 'feature:agonizing_blast', object_ref: null, name: 'Agonizing Blast' },
          { ref: 'feature:pact_tome', object_ref: null, name: 'Pact of the Tome' },
        ],
      },
    },
    ...over,
  }
}

export function metamagicRequirement(over: Partial<Requirement> = {}): Requirement {
  return {
    id: 'metamagic_option_ids',
    kind: 'choice',
    title: 'Metamagic',
    required: true,
    min_selections: 2,
    max_selections: 2,
    options: [
      option('careful_spell', 'Careful Spell'),
      option('distant_spell', 'Distant Spell'),
      option('quickened_spell', 'Quickened Spell'),
    ],
    payload: { draft_key: 'choices.metamagic_option_ids', count: 2 },
    ...over,
  }
}

export function metamagicReplaceRequirement(over: Partial<Requirement> = {}): Requirement {
  return {
    id: 'metamagic_replace',
    kind: 'choice',
    title: 'Replace a Metamagic option',
    required: false,
    min_selections: 0,
    max_selections: 1,
    options: [
      option('empowered_spell', 'Empowered Spell'),
      option('twinned_spell', 'Twinned Spell'),
    ],
    payload: {
      draft_key: 'choices.metamagic_replace',
      known: ['careful_spell', 'quickened_spell'],
      known_options: [
        { value: 'careful_spell', name: 'Careful Spell' },
        { value: 'quickened_spell', name: 'Quickened Spell' },
      ],
    },
    ...over,
  }
}

export function knownFormsRequirement(over: Partial<Requirement> = {}): Requirement {
  return {
    id: 'known_form_refs',
    kind: 'choice',
    title: 'Known Wild Shapes',
    required: true,
    min_selections: 2,
    max_selections: 2,
    options: [
      option('form:wolf', 'Wolf', { facts: { cr: '0.25' } }),
      option('form:rat', 'Rat', { facts: { cr: '0' } }),
      option('form:bear', 'Bear', { facts: { cr: '1' } }),
    ],
    payload: { draft_key: 'choices.known_form_refs', count: 2 },
    ...over,
  }
}

export function hpRequirement(over: Partial<Requirement> = {}): Requirement {
  return {
    id: 'hp_method',
    kind: 'choice',
    title: 'Hit points',
    required: true,
    min_selections: 1,
    max_selections: 1,
    options: [
      option('fixed', 'Fixed (average)'),
      option('rolled', 'Roll hit die'),
    ],
    payload: {
      draft_key: 'choices.hp_method',
      roll_draft_key: 'choices.hp_roll',
      hit_die: 10,
      fixed_hp_per_level: 6,
      min_roll: 1,
      default_ref: 'fixed',
    },
    ...over,
  }
}

export function unsupportedRequirement(over: Partial<Requirement> = {}): Requirement {
  return {
    id: 'mystery',
    kind: 'choice',
    title: 'Mystery',
    required: true,
    min_selections: 1,
    options: [option('a', 'A')],
    payload: { draft_key: 'choices.mystery' },
    ...over,
  }
}
