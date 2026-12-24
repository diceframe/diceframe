import { computed, ref, watch, type ComputedRef } from 'vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { RulesetCombatAction, RulesetCombatActor } from '@/features/rulesets/contracts/playContract'
import { useAppLocale } from '@/lib/i18n'
import { tokenAnchor, type BattleToken } from './battleView'
import { aimDegrees } from './spellAim'
import type { GridCombat, PlaceableArea } from './useGridCombat'

export interface CapabilityDockOptions {
  actions: ComputedRef<RulesetCombatAction[]>
  currentActor: ComputedRef<{ position?: number } | undefined>
  stage: (payload: JsonRecord) => void
  grid?: GridCombat
  aimedToken?: ComputedRef<BattleToken | null>
}

export interface CapabilityItemOption {
  target: string
  label: string
}

export function useCapabilityDock(options: CapabilityDockOptions) {
  const { t } = useAppLocale()
  const capabilityActions = options.actions
  const selectedCapabilityId = ref('')
  const selectedCapability = computed(() => capabilityActions.value.find(
    item => item.capability_id === selectedCapabilityId.value,
  ))
  const capabilityTargets = computed<RulesetCombatActor[]>(() => (
    selectedCapability.value?.targets
    || capabilityActions.value.find(item => item.requires_target)?.targets
    || []
  ))
  const capabilityTargetId = ref('')
  const capabilityPayloadChoice = ref<number | string>('')
  const capabilityOrigin = ref(0)

  const isShapeArea = computed(() => selectedCapability.value?.payload?.kind === 'shape')

  function shapeAreaFor(capability: RulesetCombatAction | null | undefined, value: string): JsonRecord | null {
    const shapes = capability?.payload?.shapes
    if (!shapes || typeof shapes !== 'object') return null
    const row = (shapes as Record<string, unknown>)[value]
    return row && typeof row === 'object' ? row as JsonRecord : null
  }

  /** The placeable area the selected shape capability aims on the board. */
  const capabilityPlaceable = computed<PlaceableArea | null>(() => {
    if (!isShapeArea.value) return null
    const area = shapeAreaFor(
      selectedCapability.value, String(capabilityPayloadChoice.value || ''),
    )
    if (!area) return null
    return {
      shape: String(area.shape || ''),
      size_ft: Number(area.size_ft || 0),
      length_ft: Number(area.length_ft || 0),
      width_ft: Number(area.width_ft || 0),
      origin_mode: String(area.origin_mode || 'center'),
      area_aim: 'angle',
      range_scope: null,
    }
  })

  /** Aim from the caster toward the clicked board point or the selected target. */
  const shapeAimDegrees = computed<number | null>(() => {
    if (!isShapeArea.value) return null
    const grid = options.grid
    if (!grid) return null
    if (!grid.isGrid) return 0
    const point = grid.originPoint ?? tokenAnchor(options.aimedToken?.value || null)
    const degrees = aimDegrees(grid.aimFrom, point)
    if (degrees !== null) return degrees
    return grid.aimFrom === null ? 0 : null
  })

  function capabilityCostLabel(capability: RulesetCombatAction): string {
    return (capability.costs || []).map(cost => (
      cost.kind === 'resource'
        ? `${cost.name} ${cost.amount ?? 1} (${cost.current ?? 0}/${cost.maximum ?? 0})`
        : cost.name
    )).join(' · ')
  }

  const formAssumeAction = computed(() => capabilityActions.value.find(
    item => item.payload?.kind === 'form',
  ) || null)
  const formRevertAction = computed(() => capabilityActions.value.find(
    item => item.requires_active_form === true,
  ) || null)
  const formMode = ref<'assume' | 'revert'>('assume')
  const formAction = computed(() => (
    formMode.value === 'revert'
      ? (formRevertAction.value || formAssumeAction.value)
      : (formAssumeAction.value || formRevertAction.value)
  ))
  const formChoices = computed(() => (
    (formAssumeAction.value?.payload?.options || []) as JsonRecord[]
  ))
  const selectedFormRef = ref('')

  function syncFormChoice(): void {
    if (!formChoices.value.some(item => String(item.ref || '') === selectedFormRef.value)) {
      selectedFormRef.value = String(formChoices.value[0]?.ref || '')
    }
  }

  function capabilityItemOptions(): CapabilityItemOption[] {
    const payload = selectedCapability.value?.payload
    if (!payload || (payload.kind !== 'item' && payload.kind !== 'weapon')) return []
    const rows = payload.options as Array<
      string | { item_ref?: string; item_target?: string; name?: string }
    >
    return rows
      .map(row => {
        if (typeof row === 'string') return { target: row, label: row }
        const target = String(row.item_target || row.item_ref || '')
        return { target, label: String(row.name || target) }
      })
      .filter(row => row.target)
  }

  function capabilityPayloadOptions(): Array<number | string> {
    const payload = selectedCapability.value?.payload
    if (!payload) return []
    if (payload.kind === 'form') {
      return (payload.options as Array<{ ref?: string }>).map(row => String(row.ref || ''))
    }
    if (payload.kind === 'item' || payload.kind === 'weapon') {
      return capabilityItemOptions().map(option => option.target)
    }
    if (payload.kind === 'shape') {
      return (payload.options as unknown[]).map(row => String(row))
    }
    return (payload.options as number[]).map(row => Number(row))
  }

  function capabilityPayloadLabel(value: number | string): string {
    const payload = selectedCapability.value?.payload
    if (payload?.kind === 'item' || payload?.kind === 'weapon') {
      const match = capabilityItemOptions().find(option => option.target === String(value))
      if (match) return match.label
    }
    if (payload?.kind === 'form') {
      const rows = payload.options as Array<{ ref?: string; name?: string }>
      const match = rows.find(row => String(row.ref || '') === String(value))
      if (match?.name) return match.name
    }
    if (payload?.kind === 'shape') {
      if (String(value) === 'cone_15') return t('combatShapeCone15')
      if (String(value) === 'line_30') return t('combatShapeLine30')
    }
    return String(value)
  }

  function syncCapabilityPayload(): void {
    const choices = capabilityPayloadOptions()
    if (!choices.length) {
      capabilityPayloadChoice.value = ''
    } else if (!choices.includes(capabilityPayloadChoice.value)) {
      capabilityPayloadChoice.value = choices[0]!
    }
    const actorPosition = Number(options.currentActor.value?.position || 0)
    // A construct row measures its reach from the construct's own place, not
    // the caster's (`origin_anchor_ft`); absent means the actor's position.
    const declaredAnchor = selectedCapability.value?.origin_anchor_ft
    const anchor = typeof declaredAnchor === 'number' && Number.isFinite(declaredAnchor)
      ? declaredAnchor
      : actorPosition
    const limit = Number(selectedCapability.value?.origin_limit_ft || 0)
    if (!limit) {
      capabilityOrigin.value = anchor
      return
    }
    const current = Number(capabilityOrigin.value || anchor)
    capabilityOrigin.value = Math.min(
      anchor + limit,
      Math.max(anchor - limit, current),
    )
  }

  watch(selectedCapabilityId, () => syncCapabilityPayload())

  function capabilityPayload(capability: RulesetCombatAction | null | undefined = selectedCapability.value): JsonRecord | null {
    if (!capability?.capability_id) return null
    const payload: JsonRecord = {
      type: 'class_capability',
      actor_id: capability.actor_id,
      capability_id: capability.capability_id,
    }
    if (capability.payload?.kind === 'shape') {
      const field = String(capability.payload.field || '')
      const value = String(capabilityPayloadChoice.value || '')
      if (!field || !shapeAreaFor(capability, value)) return null
      payload[field] = value
      const grid = options.grid
      if (grid?.isGrid) {
        const degrees = shapeAimDegrees.value
        if (degrees === null) return null
        payload.direction_deg = degrees
      }
      return payload
    }
    if (capability.requires_target) {
      const targetId = capabilityTargetId.value
      // A construct maneuver may strike, but moving without a target is legal.
      if (!targetId && !capability.optional_target) return null
      if (targetId) payload.target_id = targetId
    }
    const declared = capability.payload
    if (declared) {
      const field = String(declared.field || '')
      if (!field) return null
      payload[field] = declared.kind === 'form' || declared.kind === 'item'
        || declared.kind === 'weapon'
        ? String(capabilityPayloadChoice.value || '')
        : Number(capabilityPayloadChoice.value)
    }
    if (capability.target_kind === 'position') payload.origin = Number(capabilityOrigin.value || 0)
    return payload
  }

  function stageCapability(capability: RulesetCombatAction): void {
    const payload = capabilityPayload(capability)
    if (payload) options.stage(payload)
  }

  function stageForm(): void {
    const capability = formAction.value
    if (!capability?.capability_id) return
    const payload: JsonRecord = {
      type: 'class_capability',
      actor_id: capability.actor_id,
      capability_id: capability.capability_id,
    }
    if (capability.payload?.kind === 'form') payload.form_ref = selectedFormRef.value
    options.stage(payload)
  }

  return {
    capabilityActions,
    selectedCapabilityId,
    selectedCapability,
    capabilityTargets,
    capabilityTargetId,
    capabilityPayloadChoice,
    capabilityOrigin,
    isShapeArea,
    capabilityPlaceable,
    shapeAimDegrees,
    capabilityPayload,
    capabilityCostLabel,
    capabilityPayloadOptions,
    capabilityPayloadLabel,
    syncCapabilityPayload,
    stageCapability,
    formAssumeAction,
    formRevertAction,
    formMode,
    formAction,
    formChoices,
    selectedFormRef,
    syncFormChoice,
    stageForm,
  }
}
