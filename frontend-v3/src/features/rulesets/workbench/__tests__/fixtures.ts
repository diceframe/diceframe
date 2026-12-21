import type { BuilderChoices } from '../choices'
import type {
  CharacterSheetProjection,
  Issue,
  PlanOption,
  Requirement,
  SheetDiff,
  SheetSection,
} from '../types.gen'

function section(raw: SheetSection): SheetSection {
  return raw
}

/** Full caster sample: every section kind, empty persona, mixed availability of counts. */
export function mageProjection(): CharacterSheetProjection {
  return {
    sections: [
      section({
        id: 'identity',
        kind: 'identity',
        title: 'Identity',
        counts: { filled: 2, empty: 1 },
        entries: [
          { id: 'name', label: 'Name', value: 'Mira' },
          { id: 'species', label: 'Species', value: 'Elf' },
        ],
        empty_slots: [{ id: 'background', label: 'Background', requirement_id: 'background_choice' }],
      }),
      section({
        id: 'abilities',
        kind: 'abilities',
        title: 'Ability Scores',
        counts: { filled: 6, empty: 0 },
        entries: [
          { id: 'ability:str', label: 'Strength', value: '8' },
          { id: 'ability:dex', label: 'Dexterity', value: '14' },
          { id: 'ability:con', label: 'Constitution', value: '13' },
          { id: 'ability:int', label: 'Intelligence', value: '15' },
          { id: 'ability:wis', label: 'Wisdom', value: '12' },
          { id: 'ability:cha', label: 'Charisma', value: '10' },
        ],
      }),
      section({
        id: 'skills',
        kind: 'skills',
        title: 'Skills',
        counts: { filled: 1, empty: 1 },
        entries: [
          { id: 'skill:arcana', label: 'Arcana', value: 'Proficient', detail: '+2', source_ref: 'skill:arcana' },
        ],
        empty_slots: [{ id: 'skill:open', label: 'Add a skill', requirement_id: 'class_skills' }],
      }),
      section({
        id: 'features',
        kind: 'features',
        title: 'Features',
        counts: { filled: 1, empty: 0 },
        entries: [
          { id: 'feature:spellcasting', label: 'Spellcasting', value: 'Level 1', automation_level: 'guided' },
        ],
      }),
      section({
        id: 'spells',
        kind: 'spells',
        title: 'Spells',
        counts: { filled: 2, empty: 1 },
        entries: [
          {
            id: 'spell:fire_bolt',
            label: 'Fire Bolt',
            value: 'Cantrip',
            detail: '1d10 fire damage',
            automation_level: 'deterministic',
          },
          {
            id: 'spell:shield',
            label: 'Shield',
            value: 'Level 1',
            automation_level: 'guided',
          },
        ],
        empty_slots: [{ id: 'spell:open', label: 'Add a spell', requirement_id: 'cantrips' }],
      }),
      section({
        id: 'equipment',
        kind: 'equipment',
        title: 'Equipment',
        counts: { filled: 1, empty: 0 },
        entries: [{ id: 'equipment:scholar', label: "Scholar's Pack", value: 'Selected' }],
      }),
      section({
        id: 'persona',
        kind: 'persona',
        title: 'Persona',
        counts: { filled: 0, empty: 2 },
        entries: [],
        empty_slots: [
          { id: 'persona:personality', label: 'Personality', requirement_id: 'persona' },
          { id: 'persona:ideals', label: 'Ideals', requirement_id: 'persona' },
        ],
      }),
    ],
  }
}

/** Non-caster sample: the projection has no spells section at all. */
export function fighterProjection(): CharacterSheetProjection {
  return {
    sections: mageProjection().sections.filter((row) => row.kind !== 'spells'),
  }
}

/** Projection that keeps a spells section but marks it unavailable with a reason. */
export function unavailableSpellsProjection(): CharacterSheetProjection {
  const sections = mageProjection().sections.map((row) => {
    if (row.kind !== 'spells') return row
    return {
      ...row,
      availability: 'unavailable' as const,
      counts: { filled: 0, empty: 0 },
      entries: [],
      empty_slots: [{ id: 'spells:unavailable', label: 'Spells', reason: 'This class cannot cast spells.' }],
    }
  })
  return { sections }
}

