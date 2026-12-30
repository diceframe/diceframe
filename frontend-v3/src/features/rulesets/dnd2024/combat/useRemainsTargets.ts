import { computed, ref, watch, type Ref } from 'vue'
import type { RulesetCombatActor, RulesetCombatSpell, RulesetSceneObject } from '@/features/rulesets/contracts/playContract'
import { isAnimatableRemains, isReassertSummon } from './spellPayload'

export function useRemainsTargets(options: {
  spell: () => RulesetCombatSpell | null
  sceneObjects: () => RulesetSceneObject[] | undefined
  targets: () => RulesetCombatActor[]
  casterId: () => string
  selectedTargets: Ref<string[]>
  t: (key: string) => string
}) {
  const { t } = options
  const remainsMode = ref<'animate' | 'reassert'>('animate')
  const isRemainsSpell = computed(() => (
    options.spell()?.mode === 'summon' && options.spell()?.summon_kind === 'remains'
  ))

  function remainsObjectLabel(object: RulesetSceneObject): string {
    const kind = String(object.kind || '')
    const key = kind === 'remains.corpse'
      ? 'combatRemainsCorpse'
      : kind === 'remains.bones' ? 'combatRemainsBones' : 'combatRemainsOther'
    const source = object.id.replace(/^remains:/, '')
    return `${t(key)} · ${source}`
  }

  function toObjectTarget(object: RulesetSceneObject): RulesetCombatActor {
    return { actor_id: object.id, name: remainsObjectLabel(object), kind: 'scene_object' }
  }

  // Broad remains list kept for preserve spells (Gentle Repose also allows remains.other).
  const remainsObjectTargets = computed<RulesetCombatActor[]>(() => (
    (options.sceneObjects() || [])
      .filter(item => String(item.kind || '').startsWith('remains.'))
      .map(toObjectTarget)
  ))

  const animateTargets = computed<RulesetCombatActor[]>(() => (
    (options.sceneObjects() || [])
      .filter(item => isAnimatableRemains(item, options.spell()))
      .map(toObjectTarget)
  ))

  const reassertTargets = computed<RulesetCombatActor[]>(() => (
    (options.targets() || [])
      .filter(actor => isReassertSummon(actor, options.spell(), options.casterId()))
  ))

  watch(remainsMode, () => {
    options.selectedTargets.value = ['']
  })

  watch(() => options.spell()?.spell_ref, () => {
    remainsMode.value = 'animate'
  })

  return {
    isRemainsSpell,
    remainsMode,
    remainsObjectTargets,
    animateTargets,
    reassertTargets,
  }
}
