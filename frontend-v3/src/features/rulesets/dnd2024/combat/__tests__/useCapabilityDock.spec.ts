import { computed } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import type { RulesetCombatAction } from '@/features/rulesets/contracts/playContract'
import { useCapabilityDock } from '../useCapabilityDock'

function breathAction(): RulesetCombatAction {
  return {
    type: 'class_capability',
    capability_id: 'breath_weapon',
    actor_id: 'player:1',
    requires_target: true,
    targets: [
      { actor_id: 'enemy:1', name: 'Goblin', kind: 'enemy', hp: 7, max_hp: 7 },
    ],
    payload: { kind: 'shape', field: 'shape', options: ['cone_15', 'line_30'] },
  } as unknown as RulesetCombatAction
}

describe('useCapabilityDock', () => {
  it('stages a breath weapon shape as a string payload with its target', () => {
    const stage = vi.fn()
    const dock = useCapabilityDock({
      actions: computed(() => [breathAction()]),
      currentActor: computed(() => ({ position: 0 })),
      stage,
    })

    dock.selectedCapabilityId.value = 'breath_weapon'
    dock.syncCapabilityPayload()

    expect(dock.capabilityPayloadOptions()).toEqual(['cone_15', 'line_30'])
    expect(dock.capabilityPayloadChoice.value).toBe('cone_15')
    expect(dock.capabilityPayloadLabel('line_30')).not.toBe('line_30')

    dock.capabilityTargetId.value = 'enemy:1'
    dock.capabilityPayloadChoice.value = 'line_30'
    dock.stageCapability(dock.selectedCapability.value!)

    expect(stage).toHaveBeenCalledWith({
      type: 'class_capability',
      actor_id: 'player:1',
      capability_id: 'breath_weapon',
      target_id: 'enemy:1',
      shape: 'line_30',
    })
  })
})