export function spellOptions(): PlanOption[] {
  return [
    {
      ref: 'spell:fire_bolt',
      name: 'Fire Bolt',
      description: 'Hurl a mote of fire at a creature or object within range.',
      source_ref: 'spell:fire_bolt',
      automation_level: 'deterministic',
    },
    {
      ref: 'spell:mage_hand',
      name: 'Mage Hand',
      description: 'A spectral, floating hand appears at a point you choose.',
      source_ref: 'spell:mage_hand',
      automation_level: 'guided',
    },
    {
      ref: 'spell:light',
      name: 'Light',
      description: 'You touch one object, and it sheds bright light.',
      source_ref: 'spell:light',
      automation_level: 'reference',
    },
  ]
}

export function cantripsRequirement(): Requirement {
  return {
    id: 'cantrips',
    kind: 'spell',
    title: 'Cantrips',
    description: 'Choose your cantrips.',
    guidance: 'Pick at least one.',
    required: true,
    default_layer: 'guided',
    min_selections: 1,
    max_selections: 3,
    total_options: 3,
    recommended_refs: ['spell:fire_bolt'],
    default_refs: ['spell:fire_bolt'],
    options: spellOptions(),
    payload: { draft_key: 'class_spell_choices.cantrip_refs' },
  }
}

export function equipmentRequirement(): Requirement {
  return {
    id: 'equipment',
    kind: 'equipment',
    title: 'Equipment Package',
    required: true,
    default_layer: 'guided',
    min_selections: 1,
    max_selections: 1,
    total_options: 2,
    default_refs: ['equipment_package:scholar'],
    options: [
      { ref: 'equipment_package:scholar', name: "Scholar's Pack", automation_level: 'deterministic' },
      { ref: 'equipment_package:explorer', name: "Explorer's Pack", automation_level: 'guided' },
    ],
    payload: { draft_key: 'equipment_package_ref' },
  }
}

export function speciesChoiceRequirement(): Requirement {
  return {
    id: 'species_choice:elf_language',
    kind: 'choice',
    title: 'Elf Language',
    required: true,
    default_layer: 'guided',
    min_selections: 1,
    max_selections: 1,
    total_options: 2,
    options: [
      { ref: 'language:elvish', name: 'Elvish' },
      { ref: 'language:dwarvish', name: 'Dwarvish' },
    ],
    payload: { draft_key: 'species_choice_answers', choice_id: 'elf_language' },
  }
}

export function classSkillsRequirement(): Requirement {
  return {
    id: 'class_skills',
    kind: 'skill',
    title: 'Class Skills',
    required: true,
    default_layer: 'guided',
    min_selections: 2,
    max_selections: 2,
    total_options: 4,
    recommended_refs: ['skill:arcana'],
    options: [
      { ref: 'skill:arcana', name: 'Arcana', automation_level: 'deterministic' },
      { ref: 'skill:history', name: 'History', automation_level: 'guided' },
      { ref: 'skill:investigation', name: 'Investigation', automation_level: 'guided' },
      {
        ref: 'skill:sleight_of_hand',
        name: 'Sleight of Hand',
        available: false,
        unavailable_reasons: [{ code: 'option_unavailable', message: 'Not offered by this class.' }],
      },
    ],
    payload: { draft_key: 'class_skill_refs' },
  }
}

export const POINT_BUY_COSTS: Record<string, number> = {
  '8': 0,
  '9': 1,
  '10': 2,
  '11': 3,
  '12': 4,
  '13': 5,
  '14': 7,
  '15': 9,
}

