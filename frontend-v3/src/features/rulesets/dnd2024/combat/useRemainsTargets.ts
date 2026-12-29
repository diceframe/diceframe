import { computed, type Ref } from 'vue'
import type { RulesetCombatActor, RulesetCombatSpell, RulesetSceneObject } from '@/features/rulesets/contracts/playContract'
import { remainsObjectKind, remainsTargetKind } from './spellPayload'

export function useRemainsTargets(options: {
  spell: () => RulesetCombatSpell | null
  sceneObjects: () => RulesetSceneObject[] | undefined
  targets: () => RulesetCombatActor[]
  selectedTargets: Ref<string[]>
  t: (key: string) => string
}) {
  const { t } = options
  const isRemainsSpell = computed(() => (
    options.spell()?.mode === 'summon' && options.spell()?.summon_kind === 'remains'
  ))

  const sceneObjectById = computed(() => {
    const map = new Map<string, RulesetSceneObject>()
    for (const item of options.sceneObjects() || []) {
      if (item && typeof item.id === 'string' && item.id) map.set(item.id, item)
    }
    return map
  })

  function remainsObjectLabel(object: RulesetSceneObject): string {
    const kind = String(object.kind || '')
    const key = kind === 'remains.corpse'
      ? 'combatRemainsCorpse'
      : kind === 'remains.bones' ? 'combatRemainsBones' : 'combatRemainsOther'
    const source = object.id.replace(/^remains:/, '')
    return `${t(key)} · ${source}`
  }

  const remainsObjectTargets = computed<RulesetCombatActor[]>(() => (
    (options.sceneObjects() || [])
      .filter(item => remainsObjectKind(item) === 'animate')
      .map(item => ({
        actor_id: item.id,
        name: remainsObjectLabel(item),
        kind: 'scene_object',
      }))
  ))

  function remainsKindOf(id: string): '' | 'animate' | 'reassert' {
    const object = sceneObjectById.value.get(id)
    if (object) return remainsObjectKind(object)
    const actor = options.targets().find(item => item.actor_id === id)
    return remainsTargetKind(actor)
  }

  const remainsKind = computed<'' | 'animate' | 'reassert'>(() => {
    if (!isRemainsSpell.value) return ''
    const ids = options.selectedTargets.value.filter(Boolean)
    if (!ids.length) return ''
    const kinds = new Set(ids.map(remainsKindOf))
    if (kinds.size !== 1) return ''
    const [only] = [...kinds]
    return only
  })

  return { isRemainsSpell, remainsObjectTargets, remainsKind }
}
