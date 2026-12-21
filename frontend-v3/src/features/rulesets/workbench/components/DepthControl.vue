<script setup lang="ts">
import { computed } from 'vue'
import DfTabs, { type DfTabItem } from '@/components/ui/DfTabs.vue'
import { useAppLocale } from '@/lib/i18n'
import type { DepthLayer } from '../types.gen'

const props = withDefaults(defineProps<{
  modelValue: DepthLayer
  layers?: DepthLayer[]
}>(), {
  layers: () => ['guided', 'full'],
})

const emit = defineEmits<{
  'update:modelValue': [value: DepthLayer]
}>()

const { t } = useAppLocale()

const items = computed<DfTabItem[]>(() => props.layers.map((id) => ({
  id,
  label: t(`workbenchDepth.${id}`),
})))

function onSelect(value: string): void {
  const next = props.layers.find((layer) => layer === value)
  if (next && next !== props.modelValue) emit('update:modelValue', next)
}
</script>

<template>
  <div data-testid="workbench-depth" role="group" :aria-label="t('workbenchDepth.label')">
    <DfTabs :model-value="modelValue" :items="items" size="xs" @update:model-value="onSelect" />
  </div>
</template>
