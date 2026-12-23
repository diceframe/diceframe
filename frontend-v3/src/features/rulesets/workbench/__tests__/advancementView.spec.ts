import { describe, expect, it } from 'vitest'
import type { WorkbenchDraft } from '../draft'
import {
  abilityIncreaseComplete,
  abilityIncreaseProfile,
  abilityIncrements,
  advancementDraftKey,
  advancementRequirementStatus,
  allowedIncrementValues,
  autoIncrements,
  choiceKeyOf,
  hpState,
  isSupportedRequirement,
  metamagicReplaceState,
  readChoices,
  requirementKindOf,
  resolveAbilityProfile,
  selectFeatChoices,
  selectSingleChoices,
  setAbilityIncrement,
  setChoiceList,
  setHpMethod,
  setHpRoll,
  setMetamagicReplace,
  singleValue,
  toggleKnownForm,
  type AbilityIncreaseProfile,
} from '../advancementView'
import {
  freeCastRows,
  grantRows,
  setFreeCast,
  spellBaseline,
  spellLimits,
  spellSelection,
  spellStatus,
  toggleSpell,
} from '../advancementSpells'
import {
  featureBindOptions,
  featurePicks,
  featureRecord,
  featureReplaceSelection,
  featureReplaceState,
  featureStatus,
  setFeatureReplace,
  toggleFeatureOption,
} from '../advancementFeatures'
import {
  asiRequirement,
  featureRequirement,
  featRequirement,
  freeCastSpellRequirement,
  hpRequirement,
  knownFormsRequirement,
  metamagicReplaceRequirement,
  metamagicRequirement,
  poolRequirement,
  spellRequirement,
  subclassRequirement,
  unsupportedRequirement,
} from './advancementFixtures'
import type { Issue, Requirement } from '../types.gen'

function draft(choices: Record<string, unknown> = {}): WorkbenchDraft {
  return { locale: 'zh-CN', choices } as unknown as WorkbenchDraft
}

const BASE_PROFILE: AbilityIncreaseProfile = {
  points: 2,
  allowed: 'any',
  maximum: 20,
  pattern: '2_or_1_1',
  auto: null,
}

