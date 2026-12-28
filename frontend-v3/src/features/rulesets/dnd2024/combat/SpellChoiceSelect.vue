<script setup lang="ts">
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import { localizeCombatTerm } from './combatSupport'

withDefaults(defineProps<{
  label: string
  choices: string[]
  testId?: string
}>(), {
  testId: undefined,
})

const model = defineModel<string>({ required: true })
const { t } = useAppLocale()
</script>

<template>
  <div class="inline-flex items-center gap-1.5">
    <span>{{ label }}</span>
    <div class="w-32 shrink-0">
      <DfSelect
        v-model="model"
        size="xs"
        class="h-7 rounded pl-2 text-xs"
        :aria-label="label"
        :data-testid="testId"
      >
        <option v-for="choice in choices" :key="choice" :value="choice">
          {{ localizeCombatTerm(choice, t) }}
        </option>
      </DfSelect>
    </div>
  </div>
</template>
