<script setup lang="ts">
import { computed, watch } from 'vue'
import DfField from '@/components/ui/DfField.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import {
  removalConditionLabel,
  removableConditionCodes,
  type RemovalTargetLike,
} from './removalCondition'

const props = withDefaults(defineProps<{
  choices?: string[]
  targetId?: string
  targets?: readonly RemovalTargetLike[]
}>(), {
  choices: () => [],
  targetId: '',
  targets: () => [],
})

const model = defineModel<string>({ required: true })
const { t } = useAppLocale()

const options = computed(() => removableConditionCodes(props.choices, props.targetId, props.targets))

watch(options, list => {
  if (!list.includes(model.value)) model.value = list[0] || ''
}, { immediate: true })
</script>

<template>
  <DfField v-if="choices.length" :label="t('removeConditionLabel')" class="space-y-1">
    <DfSelect
      v-model="model"
      size="xs"
      class="rounded-lg"
      data-testid="remove-condition-select"
    >
      <option v-for="code in options" :key="code" :value="code">
        {{ removalConditionLabel(code, t) }}
      </option>
    </DfSelect>
    <p
      v-if="!options.length"
      class="text-[11px] text-[var(--text-secondary)]"
      data-testid="remove-condition-empty"
    >
      {{ t('removeConditionNone') }}
    </p>
  </DfField>
</template>
