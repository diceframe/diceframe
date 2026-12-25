<script setup lang="ts">
import FieldAdjudications from '../field/FieldAdjudications.vue'
import type { RulesetAdjudication } from '@/features/rulesets/contracts/playContract'

withDefaults(defineProps<{
  adjudications: RulesetAdjudication[]
  isGm?: boolean
  busy?: boolean
}>(), {
  isGm: false,
  busy: false,
})

const emit = defineEmits<{
  resolve: [payload: Record<string, unknown>]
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
  <div
    v-if="adjudications.length"
    class="pointer-events-auto max-h-64 overflow-y-auto rounded-xl"
  >
    <FieldAdjudications
      :adjudications="adjudications"
      :is-gm="isGm"
      :busy="busy"
      @resolve="forward"
    />
  </div>
</template>