describe('advancementView single + status', () => {
  it('reads draft_key and choice key', () => {
    expect(advancementDraftKey(featRequirement())).toBe('choices.feat_ref')
    expect(choiceKeyOf(featRequirement())).toBe('feat_ref')
    expect(advancementDraftKey({ ...featRequirement(), payload: {} })).toBe('')
  })

  it('selects a single value without touching other choice keys', () => {
    const before = { choices: { other: 'x' }, class_ref: 'class:fighter' }
    const next = selectSingleChoices(featRequirement(), draft({ ...before.choices }), 'feat:asi')
    expect(next).toEqual({ other: 'x', feat_ref: 'feat:asi' })
    expect(singleValue(featRequirement(), { ...before, choices: next } as WorkbenchDraft)).toBe('feat:asi')
  })

  it('reconciles ability_score_increases when selecting a feat', () => {
    const feat = featRequirement()
    const asi = asiRequirement()
    const none = selectFeatChoices(feat, asi, draft({ ability_score_increases: { str: 2 } }), 'feat:grappler')
    expect(none.ability_score_increases).toBeUndefined()
    expect(none.feat_ref).toBe('feat:grappler')

    const auto = selectFeatChoices(feat, asi, draft(), 'feat:resilient')
    expect(auto.ability_score_increases).toEqual({ con: 1 })

    const kept = selectFeatChoices(feat, asi, draft({ ability_score_increases: { str: 2 } }), 'feat:asi')
    expect(kept.ability_score_increases).toEqual({ str: 2 })

    const cleared = selectFeatChoices(feat, asi, draft({ ability_score_increases: { str: 2 } }), 'feat:weapon_master')
    expect(cleared.ability_score_increases).toBeUndefined()
  })

  it('resolves the active ASI profile from feat facts before the slot payload', () => {
    const asi = asiRequirement()
    const feat = featRequirement()
    const slot = resolveAbilityProfile([feat, asi], draft({ feat_ref: 'feat:plain' }))
    expect(slot.status).toBe('profile')
    expect(slot.profile).toMatchObject({ points: 2, pattern: '2_or_1_1', allowed: 'any' })

    const explicitNone = resolveAbilityProfile([feat, asi], draft({ feat_ref: 'feat:grappler' }))
    expect(explicitNone.status).toBe('none')
    expect(explicitNone.profile).toBeNull()
    expect(abilityIncreaseProfile([feat, asi], draft({ feat_ref: 'feat:grappler' }))).toBeNull()

    const featProfile = abilityIncreaseProfile([feat, asi], draft({ feat_ref: 'feat:weapon_master' }))
    expect(featProfile).toMatchObject({ points: 1, pattern: '1', allowed: ['str', 'dex'] })

    const autoProfile = abilityIncreaseProfile([feat, asi], draft({ feat_ref: 'feat:resilient' }))
    expect(autoIncrements(autoProfile!)).toEqual({ con: 1 })
  })

  it('validates and applies increments', () => {
    expect(allowedIncrementValues(BASE_PROFILE)).toEqual([0, 1, 2])
    expect(allowedIncrementValues({ ...BASE_PROFILE, pattern: '1', points: 1 })).toEqual([0, 1])
    expect(setAbilityIncrement(BASE_PROFILE, { str: 2 }, 'dex', 1)).toBeNull()
    expect(setAbilityIncrement(BASE_PROFILE, {}, 'luck', 1)).toBeNull()
    expect(setAbilityIncrement(BASE_PROFILE, {}, 'str', 3)).toBeNull()
    expect(setAbilityIncrement({ ...BASE_PROFILE, pattern: '1', points: 1 }, {}, 'str', 2)).toBeNull()
    expect(setAbilityIncrement(BASE_PROFILE, {}, 'str', 2)).toEqual({ str: 2 })
    expect(setAbilityIncrement(BASE_PROFILE, { str: 2 }, 'str', 0)).toEqual({})
    expect(setAbilityIncrement(BASE_PROFILE, { str: 1 }, 'dex', 1)).toEqual({ str: 1, dex: 1 })
    expect(abilityIncrements(draft({ ability_score_increases: { str: 2, dex: 0, bogus: 1 } }))).toEqual({ str: 2 })

    expect(abilityIncreaseComplete(BASE_PROFILE, { str: 2 })).toBe(true)
    expect(abilityIncreaseComplete(BASE_PROFILE, { str: 1, dex: 1 })).toBe(true)
    expect(abilityIncreaseComplete(BASE_PROFILE, { str: 1 })).toBe(false)
    expect(abilityIncreaseComplete(BASE_PROFILE, { str: 2, dex: 1 })).toBe(false)
    expect(abilityIncreaseComplete(BASE_PROFILE, { str: 1, dex: 1, con: 1 })).toBe(false)
    expect(abilityIncreaseComplete({ ...BASE_PROFILE, allowed: ['str', 'dex'] }, { con: 2 })).toBe(false)
    expect(abilityIncreaseComplete({ ...BASE_PROFILE, points: 1, pattern: '1' }, { str: 1 })).toBe(true)
    expect(abilityIncreaseComplete({ ...BASE_PROFILE, points: 1, pattern: '1' }, { str: 1, dex: 1 })).toBe(false)
    expect(abilityIncreaseComplete({ ...BASE_PROFILE, points: 2, pattern: '1' }, { str: 1, dex: 1 })).toBe(false)
    expect(abilityIncreaseComplete({ ...BASE_PROFILE, points: 3 }, { str: 1, dex: 1, con: 1 })).toBe(false)
    const auto = { ...BASE_PROFILE, points: 1, pattern: '1', auto: { ability: 'con' as const, points: 1 } }
    expect(abilityIncreaseComplete(auto, { con: 1 })).toBe(true)
    expect(abilityIncreaseComplete(auto, { str: 1 })).toBe(false)
  })

  it('toggles known forms within the declared count', () => {
    const req = knownFormsRequirement()
    const one = toggleKnownForm(req, draft(), 'form:wolf')
    expect(one).toEqual({ known_form_refs: ['form:wolf'] })
    const two = toggleKnownForm(req, draft(one!), 'form:rat')
    expect(two).toEqual({ known_form_refs: ['form:wolf', 'form:rat'] })
    expect(toggleKnownForm(req, draft(two!), 'form:bear')).toBeNull()
    expect(toggleKnownForm(req, draft(two!), 'form:wolf')).toEqual({ known_form_refs: ['form:rat'] })
    expect(toggleKnownForm(req, draft({ known_form_refs: ['form:rat'] }), 'form:rat')).toEqual({})
    expect(setChoiceList(draft({ keep: 1 }), 'known_form_refs', [])).toEqual({ keep: 1 })
  })

  it('stores metamagic replacements only as complete pairs', () => {
    expect(metamagicReplaceState(draft())).toEqual({ drop: '', add: '' })
    expect(setMetamagicReplace(draft(), 'careful_spell', 'empowered_spell')).toEqual({
      metamagic_replace: { drop: 'careful_spell', add: 'empowered_spell' },
    })
    expect(setMetamagicReplace(draft({ metamagic_replace: { drop: 'a', add: 'b' } }), 'careful_spell', '')).toEqual({})
    expect(metamagicReplaceState(draft({ metamagic_replace: { drop: 'a', add: 'b' } }))).toEqual({ drop: 'a', add: 'b' })
  })

  it('handles HP method defaults, switches and rolls', () => {
    const req = hpRequirement()
    expect(hpState(req, draft())).toMatchObject({ method: 'fixed', complete: true, hitDie: 10, fixedHp: 6 })
    const rolled = setHpMethod(req, draft({ hp_method: 'fixed', hp_roll: 7 }), 'rolled')
    expect(rolled).toEqual({ hp_method: 'rolled', hp_roll: 7 })
    expect(setHpMethod(req, draft({ hp_method: 'fixed', hp_roll: 11 }), 'rolled')).toEqual({ hp_method: 'rolled' })
    const fixed = setHpMethod(req, draft({ hp_method: 'rolled', hp_roll: 7 }), 'fixed')
    expect(fixed).toEqual({ hp_method: 'fixed' })
    expect(setHpRoll(req, draft({ hp_method: 'rolled' }), 7)).toEqual({ hp_method: 'rolled', hp_roll: 7 })
    expect(setHpRoll(req, draft({ hp_method: 'rolled', hp_roll: 7 }), null)).toEqual({ hp_method: 'rolled' })
    expect(setHpRoll(req, { ...draft(), choices: {} } as WorkbenchDraft, 11)).toBeNull()
    expect(setHpRoll(req, draft(), 0)).toBeNull()
    expect(hpState(req, draft({ hp_method: 'rolled' })).complete).toBe(false)
    expect(hpState(req, draft({ hp_method: 'rolled', hp_roll: 7 })).complete).toBe(true)
    expect(hpState(req, draft({ hp_method: 'rolled', hp_roll: 11 })).complete).toBe(false)
  })

  it('computes requirement status and folds scoped issues', () => {
    const feat = featRequirement()
    expect(advancementRequirementStatus(feat, [feat], draft(), []).state).toBe('incomplete')
    expect(advancementRequirementStatus(feat, [feat], draft({ feat_ref: 'feat:locked' }), []).state).toBe('complete')
    const warning: Issue = { code: 'x', severity: 'warning', requirement_id: 'feat_ref', message: 'warn' }
    expect(advancementRequirementStatus(feat, [feat], draft({ feat_ref: 'feat:asi' }), [warning]))
      .toMatchObject({ state: 'warning', issues: [warning] })
    const error: Issue = { code: 'y', requirement_id: 'feat_ref', message: 'bad' }
    expect(advancementRequirementStatus(feat, [feat], draft({ feat_ref: 'feat:asi' }), [error]).state).toBe('error')

    const mit = metamagicRequirement()
    expect(advancementRequirementStatus(mit, [mit], draft({ metamagic_option_ids: ['a', 'b'] }), []).state).toBe('complete')
    expect(advancementRequirementStatus(mit, [mit], draft({ metamagic_option_ids: ['a'] }), []).state).toBe('incomplete')

    const mmr = metamagicReplaceRequirement()
    expect(advancementRequirementStatus(mmr, [mmr], draft(), []).state).toBe('complete')
    expect(advancementRequirementStatus(mmr, [mmr], draft({ metamagic_replace: { drop: 'a', add: 'b' } }), []).state).toBe('complete')

    const hp = hpRequirement()
    expect(advancementRequirementStatus(hp, [hp], draft({ hp_method: 'rolled' }), []).state).toBe('incomplete')
    expect(advancementRequirementStatus(hp, [hp], draft({ hp_method: 'rolled', hp_roll: 5 }), []).state).toBe('complete')

    const forms = knownFormsRequirement()
    expect(advancementRequirementStatus(forms, [forms], draft({ known_form_refs: ['a', 'b'] }), []).state).toBe('complete')

    const feature = featureRequirement()
    const picked = toggleFeatureOption(feature, draft(), 'feature:archery')
    expect(advancementRequirementStatus(feature, [feature], { ...draft(), choices: picked! } as WorkbenchDraft, []).state).toBe('complete')

    const sub = subclassRequirement()
    expect(advancementRequirementStatus(sub, [sub], draft({ subclass_ref: 'subclass:champion' }), []).state).toBe('complete')
  })

  it('classifies supported and unsupported requirements', () => {
    expect(requirementKindOf(subclassRequirement())).toBe('single')
    expect(requirementKindOf(featRequirement())).toBe('single')
    expect(requirementKindOf(asiRequirement())).toBe('asi')
    expect(requirementKindOf(spellRequirement())).toBe('spell')
    expect(requirementKindOf(featureRequirement())).toBe('feature')
    expect(requirementKindOf(metamagicRequirement())).toBe('metamagic')
    expect(requirementKindOf(metamagicReplaceRequirement())).toBe('metamagic_replace')
    expect(requirementKindOf(knownFormsRequirement())).toBe('known_forms')
    expect(requirementKindOf(hpRequirement())).toBe('hp')
    expect(requirementKindOf(unsupportedRequirement())).toBe('unsupported')
    expect(isSupportedRequirement(unsupportedRequirement())).toBe(false)
    const noSlot = { ...featureRequirement(), payload: { draft_key: 'choices.feature_choices' } }
    expect(requirementKindOf(noSlot)).toBe('unsupported')
    expect(requirementKindOf({ ...featRequirement(), kind: 'equipment' })).toBe('unsupported')
    expect(readChoices({ locale: 'zh-CN', choices: 'bad' } as unknown as WorkbenchDraft)).toEqual({})
  })
})

