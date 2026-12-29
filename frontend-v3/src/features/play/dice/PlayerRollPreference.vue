<script setup lang="ts">
import DfField from '@/components/ui/DfField.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'

const model = defineModel<string | number>({ default: 'self' })
defineProps<{ hasAi: boolean }>()
const { t } = useAppLocale()
</script>

<template>
  <DfField :label="t('playerRollPreference')" :hint="t('playerRollPreferenceHint')">
    <template #default="{ id, hintId }">
      <DfSelect :id="id" :aria-describedby="hintId" v-model="model">
        <option value="off">{{ t('playerRollAutomatic') }}</option>
        <option value="self">{{ t('playerRollSelf') }}</option>
        <option v-if="hasAi || model === 'party'" value="party">{{ t('playerRollParty') }}</option>
      </DfSelect>
    </template>
  </DfField>
</template>
