<script setup lang="ts">
import { computed } from 'vue'
import DiceTray from '@/features/play/dice/DiceTray.vue'
import type { DiceSoundOutcome } from '@/features/play/dice/sound'
import type { CheckResult } from '@/api/types'

const props = withDefaults(defineProps<{
  rolls: number[]
  sides?: number
  outcome?: DiceSoundOutcome
  animate?: boolean
}>(), { sides: 20, outcome: 'normal', animate: true })

const syntheticCheck = computed<CheckResult>(() => ({
  dice: `${Math.max(1, props.rolls.length)}d${props.sides}`,
  roll: props.rolls[0] ?? 0,
  rolls: props.rolls,
  is_critical: props.outcome === 'critical',
  is_fumble: props.outcome === 'fumble',
}))

const customFaces = computed(() =>
  props.rolls.map(value => ({
    value,
    label: String(value),
    sides: props.sides,
    taken: true,
  })),
)
</script>

<template>
  <DiceTray
    :check="syntheticCheck"
    revealed
    :animate-reveal="animate"
    :custom-faces="customFaces"
  />
</template>