describe('advancementSpells', () => {
  const req = spellRequirement()

  it('reads baselines, limits and merged selection', () => {
    expect(spellBaseline({})).toEqual({ cantrip_refs: [], prepared_spell_refs: [], spellbook_refs: [] })
    const baseline = spellBaseline(req.payload!)
    expect(baseline.cantrip_refs).toHaveLength(3)
    expect(baseline.spellbook_refs).toEqual(['spell:magic_missile', 'spell:shield'])
    const limits = spellLimits(req.payload!)
    expect(limits).toMatchObject({ cantrips: 3, prepared: 2, spellbook: 3, cantripReplaceLimit: 1, replaceLimit: 1, spellbookAdditions: 1 })

    const bare = spellSelection(req, draft())
    expect(bare.cantrip_refs).toEqual(baseline.cantrip_refs)
    const partial = spellSelection(req, draft({ class_spell_choices: { prepared_spell_refs: ['spell:shield'] } }))
    expect(partial.prepared_spell_refs).toEqual(['spell:shield'])
    expect(partial.cantrip_refs).toEqual(baseline.cantrip_refs)
  })

  it('enforces cantrip counts and baseline replace limits', () => {
    expect(toggleSpell(req, draft(), 'cantrip', 'spell:ray_of_frost')).toBeNull()
    const removed = toggleSpell(req, draft(), 'cantrip', 'spell:fire_bolt')!
    const removedChoices = removed.class_spell_choices as Record<string, unknown>
    expect(removedChoices.cantrip_refs).toEqual(['spell:mage_hand', 'spell:light'])
    expect(toggleSpell(req, { locale: 'zh-CN', choices: removed } as WorkbenchDraft, 'cantrip', 'spell:mage_hand')).toBeNull()
    const added = toggleSpell(req, { locale: 'zh-CN', choices: removed } as WorkbenchDraft, 'cantrip', 'spell:ray_of_frost')
    expect((added!.class_spell_choices as Record<string, unknown>).cantrip_refs).toEqual(['spell:mage_hand', 'spell:light', 'spell:ray_of_frost'])
  })

  it('enforces prepared limits and spellbook membership', () => {
    const five = (choices: Record<string, unknown>): WorkbenchDraft => ({ locale: 'zh-CN', choices } as WorkbenchDraft)
    const bookOnly = { class_spell_choices: { spellbook_refs: ['spell:magic_missile', 'spell:shield', 'spell:detect_magic'] } }
    expect(toggleSpell(req, draft(bookOnly), 'prepared', 'spell:misty_step')).toBeNull()
    const prepared = toggleSpell(req, draft(bookOnly), 'prepared', 'spell:detect_magic')!
    expect((prepared.class_spell_choices as Record<string, unknown>).prepared_spell_refs)
      .toEqual(['spell:magic_missile', 'spell:detect_magic'])
    expect(toggleSpell(req, five(prepared), 'prepared', 'spell:shield')).toBeNull()
    const removed = toggleSpell(req, draft(), 'prepared', 'spell:magic_missile')!
    expect((removed.class_spell_choices as Record<string, unknown>).prepared_spell_refs).toEqual([])
    const notInBook = { class_spell_choices: { spellbook_refs: ['spell:shield'], prepared_spell_refs: [] } }
    expect(toggleSpell(req, draft(notInBook), 'prepared', 'spell:magic_missile')).toBeNull()
  })

  it('keeps baseline spellbook entries and cascades removals', () => {
    const withBook = {
      class_spell_choices: {
        spellbook_refs: ['spell:magic_missile', 'spell:shield', 'spell:detect_magic'],
        prepared_spell_refs: ['spell:magic_missile', 'spell:detect_magic'],
      },
    }
    expect(toggleSpell(req, draft(withBook), 'spellbook', 'spell:magic_missile')).toBeNull()
    const removed = toggleSpell(req, draft(withBook), 'spellbook', 'spell:detect_magic')!
    expect((removed.class_spell_choices as Record<string, unknown>).prepared_spell_refs).toEqual(['spell:magic_missile'])
    expect((removed.class_spell_choices as Record<string, unknown>).spellbook_refs)
      .toEqual(['spell:magic_missile', 'spell:shield'])
    const full = toggleSpell(
      req,
      draft({ class_spell_choices: { spellbook_refs: ['spell:magic_missile', 'spell:shield', 'spell:detect_magic'] } }),
      'spellbook',
      'spell:misty_step',
    )
    expect(full).toBeNull()
  })

  it('computes spell status including optional requirements', () => {
    const optional = freeCastSpellRequirement()
    expect(spellStatus(optional, draft())).toBe('complete')
    expect(spellStatus(spellRequirement({ required: false }), draft())).toBe('complete')
    expect(spellStatus(req, draft())).toBe('incomplete')
    const ready = {
      class_spell_choices: {
        cantrip_refs: ['spell:fire_bolt', 'spell:mage_hand', 'spell:light'],
        prepared_spell_refs: ['spell:magic_missile', 'spell:shield'],
        spellbook_refs: ['spell:magic_missile', 'spell:shield', 'spell:detect_magic'],
      },
    }
    expect(spellStatus(req, draft(ready))).toBe('complete')
    const missingBaseline = {
      class_spell_choices: {
        cantrip_refs: ['spell:fire_bolt', 'spell:mage_hand', 'spell:light'],
        prepared_spell_refs: ['spell:magic_missile', 'spell:detect_magic'],
        spellbook_refs: ['spell:magic_missile', 'spell:detect_magic', 'spell:shield'],
      },
    }
    expect(spellStatus(req, draft(missingBaseline))).toBe('complete')
    const preparedOutsideBook = {
      class_spell_choices: {
        cantrip_refs: ['spell:fire_bolt', 'spell:mage_hand', 'spell:light'],
        prepared_spell_refs: ['spell:magic_missile', 'spell:misty_step'],
        spellbook_refs: ['spell:magic_missile', 'spell:shield', 'spell:detect_magic'],
      },
    }
    expect(spellStatus(req, draft(preparedOutsideBook))).toBe('incomplete')
  })

  it('writes free-cast slots and reads grant rows', () => {
    const fc = freeCastSpellRequirement()
    expect(freeCastRows(fc)).toHaveLength(1)
    expect(freeCastRows(fc)[0]!.slot_id).toBe('slot_1')
    expect(grantRows(fc)).toEqual([{ slot_id: 'grant_1', feature_id: 'magic_initiate', count: 1 }])
    const chosen = setFreeCast(fc, draft(), 'slot_1', 'spell:light')!
    expect((chosen.class_spell_choices as Record<string, unknown>).free_cast).toEqual({ slot_1: { spell: 'spell:light' } })
    const cleared = setFreeCast(fc, { locale: 'zh-CN', choices: chosen } as WorkbenchDraft, 'slot_1', null)!
    expect((cleared.class_spell_choices as Record<string, unknown>).free_cast).toBeUndefined()
    expect(setFreeCast(fc, draft(), 'slot_fixed', 'spell:light')).toBeNull()
    expect(spellStatus(fc, draft(chosen))).toBe('complete')
  })
})

