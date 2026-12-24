import { computed } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import type { RulesetCombatAction } from '@/features/rulesets/contracts/playContract'
import type { GridCombat } from '../useGridCombat'
import { useCapabilityDock } from '../useCapabilityDock'

function breathAction(): RulesetCombatAction {
  return {
    type: 'class_capability',
    capability_id: 'breath_weapon',
    actor_id: 'player:1',
    requires_target: false,
    target_kind: 'none',
    payload: {
      kind: 'shape',
      field: 'shape',
      options: ['cone_15', 'line_30'],
      shapes: {
        cone_15: { shape: 'cone', size_ft: 15 },
        line_30: { shape: 'line', length_ft: 30, width_ft: 5 },
      },
    },
  } as unknown as RulesetCombatAction
}

function grid(overrides: Record<string, unknown> = {}): GridCombat {
  return {
    isGrid: true,
    canPlace: true,
    placingOrigin: false,
    originPoint: null,
    aimFrom: { x: 6, y: 10 },
    beginPlacement: vi.fn(),
    clearPlacement: vi.fn(),
    ...overrides,
  } as unknown as GridCombat
}

describe('useCapabilityDock', () => {
  it('stages a breath shape without a client target in theater', () => {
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
    expect(dock.capabilityPlaceable.value).toMatchObject({
      shape: 'cone', size_ft: 15, area_aim: 'angle',
    })

    dock.capabilityPayloadChoice.value = 'line_30'
    expect(dock.capabilityPlaceable.value).toMatchObject({
      shape: 'line', length_ft: 30, width_ft: 5, area_aim: 'angle',
    })
    dock.stageCapability(dock.selectedCapability.value!)

    expect(stage).toHaveBeenCalledWith({
      type: 'class_capability',
      actor_id: 'player:1',
      capability_id: 'breath_weapon',
      shape: 'line_30',
    })
  })

  it('aims a board breath from the caster toward the picked point', () => {
    const stage = vi.fn()
    const dock = useCapabilityDock({
      actions: computed(() => [breathAction()]),
      currentActor: computed(() => ({ position: 0 })),
      stage,
      grid: grid({ originPoint: { x: 6, y: 8 } }),
    })
    dock.selectedCapabilityId.value = 'breath_weapon'
    dock.syncCapabilityPayload()
    dock.capabilityPayloadChoice.value = 'cone_15'

    expect(dock.shapeAimDegrees.value).toBe(-90)
    expect(dock.capabilityPayload()).toEqual({
      type: 'class_capability',
      actor_id: 'player:1',
      capability_id: 'breath_weapon',
      shape: 'cone_15',
      direction_deg: -90,
    })

    // Without a picked point the selected target token supplies the aim.
    const noPoint = useCapabilityDock({
      actions: computed(() => [breathAction()]),
      currentActor: computed(() => ({ position: 0 })),
      stage,
      grid: grid({ originPoint: null }),
      aimedToken: computed(() => null),
    })
    noPoint.selectedCapabilityId.value = 'breath_weapon'
    noPoint.syncCapabilityPayload()
    expect(noPoint.shapeAimDegrees.value).toBeNull()
    expect(noPoint.capabilityPayload()).toBeNull()
  })
})
