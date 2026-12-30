export const SCHOOL_KEYS: Record<string, string> = {
  abjuration: 'fieldSchoolAbjuration',
  conjuration: 'fieldSchoolConjuration',
  divination: 'fieldSchoolDivination',
  enchantment: 'fieldSchoolEnchantment',
  evocation: 'fieldSchoolEvocation',
  illusion: 'fieldSchoolIllusion',
  necromancy: 'fieldSchoolNecromancy',
  transmutation: 'fieldSchoolTransmutation',
}

export const DECLARATION_KIND_KEYS: Record<string, string> = {
  creature: 'fieldAdjudicationKindCreature',
  object: 'fieldAdjudicationKindObject',
  place: 'fieldAdjudicationKindPlace',
  casting_time: 'fieldAdjudicationKindCastingTime',
  other: 'fieldAdjudicationKindOther',
}

export function autoFactSlotKey(slot: string): string {
  if (slot === 'scene.light_sources') return 'fieldAdjudicationFactLight'
  if (slot === 'scene.ambient_light') return 'fieldAdjudicationFactAmbientLight'
  if (slot === 'scene.object_effects') return 'fieldGmFactKindObjectEffects'
  if (slot === 'scene.area_effects') return 'fieldGmFactKindAreaEffects'
  if (slot.endsWith('long_effect')) return 'fieldAdjudicationFactLongEffect'
  return ''
}