describe('advancementFeatures', () => {
  const feature = featureRequirement()
  const pool = poolRequirement()

  it('toggles plain options and enforces the slot count', () => {
    const one = toggleFeatureOption(feature, draft(), 'feature:archery')!
    expect(featurePicks(featureRecord(feature, { ...draft(), choices: one } as WorkbenchDraft))).toEqual([
      { ref: 'feature:archery', object_ref: '' },
    ])
    expect(toggleFeatureOption(feature, { ...draft(), choices: one } as WorkbenchDraft, 'feature:defense')).toBeNull()
    const removed = toggleFeatureOption(feature, { ...draft(), choices: one } as WorkbenchDraft, 'feature:archery')!
    expect(removed).toEqual({})
    expect(toggleFeatureOption(feature, draft(), 'feature:missing')).toBeNull()
    expect(featureStatus(feature, { ...draft(), choices: one } as WorkbenchDraft)).toBe('complete')
    expect(featureStatus(feature, draft())).toBe('incomplete')
  })

  it('requires a legal bound object for options with bind_options', () => {
    expect(featureBindOptions(pool.options![0]!)).toHaveLength(2)
    expect(toggleFeatureOption(pool, draft(), 'feature:agonizing_blast')).toBeNull()
    expect(toggleFeatureOption(pool, draft(), 'feature:agonizing_blast', 'spell:hex')).toBeNull()
    expect(toggleFeatureOption(pool, draft(), 'feature:agonizing_blast', 'spell:bogus')).toBeNull()
    const bound = toggleFeatureOption(pool, draft(), 'feature:agonizing_blast', 'spell:eldritch_blast')!
    expect((bound.feature_choices as Array<Record<string, unknown>>)[0]!.selected_refs).toEqual([
      { ref: 'feature:agonizing_blast', object_ref: 'spell:eldritch_blast' },
    ])
    const plain = toggleFeatureOption(pool, draft(), 'feature:repelling_blast', 'spell:eldritch_blast')
    expect(plain).toBeNull()
    expect(toggleFeatureOption(feature, draft(), 'feature:archery', 'spell:x')).toBeNull()
  })

  it('keeps records for distinct slots independent', () => {
    const first = toggleFeatureOption(feature, draft(), 'feature:archery')!
    const otherFeature = { ...feature, id: 'feature_choice:species:keen_senses:sense', payload: { ...feature.payload, slot: { owner: 'species', feature_id: 'keen_senses', choice_id: 'sense' } }, options: [{ ref: 'feature:darkvision', name: 'Darkvision' }] }
    const second = toggleFeatureOption(otherFeature, { locale: 'zh-CN', choices: first } as WorkbenchDraft, 'feature:darkvision')!
    expect(second.feature_choices).toHaveLength(2)
    const removed = toggleFeatureOption(otherFeature, { locale: 'zh-CN', choices: second } as WorkbenchDraft, 'feature:darkvision')!
    expect(removed.feature_choices).toHaveLength(1)
  })

  it('normalizes replace options and only stores complete legal pairs', () => {
    const state = featureReplaceState(pool)
    expect(state.count).toBe(1)
    expect(state.drop_options[0]).toMatchObject({ ref: 'feature:armor_of_shadows', name: 'Armor of Shadows' })
    expect(state.drop_options[1]).toMatchObject({ binding_name: 'Hex' })
    expect(featureReplaceState({ ...pool, payload: { draft_key: 'choices.feature_choices', replace: { count: 1, drop_options: ['feature:x'], add_options: ['feature:y'] } } }).drop_options[0]!.name).toBe('X')

    const partial = setFeatureReplace(pool, draft(), { drop: 'feature:armor_of_shadows', add: null })
    expect(partial.feature_choice_replace).toBeUndefined()
    const missingBind = setFeatureReplace(pool, draft(), { drop: 'feature:armor_of_shadows', add: 'feature:agonizing_blast' })
    expect(missingBind.feature_choice_replace).toBeUndefined()
    const pair = setFeatureReplace(pool, draft(), {
      drop: { ref: 'feature:pact_blade', object_ref: 'spell:hex' },
      add: { ref: 'feature:agonizing_blast', object_ref: 'spell:eldritch_blast' },
    })
    expect(pair.feature_choice_replace).toEqual({
      drop: { ref: 'feature:pact_blade', object_ref: 'spell:hex' },
      add: { ref: 'feature:agonizing_blast', object_ref: 'spell:eldritch_blast' },
    })
    expect(featureReplaceSelection({ locale: 'zh-CN', choices: pair } as WorkbenchDraft).drop).toEqual({ ref: 'feature:pact_blade', object_ref: 'spell:hex' })
    expect(setFeatureReplace(pool, { locale: 'zh-CN', choices: pair } as WorkbenchDraft, { drop: null, add: null }).feature_choice_replace).toBeUndefined()
    const base = toggleFeatureOption(pool, draft(), 'feature:repelling_blast')!
    expect(featureStatus(pool, { locale: 'zh-CN', choices: base } as WorkbenchDraft)).toBe('complete')
    const plainPair = setFeatureReplace(pool, { locale: 'zh-CN', choices: base } as WorkbenchDraft, { drop: 'feature:armor_of_shadows', add: 'feature:repelling_blast' })
    expect(featureStatus(pool, { locale: 'zh-CN', choices: plainPair } as WorkbenchDraft)).toBe('complete')
    const legacy = { ...pool, required: false, payload: { ...pool.payload, legacy: true, shortfall: 0 } } as Requirement
    expect(featureStatus(legacy, draft())).toBe('incomplete')
  })
})
