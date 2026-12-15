/**
 * The class-capability dock, and the shape it stages.
 *
 * A capability is one declaration with three optional parts the panel must not
 * invent: who it targets, what extra value it needs (a beast form, a slot
 * level, a number of uses) and where its origin goes. The server projects the
 * legal values *and* the intent field that carries them; this composable only
 * moves the player's pick into that field.
 *
 * Kept out of the panel component because the panel is already a size hotspot:
 * new wiring goes here, not into the orchestrator.
 */

import { computed, ref, watch, type ComputedRef } from 'vue'
import type { JsonObject, RulesetCombatAction, RulesetCombatTarget } from '@/api/types'

export interface CapabilityDockOptions {
  /** Every `class_capability` row the server projected for this actor. */
  actions: ComputedRef<RulesetCombatAction[]>
  /** Used only to clamp an origin against the actor's own coordinate. */
  currentActor: ComputedRef<{ position?: number } | undefined>
  stage: (payload: JsonObject) => void
}

export function useCapabilityDock(options: CapabilityDockOptions) {
  const capabilityActions = options.actions
  const selectedCapabilityId = ref('')
  const selectedCapability = computed(() => capabilityActions.value.find(
    item => item.capability_id === selectedCapabilityId.value,
  ))
  const capabilityTargets = computed<RulesetCombatTarget[]>(() => (
    capabilityActions.value.find(item => item.requires_target)?.targets || []
  ))
  const capabilityTargetId = ref('')
  // 载荷（形态 / 环阶 / 次数）与坐标：都是服务端投影出来的闭集，面板只挑不造。
  const capabilityPayloadChoice = ref<number | string>('')
  const capabilityOrigin = ref(0)

  function capabilityCostLabel(capability: RulesetCombatAction): string {
    return (capability.costs || []).map(cost => cost.kind === 'resource'
      ? `${cost.name} ${cost.amount}（${cost.current}/${cost.maximum}）`
      : cost.name).join(' · ')
  }

  // --- Wild Shape -----------------------------------------------------------
  // 「变形」是带 form 载荷的那条；「变回去」声明了 requires_active_form。
  // 面板只认这两个声明字段，不认德鲁伊的能力名。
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
    (formAssumeAction.value?.payload?.options || []) as JsonObject[]
  ))
  const selectedFormRef = ref('')

  function syncFormChoice(): void {
    if (!formChoices.value.some(item => String(item.ref || '') === selectedFormRef.value)) {
      selectedFormRef.value = String(formChoices.value[0]?.ref || '')
    }
  }

  // --- payload --------------------------------------------------------------
  /** The legal values for the open capability's payload, in server order. */
  function capabilityPayloadOptions(): Array<number | string> {
    const payload = selectedCapability.value?.payload
    if (!payload) return []
    if (payload.kind === 'form') {
      return (payload.options as Array<{ ref?: string }>).map(row => String(row.ref || ''))
    }
    if (payload.kind === 'item' || payload.kind === 'weapon') {
      return capabilityItemOptions().map(option => option.target)
    }
    return (payload.options as number[]).map(row => Number(row))
  }

  interface CapabilityItemOption {
    target: string
    label: string
  }

  // 服务端按实例投影 item 载荷（item_ref / item_target / name），weapon 载荷
  // 按武器种类投影（item_ref / name）；旧的裸字符串选项仍按原样读取，但选项值
  // 一律提交寻址串，两件同款靠它区分。
  function capabilityItemOptions(): CapabilityItemOption[] {
    const payload = selectedCapability.value?.payload
    if (!payload || (payload.kind !== 'item' && payload.kind !== 'weapon')) return []
    const rows = payload.options as unknown as Array<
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

  function capabilityPayloadLabel(value: number | string): string {
    if (selectedCapability.value?.payload?.kind === 'item'
      || selectedCapability.value?.payload?.kind === 'weapon') {
      const match = capabilityItemOptions().find(
        option => option.target === String(value),
      )
      if (match) return match.label
    }
    return String(value)
  }

  /**
   * Seed the payload/position pickers for the open capability.
   *
   * The origin is clamped to the declared range instead of being validated on
   * submit: a client that can pick an illegal coordinate will pick one.
   */
  function syncCapabilityPayload(): void {
    const choices = capabilityPayloadOptions()
    if (!choices.length) {
      capabilityPayloadChoice.value = ''
    } else if (!choices.includes(capabilityPayloadChoice.value)) {
      capabilityPayloadChoice.value = choices[0]!
    }
    const actorPosition = Number(options.currentActor.value?.position || 0)
    const limit = Number(selectedCapability.value?.origin_limit_ft || 0)
    if (!limit) {
      capabilityOrigin.value = actorPosition
      return
    }
    const current = Number(capabilityOrigin.value || actorPosition)
    capabilityOrigin.value = Math.min(
      actorPosition + limit, Math.max(actorPosition - limit, current),
    )
  }

  watch(selectedCapabilityId, () => syncCapabilityPayload())

  // --- staging --------------------------------------------------------------
  function stageCapability(capability: RulesetCombatAction): void {
    if (!capability.capability_id) return
    const payload: JsonObject = {
      type: 'class_capability',
      actor_id: capability.actor_id,
      capability_id: capability.capability_id,
    }
    if (capability.requires_target) {
      const targetId = capabilityTargetId.value
      if (!targetId) return
      payload.target_id = targetId
    }
    // 载荷字段名由服务端随投影下发：面板不认识规则，只把候选值搬进那个键。
    const declared = capability.payload
    if (declared) {
      const field = String(declared.field || '')
      if (!field) return
      payload[field] = declared.kind === 'form' || declared.kind === 'item' || declared.kind === 'weapon' || declared.kind === 'weapon'
        ? String(capabilityPayloadChoice.value || '')
        : Number(capabilityPayloadChoice.value)
    }
    if (capability.target_kind === 'position') payload.origin = Number(capabilityOrigin.value || 0)
    options.stage(payload)
  }

  function stageForm(): void {
    const capability = formAction.value
    if (!capability?.capability_id) return
    const payload: JsonObject = {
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
