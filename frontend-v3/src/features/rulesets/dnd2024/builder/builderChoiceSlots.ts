import type { BuilderChoiceSlot, BuilderChoicesCatalog } from './builderTypes'

/** Every creation-time choice slot the builder step renders, in display order. */
export function builderChoiceSlots(catalog: BuilderChoicesCatalog): BuilderChoiceSlot[] {
  return [
    ...catalog.invocation_choices,
    ...catalog.feature_option_choices,
    ...catalog.skill_choices,
    ...catalog.language_choices,
  ]
}

export type BuilderFeatureChoiceRecord = {
  owner: string
  feature_id: string
  choice_id: string
  selected_refs: Array<string | { ref: string; object_ref?: string }>
}

export function choiceSlotKey(
  slot: Pick<BuilderChoiceSlot, 'owner' | 'feature_id' | 'choice_id'>,
): string {
  return `${slot.owner}|${slot.feature_id}|${slot.choice_id}`
}

function choiceRefOf(item: string | { ref: string }): string {
  return typeof item === 'string' ? item : item.ref
}

/**
 * Fill every creation-time choice slot (invocations, class feature branches,
 * expertise and language slots) with default selections. Selections already
 * stored for a slot are preserved when they still match the offered options;
 * missing or stale slots are filled from the first available options.
 * `blockedRefs` lets a sibling patch (e.g. the language picker) reserve refs
 * that must not be duplicated by a recommended pick.
 */
export function mergeRecommendedFeatureChoices(
  slots: readonly BuilderChoiceSlot[],
  existing: unknown,
  blockedRefs: readonly string[] = [],
): BuilderFeatureChoiceRecord[] | undefined {
  const records = (Array.isArray(existing) ? existing : []).filter(
    (row): row is BuilderFeatureChoiceRecord =>
      Boolean(row) && typeof row === 'object'
      && typeof (row as BuilderFeatureChoiceRecord).owner === 'string'
      && typeof (row as BuilderFeatureChoiceRecord).feature_id === 'string'
      && typeof (row as BuilderFeatureChoiceRecord).choice_id === 'string'
      && Array.isArray((row as BuilderFeatureChoiceRecord).selected_refs),
  )
  const byKey = new Map(records.map(record => [choiceSlotKey(record), record]))
  const used = new Set<string>(blockedRefs)
  const merged: BuilderFeatureChoiceRecord[] = []
  for (const slot of slots) {
    const available = slot.options.filter(option =>
      option.available !== false && !used.has(option.value)
      && (!option.bind_options?.length || option.bind_options.some(bind => bind.available !== false)),
    )
    const prior = byKey.get(choiceSlotKey(slot))
    let selected: BuilderFeatureChoiceRecord['selected_refs'] = []
    if (
      prior
      && prior.selected_refs.length === slot.count
      && new Set(prior.selected_refs.map(choiceRefOf)).size === slot.count
      && prior.selected_refs.every(item => {
        const option = available.find(candidate => candidate.value === choiceRefOf(item))
        if (!option) return false
        const bound = typeof item === 'string' ? undefined : item.object_ref
        return option.bind_options?.length
          ? option.bind_options.some(bind => bind.value === bound && bind.available !== false)
          : !bound
      })
    ) {
      selected = prior.selected_refs.map(item => (
        typeof item === 'string' ? item : { ...item }
      ))
    } else {
      const picks = available
        .slice(0, slot.count)
        .map(option => {
          const bind = option.bind_options?.find(entry => entry.available !== false)?.value
          return bind ? { ref: option.value, object_ref: bind } : option.value
        })
      if (picks.length === slot.count) selected = picks
    }
    for (const item of selected) used.add(choiceRefOf(item))
    if (selected.length) {
      merged.push({
        owner: slot.owner,
        feature_id: slot.feature_id,
        choice_id: slot.choice_id,
        selected_refs: selected,
      })
    }
  }
  return merged.length ? merged : undefined
}

function spellRef(id: string): string {
  return id.startsWith('spell:') ? id : `spell:${id}`
}

/**
 * Turn the server's recommended spell ids into a `class_spell_choices` patch,
 * topping up cantrips/prepared spells to the current required counts. Choosing
 * a class branch (Divine Order: Thaumaturge, Primal Order: Magician) raises
 * the cantrip count while the class-level recommendation stays at the base
 * amount, so a straight copy would leave the draft one cantrip short.
 */
export function recommendedSpellChoices(
  catalog: BuilderChoicesCatalog,
): Record<string, unknown> | null {
  const rec = catalog.recommended_class_spells
  const spells = catalog.class_spells
  if (!rec || !spells) return null
  const next: Record<string, unknown> = {}
  const fill = (
    raw: unknown,
    need: number,
    pool: ReadonlyArray<{ ref: string }>,
  ): string[] | null => {
    if (!Array.isArray(raw)) return null
    const refs = raw.map(id => spellRef(String(id)))
    for (const option of pool) {
      if (refs.length >= need) break
      if (!refs.includes(option.ref)) refs.push(option.ref)
    }
    return refs
  }
  const cantrips = fill(rec.cantrip_ids, spells.requirements.cantrip_count, spells.cantrips)
  if (cantrips) next.cantrip_refs = cantrips
  if (Array.isArray(rec.spellbook_ids)) {
    next.spellbook_refs = rec.spellbook_ids.map(id => spellRef(String(id)))
  }
  const spellbook = Array.isArray(next.spellbook_refs) ? (next.spellbook_refs as string[]) : []
  const preparedPool = spells.requirements.spellbook_minimum > 0
    ? spells.leveled_spells.filter(option => spellbook.includes(option.ref))
    : spells.leveled_spells
  const prepared = fill(
    rec.prepared_spell_ids,
    spells.requirements.prepared_spell_count,
    preparedPool,
  )
  if (prepared) next.prepared_spell_refs = prepared
  return Object.keys(next).length ? next : null
}
