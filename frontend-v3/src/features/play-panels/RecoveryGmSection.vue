<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { JsonRecord } from '@/features/rulesets/api'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  actorOptions: Array<{ value: string; label: string }>
  managedResourceOptions: Array<{ value: string; label: string }>
  intermissionOptions: Array<{ value: string; label: string }>
  defaultActorUid: string
  blocked: boolean
  busy: boolean
}>()

const emit = defineEmits<{
  'recovery-action': [action: 'reward' | 'luck', extra: JsonRecord]
}>()

const { t } = useAppLocale()

const rewardActorUid = ref('')
const rewardResourceKey = ref('')
const rewardDeltaInput = ref('1d3')
const rewardReason = ref('')
const selectedIntermissionId = ref('')

const parsedRewardDelta = computed<number | string | null>(() => {
  const trimmed = rewardDeltaInput.value.trim()
  if (!trimmed) return null
  if (/^\d+d\d+$/iu.test(trimmed)) return trimmed.toLowerCase()
  const num = Number(trimmed)
  if (Number.isInteger(num) && num >= -99 && num <= 99 && num !== 0) return num
  return null
})

watch(
  () => [props.actorOptions, props.managedResourceOptions, props.intermissionOptions, props.defaultActorUid],
  () => {
    if (!rewardActorUid.value || !props.actorOptions.some(a => a.value === rewardActorUid.value)) {
      rewardActorUid.value = props.defaultActorUid || props.actorOptions[0]?.value || ''
    }
    if (!rewardResourceKey.value || !props.managedResourceOptions.some(r => r.value === rewardResourceKey.value)) {
      rewardResourceKey.value = props.managedResourceOptions[0]?.value || 'sanity'
    }
    if (!selectedIntermissionId.value || !props.intermissionOptions.some(i => i.value === selectedIntermissionId.value)) {
      selectedIntermissionId.value = props.intermissionOptions.at(-1)?.value || ''
    }
  },
  { immediate: true, deep: true },
)

function submitReward() {
  if (!rewardActorUid.value || !rewardResourceKey.value.trim() || parsedRewardDelta.value === null) return
  emit('recovery-action', 'reward', {
    actor_uid: rewardActorUid.value,
    resource_key: rewardResourceKey.value.trim(),
    resource_delta: parsedRewardDelta.value,
    reason: rewardReason.value.trim() || t('recoveryReward'),
  })
  rewardReason.value = ''
}

function submitLuck() {
  if (!selectedIntermissionId.value) return
  emit('recovery-action', 'luck', { intermission_id: selectedIntermissionId.value })
}
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3" data-testid="recovery-gm-section">
    <div class="font-semibold text-[var(--text-primary)]">{{ t('recoveryReward') }}</div>
    <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
      <DfField :label="t('recoveryTargetActorLabel')">
        <template #default="{ id }">
          <DfSelect
            :id="id"
            v-model="rewardActorUid"
            :options="actorOptions"
            :disabled="busy"
            :aria-label="t('recoveryTargetActorLabel')"
            data-testid="recovery-reward-actor-select"
          />
        </template>
      </DfField>
      <DfField :label="t('recoveryResourceLabel')">
        <template #default="{ id }">
          <DfSelect
            :id="id"
            v-model="rewardResourceKey"
            :options="managedResourceOptions"
            :disabled="busy"
            :aria-label="t('recoveryResourceLabel')"
            data-testid="recovery-reward-resource-select"
          />
        </template>
      </DfField>
      <DfField :label="t('recoveryDeltaLabel')">
        <template #default="{ id }">
          <DfInput
            :id="id"
            v-model="rewardDeltaInput"
            type="text"
            :disabled="busy"
            :placeholder="t('recoveryDeltaPlaceholder')"
            data-testid="recovery-reward-delta-input"
          />
        </template>
      </DfField>
    </div>

    <div class="flex flex-wrap items-end gap-2">
      <div class="flex-1 min-w-[180px]">
        <DfField :label="t('recoveryReasonLabel')">
          <template #default="{ id }">
            <DfInput
              :id="id"
              v-model="rewardReason"
              type="text"
              :disabled="busy"
              :placeholder="t('recoveryReasonPlaceholder')"
              data-testid="recovery-reward-reason-input"
            />
          </template>
        </DfField>
      </div>
      <DfButton
        size="sm"
        variant="primary"
        :loading="busy"
        :disabled="!rewardActorUid || !rewardResourceKey || parsedRewardDelta === null || blocked"
        data-testid="recovery-reward-submit-btn"
        @click="submitReward"
      >
        {{ t('recoveryReward') }}
      </DfButton>
    </div>

    <div class="pt-3 border-t border-[var(--border-subtle)] flex flex-wrap items-end gap-2">
      <div class="flex-1 min-w-[180px]">
        <DfField :label="t('recoveryIntermissionLabel')">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              v-model="selectedIntermissionId"
              :options="intermissionOptions"
              :disabled="busy || !intermissionOptions.length"
              :aria-label="t('recoveryIntermissionLabel')"
              data-testid="recovery-intermission-select"
            />
          </template>
        </DfField>
      </div>
      <DfButton
        size="sm"
        variant="outline"
        :loading="busy"
        :disabled="!selectedIntermissionId || blocked"
        data-testid="recovery-luck-btn"
        @click="submitLuck"
      >
        {{ t('recoveryLuck') }}
      </DfButton>
    </div>
  </section>
</template>
