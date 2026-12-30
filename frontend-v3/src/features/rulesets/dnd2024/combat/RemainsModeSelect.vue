<script setup lang="ts">
import DfField from '@/components/ui/DfField.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'

const model = defineModel<string>({ default: 'animate' })
const { t } = useAppLocale()
</script>

<template>
  <DfField :label="t('remainsModeLabel')" class="space-y-1">
    <DfSelect v-model="model" size="xs" class="rounded-lg" data-testid="remains-mode-select">
      <option value="animate">{{ t('remainsModeAnimate') }}</option>
      <option value="reassert">{{ t('remainsModeReassert') }}</option>
    </DfSelect>
  </DfField>
</template>
