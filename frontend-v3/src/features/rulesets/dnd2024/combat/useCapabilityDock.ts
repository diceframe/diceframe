import { computed, ref, watch, type ComputedRef } from 'vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { RulesetCombatAction, RulesetCombatActor } from '@/features/rulesets/contracts/playContract'
import { useAppLocale } from '@/lib/i18n'

export interface CapabilityDockOptions {
  actions: ComputedRef<RulesetCombatAction[]>
  currentActor: ComputedRef<{ position?: number } | undefined>
  stage: (payload: JsonRecord) => void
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

  function stageCapability(capability: RulesetCombatAction): void {
    if (!capability.capability_id) return
    const payload: JsonRecord = {
      type: 'class_capability',
      actor_id: capability.actor_id,
      capability_id: capability.capability_id,
    }
    if (capability.requires_target) {
      const targetId = capabilityTargetId.value
      // A construct maneuver may strike, but moving without a target is legal.
      if (!targetId && !capability.optional_target) return
      if (targetId) payload.target_id = targetId
    }
    const declared = capability.payload
    if (declared) {
      const field = String(declared.field || '')
      if (!field) return
      payload[field] = declared.kind === 'form' || declared.kind === 'item'
        || declared.kind === 'weapon' || declared.kind === 'shape'
        ? String(capabilityPayloadChoice.value || '')
        : Number(capabilityPayloadChoice.value)
    }
    if (capability.target_kind === 'position') payload.origin = Number(capabilityOrigin.value || 0)
    options.stage(payload)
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
