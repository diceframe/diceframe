<script setup lang="ts">
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import FieldGmFacts from './FieldGmFacts.vue'
import FieldGmOverride from './FieldGmOverride.vue'
import type {
  RulesetGmOverrideAction,
  RulesetSceneFacts,
} from './gmFieldContract'

withDefaults(defineProps<{
  sceneFacts?: RulesetSceneFacts | null
  action?: RulesetGmOverrideAction | null
  busy?: boolean
}>(), {
  sceneFacts: null,
  action: null,
  busy: false,
})

const emit = defineEmits<{ submit: [payload: JsonRecord] }>()
</script>

<template>
  <FieldGmFacts
    :scene-facts="sceneFacts"
    :actors="action?.actors || []"
    :busy="busy"
    @submit="emit('submit', $event)"
  />
  <FieldGmOverride
    v-if="action?.spells?.length"
    :action="action"
    :busy="busy"
    @submit="emit('submit', $event)"
  />
</template>
