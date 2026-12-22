<script setup lang="ts">
import AdvancementWorkbenchHost from '@/features/rulesets/workbench/components/AdvancementWorkbenchHost.vue'
import { useStartingLevelAdvancement } from './useStartingLevelAdvancement'

defineProps<{
  language: string
  ruleId: string
}>()

const emit = defineEmits<{
  created: []
}>()

const { open, cardId, character, goalLevel, create, reset } = useStartingLevelAdvancement(() => emit('created'))

function onApplied(): void {
  reset()
  emit('created')
}

defineExpose({
  start: (payload: Record<string, unknown>, targetLevel?: number) => create(payload, targetLevel),
})
</script>

<template>
  <AdvancementWorkbenchHost
    v-if="cardId && character"
    v-model:open="open"
    :card-id="cardId"
    :character="character"
    :rule-id="String(character.rule_id || ruleId)"
    :language="language"
    :target-level="goalLevel"
    @applied="onApplied"
  />
</template>
