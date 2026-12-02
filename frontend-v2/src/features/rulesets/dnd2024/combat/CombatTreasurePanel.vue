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

<style scoped>
.treasure-roll { display: flex; align-items: end; gap: 10px; flex-wrap: wrap; padding: 10px 12px; border: 1px solid #4c5560; border-radius: 10px; background: #1b242b; }
.treasure-roll h3 { width: 100%; margin: 0; font-size: 14px; }
.treasure-roll label { display: flex; flex-direction: column; gap: 4px; color: #bcb5aa; font-size: 12px; }
.treasure-result { width: 100%; margin: 0; color: #e4d3a8; font-size: 12px; }
button, select { min-height: 44px; font: inherit; }
.combat-primary { display: inline-flex; align-items: center; justify-content: center; gap: 6px; border-color: #c59443; background: #a56f24; color: white; }
:global(body.light .treasure-roll) { border-color: #c2ad8d; background: #fff7e8; }
:global(body.light .treasure-result) { color: #5f4a22; }
</style>
