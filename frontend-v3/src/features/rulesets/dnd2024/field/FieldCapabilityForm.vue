<script setup lang="ts">
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetCombatAction } from '@/features/rulesets/contracts/playContract'
import { capRowKey } from './fieldPanelHelpers'

defineProps<{
  capabilityRows: RulesetCombatAction[]
  selectedCapability: RulesetCombatAction | null
  capabilityOptions: Array<{ value: string | number; label: string }>
  canSubmit: boolean
  busy: boolean
}>()

const emit = defineEmits<{
  submit: []
}>()

const capabilityKey = defineModel<string>('capabilityKey', { required: true })
const capabilityPayloadVal = defineModel<string | number>('capabilityPayloadVal', { required: true })
const targetId = defineModel<string>('targetId', { required: true })

const { t } = useAppLocale()
</script>

<template>
  <div class="space-y-2.5">
    <DfField :label="t('combatCapabilityLabel')" class="space-y-1">
      <template #default="{ id }">
        <DfSelect :id="id" v-model="capabilityKey" size="xs" class="rounded-lg" data-testid="field-capability-select">
          <option v-for="row in capabilityRows" :key="capRowKey(row)" :value="capRowKey(row)">
            {{ row.label || row.name || row.capability_id }}
          </option>
        </DfSelect>
      </template>
    </DfField>
    <DfField v-if="capabilityOptions.length" :label="t('combatCapabilityOptionLabel')" class="space-y-1">
      <template #default="{ id }">
        <DfSelect :id="id" v-model="capabilityPayloadVal" size="xs" class="rounded-lg">
          <option v-for="opt in capabilityOptions" :key="String(opt.value)" :value="opt.value">{{ opt.label }}</option>
        </DfSelect>
      </template>
    </DfField>
    <DfField
      v-if="selectedCapability?.requires_target && selectedCapability.targets?.length"
      :label="t('rulesetSelectTarget')"
      class="space-y-1"
    >
      <template #default="{ id }">
        <DfSelect :id="id" v-model="targetId" size="xs" class="rounded-lg">
          <option value="">{{ t('combatNone') }}</option>
          <option v-for="tg in selectedCapability.targets" :key="tg.actor_id" :value="tg.actor_id">{{ tg.name || tg.actor_id }}</option>
        </DfSelect>
      </template>
    </DfField>
    <DfButton size="xs" variant="primary" :disabled="!canSubmit" :loading="busy" @click="emit('submit')">
      {{ t('rulesetExecuteAction') }}
    </DfButton>
  </div>
</template>
