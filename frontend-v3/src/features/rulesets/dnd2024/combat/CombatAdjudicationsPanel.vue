<script setup lang="ts">
import FieldAdjudications from '../field/FieldAdjudications.vue'
import CombatAdjudicationControls from './CombatAdjudicationControls.vue'
import type { RulesetAdjudication } from '@/features/rulesets/contracts/playContract'

withDefaults(defineProps<{
  adjudications: RulesetAdjudication[]
  isGm?: boolean
  busy?: boolean
  actors?: Array<{ actor_id: string; name?: string }>
  doorWalls?: Array<{ id: string }>
  stateVersion?: number
}>(), {
  isGm: false,
  busy: false,
  actors: () => [],
  doorWalls: () => [],
  stateVersion: 0,
})

const emit = defineEmits<{
  resolve: [payload: Record<string, unknown>]
  submit: [payload: Record<string, unknown>]
}>()

function forward(payload: { adjudication_id: string; text: string }): void {
  emit('resolve', {
    type: 'spell.adjudication.resolve',
    adjudication_id: payload.adjudication_id,
    text: payload.text,
  })
}
</script>

<template>
  <div class="pointer-events-auto max-h-64 overflow-y-auto space-y-2">
    <FieldAdjudications
      v-if="adjudications.length"
      :adjudications="adjudications"
      :is-gm="isGm"
      :busy="busy"
      @resolve="forward"
    />
    <CombatAdjudicationControls
      v-if="isGm"
      :actors="actors"
      :door-walls="doorWalls"
      :state-version="stateVersion"
      :busy="busy"
      @submit="emit('submit', $event)"
    />
  </div>
</template>
