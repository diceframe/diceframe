<script setup lang="ts">
import { computed } from 'vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'
import FieldSpellText from '../field/FieldSpellText.vue'
import { castingTimeModeLabelKey } from '../field/fieldPanelHelpers'

const props = withDefaults(defineProps<{
  spell: RulesetCombatSpell
  isWish?: boolean
}>(), {
  isWish: false,
})

const declaration = defineModel<string>('declaration', { required: true })
const castingTimeMode = defineModel<string>('castingTimeMode', { required: true })

const { t } = useAppLocale()
const modes = computed(() => props.spell.casting_time_modes || [])

function modeLabel(modeId: string): string {
  const key = castingTimeModeLabelKey(modeId)
  return key ? t(key) : modeId
}
</script>

<template>
  <div class="space-y-2">
    <FieldSpellText :spell="spell" />
    <DfField
      v-if="modes.length"
      for-id="combat-casting-time-mode"
      :label="t('castingTimeModeLabel')"
      class="space-y-1"
    >
      <template #default="{ id }">
        <DfSelect
          :id="id"
          v-model="castingTimeMode"
          size="xs"
          class="rounded-lg"
          data-testid="combat-casting-time-mode"
        >
          <option v-for="mode in modes" :key="mode.id" :value="mode.id">
            {{ modeLabel(mode.id) }}
          </option>
        </DfSelect>
      </template>
    </DfField>
    <DfField
      v-if="spell.required_targets && !isWish"
      for-id="combat-adjudication-declaration"
      :label="t('fieldAdjudicationDeclarations')"
      class="space-y-1"
    >
      <template #default="{ id }">
        <DfInput
          :id="id"
          v-model="declaration"
          :placeholder="t('fieldAdjudicationDeclarationPlaceholder')"
          class="h-8 text-xs"
          data-testid="combat-adjudication-declaration"
        />
      </template>
    </DfField>
  </div>
</template>
