<script setup lang="ts">
import type { RulesetTreasureTable } from '@/api/types'

defineProps<{
  tables: RulesetTreasureTable[]
  modelValue: string
  result: string
  busy: boolean
  labels: {
    title: string
    roll: string
    resultTitle: string
  }
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string]
  roll: []
}>()
</script>

<template>
  <section class="treasure-roll" data-testid="gm-treasure-table">
    <h3>{{ labels.title }}</h3>
    <label>{{ labels.title }}
      <select
        :value="modelValue"
        :disabled="busy"
        @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)"
      >
        <option v-for="table in tables" :key="table.table_ref" :value="table.table_ref">
          {{ table.name }}
        </option>
      </select>
    </label>
    <button class="combat-primary" :disabled="busy || !modelValue" @click="emit('roll')">
      {{ labels.roll }}
    </button>
    <p v-if="result" class="treasure-result" role="status">
      <strong>{{ labels.resultTitle }}</strong> {{ result }}
    </p>
  </section>
</template>