export function abilitiesRequirement(): Requirement {
  return {
    id: 'abilities',
    kind: 'abilities',
    title: 'Ability Scores',
    required: true,
    default_layer: 'guided',
    abilities: {
      methods: [
        { id: 'standard_array', automation_level: 'deterministic', values: [15, 14, 13, 12, 10, 8] },
        { id: 'point_buy', automation_level: 'guided', budget: 27, costs: { ...POINT_BUY_COSTS } },
        {
          id: 'rolled',
          automation_level: 'guided',
          roll: { formula: '4d6kh3', count: 6, modes: ['roll', 'manual'] },
        },
      ],
      default_method: 'standard_array',
      manual_min: 3,
      manual_max: 18,
      recommended_values: { str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 },
    },
  }
}

export function personaRequirement(): Requirement {
  return {
    id: 'persona',
    kind: 'persona',
    title: 'Persona',
    required: false,
    default_layer: 'guided',
    persona: {
      slots: [
        { key: 'personality', label: 'Personality', limit: 10, required: false },
        { key: 'ideals', label: 'Ideals', limit: 8, required: false },
      ],
      total_limit: 16,
      suggestions: [
        { slot: 'personality', text: 'Curious', source_ref: 'original:suggestion:curious' },
        { slot: 'ideals', text: 'Knowledge', source_ref: 'original:suggestion:knowledge' },
        { slot: 'ideals', text: 'Power', source_ref: 'original:suggestion:power' },
      ],
    },
  }
}

export function nameRequirement(): Requirement {
  return {
    id: 'character_name',
    kind: 'text',
    title: 'Name',
    required: true,
    default_layer: 'guided',
    payload: { draft_key: 'name' },
  }
}

export function readonlyRequirement(): Requirement {
  return {
    id: 'asi_readonly',
    kind: 'asi',
    title: 'Ability Score Improvement',
    required: true,
    default_layer: 'guided',
    min_selections: 1,
    max_selections: 1,
    options: [{ ref: 'asi:str', name: 'Strength +2' }],
    payload: {},
  }
}

export function mageDiff(): SheetDiff {
  return {
    entries: [
      { change: 'added', section_id: 'spells', entry_id: 'spell:shield', label: 'Shield', after: 'Level 1' },
      {
        change: 'changed',
        section_id: 'identity',
        entry_id: 'name',
        label: 'Name',
        before: 'Mira',
        after: 'Mira Vale',
      },
      { change: 'removed', section_id: 'equipment', entry_id: 'equipment:old', label: 'Old Pack', before: 'Old Pack' },
    ],
  }
}

export const abilityErrorIssue: Issue = {
  code: 'ability_roll_required',
  severity: 'error',
  requirement_id: 'abilities',
  field: 'ability_roll',
}

export const personaWarningIssue: Issue = {
  code: 'persona_over_limit',
  severity: 'warning',
  field: 'persona.personality',
  params: { limit: 10, actual: 12 },
}

export const draftInvalidIssue: Issue = {
  code: 'draft_invalid',
  severity: 'error',
  field: 'base_abilities',
}

export const infoIssue: Issue = {
  code: 'option_unavailable',
  severity: 'info',
  requirement_id: 'cantrips',
}

export function identityChoices(): BuilderChoices {
  return {
    species: [
      {
        ref: 'species:elf',
        name: 'Elf',
        summary: 'Graceful folk attuned to magic.',
        sourceRef: 'species:elf',
        automationLevel: 'guided',
      },
      {
        ref: 'species:dwarf',
        name: 'Dwarf',
        summary: 'Sturdy folk of stone and forge.',
        sourceRef: 'species:dwarf',
        automationLevel: 'guided',
      },
    ],
    classes: [
      {
        ref: 'class:mage',
        name: 'Mage',
        summary: 'A scholarly arcane caster.',
        sourceRef: 'class:mage',
        automationLevel: 'guided',
      },
      {
        ref: 'class:fighter',
        name: 'Fighter',
        summary: 'A master of weapons and armor.',
        sourceRef: 'class:fighter',
        automationLevel: 'deterministic',
      },
    ],
    backgrounds: [
      {
        ref: 'background:scholar',
        name: 'Scholar',
        summary: 'A seeker of knowledge.',
        sourceRef: 'background:scholar',
        automationLevel: 'guided',
      },
    ],
  }
}
