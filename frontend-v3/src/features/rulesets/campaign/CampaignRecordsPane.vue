<script setup lang="ts">
import { computed, reactive } from 'vue'
import { Check, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { campaignEnumLabel } from './campaignSupport'

const props = withDefaults(defineProps<{
  campaign: JsonRecord
  session: JsonRecord
  actions: JsonRecord[]
  isGm?: boolean
  busy?: boolean
}>(), {
  isGm: false,
  busy: false,
})

const emit = defineEmits<{
  submit: [payload: JsonRecord]
}>()

const { t } = useAppLocale()
const proposal = reactive({
  kind: 'task',
  title: '',
  summary: '',
  visibility: 'public',
  target_id: '',
})

const findAction = (type: string) => props.actions.find(a => String(a.type || '') === type) || null
const sessionLocked = computed(() => props.session.status === 'locked')
const pendingProposals = computed<JsonRecord[]>(() => (
  Array.isArray(props.campaign.proposals)
    ? (props.campaign.proposals as JsonRecord[]).filter(p => p.status === 'pending')
    : []
))
const entityGroups = computed(() => {
  const raw = props.campaign.entities
  if (!raw || typeof raw !== 'object') return []
  return Object.entries(raw as Record<string, unknown>)
    .filter(([, vals]) => Array.isArray(vals) && vals.length > 0)
    .map(([kind, vals]) => [kind, vals as JsonRecord[]] as const)
})

function setProposalField(field: 'kind' | 'title' | 'summary' | 'visibility' | 'target_id', value: string | number): void {
  proposal[field] = String(value ?? '')
}

function submitProposal(autoConfirm: boolean): void {
  if (!proposal.title.trim() || !proposal.summary.trim()) return
  emit('submit', {
    type: 'campaign.propose',
    kind: proposal.kind,
    title: proposal.title.trim(),
    summary: proposal.summary.trim(),
    visibility: proposal.visibility,
    target_id: proposal.target_id.trim(),
    ...(autoConfirm ? { auto_confirm: true } : {}),
  })
  proposal.title = ''
  proposal.summary = ''
  proposal.target_id = ''
}
</script>

<template>
  <div class="space-y-3 text-xs">
    <template v-if="sessionLocked">
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2">
        <div class="font-semibold text-[var(--text-primary)]">{{ t('campaignRecordsGmTool') }}</div>
        <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('campaignRecordIntro') }}</p>

        <div v-if="isGm && findAction('campaign.propose')" class="grid grid-cols-1 sm:grid-cols-2 gap-2" data-testid="campaign-record-form">
          <DfField for-id="campaign-record-kind" :label="t('campaignKindLabel')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect
                :id="id"
                size="xs"
                class="rounded-lg"
                :model-value="proposal.kind"
                @update:model-value="setProposalField('kind', $event)"
              >
                <option v-for="k in ['task', 'clue', 'fact', 'item', 'relationship']" :key="k" :value="k">{{ campaignEnumLabel('kind', k, t) }}</option>
              </DfSelect>
            </template>
          </DfField>
          <DfField for-id="campaign-record-visibility" :label="t('campaignVisibilityLabel')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect
                :id="id"
                size="xs"
                class="rounded-lg"
                :model-value="proposal.visibility"
                @update:model-value="setProposalField('visibility', $event)"
              >
                <option value="public">{{ t('campaignVisPublic') }}</option>
                <option value="gm">{{ t('campaignVisGm') }}</option>
              </DfSelect>
            </template>
          </DfField>
          <DfField for-id="campaign-record-title" :label="t('campaignRecordTitle')" class="sm:col-span-2 space-y-1">
            <template #default="{ id }">
              <DfInput
                :id="id"
                maxlength="120"
                class="h-8 rounded-lg px-2 text-xs"
                :model-value="proposal.title"
                @update:model-value="setProposalField('title', $event)"
              />
            </template>
          </DfField>
          <DfField for-id="campaign-record-target" :label="t('campaignTargetLabel')" class="sm:col-span-2 space-y-1">
            <template #default="{ id }">
              <DfInput
                :id="id"
                maxlength="120"
                class="h-8 rounded-lg px-2 text-xs"
                :model-value="proposal.target_id"
                @update:model-value="setProposalField('target_id', $event)"
              />
            </template>
          </DfField>
          <DfField for-id="campaign-record-summary" :label="t('campaignRecordSummary')" class="sm:col-span-2 space-y-1">
            <template #default="{ id }">
              <DfTextarea
                :id="id"
                :rows="2"
                maxlength="1000"
                class="rounded-lg p-2 text-xs"
                :model-value="proposal.summary"
                @update:model-value="setProposalField('summary', $event)"
              />
            </template>
          </DfField>
        </div>
        <div v-if="isGm && findAction('campaign.propose')" class="flex flex-wrap gap-2">
          <DfButton
            size="xs"
            variant="primary"
            data-testid="campaign-record-commit"
            :disabled="busy || !proposal.title || !proposal.summary"
            :loading="busy"
            @click="submitProposal(true)"
          >
            {{ t('campaignCommitNow') }}
          </DfButton>
          <DfButton
            size="xs"
            variant="outline"
            data-testid="campaign-record-propose"
            :disabled="busy || !proposal.title || !proposal.summary"
            :loading="busy"
            @click="submitProposal(false)"
          >
            {{ t('campaignAddProposal') }}
          </DfButton>
        </div>
      </div>

      <!-- Pending Proposals -->
      <div v-if="pendingProposals.length" class="space-y-2">
        <div v-for="item in pendingProposals" :key="String(item.proposal_id)" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3 flex flex-wrap items-center justify-between gap-2" data-testid="campaign-pending-proposal">
          <div class="space-y-0.5 min-w-0">
            <div class="text-[10.5px] uppercase tracking-wider text-[var(--text-muted)]">
              {{ campaignEnumLabel('kind', item.kind, t) }} · {{ campaignEnumLabel('visibility', item.visibility, t) }}
            </div>
            <strong class="text-[var(--text-primary)]">{{ item.title }}</strong>
            <p class="text-[var(--text-secondary)]">{{ item.summary }}</p>
          </div>
          <div v-if="isGm" class="flex gap-1.5">
            <DfButton size="xs" variant="primary" :loading="busy" :title="t('campaignConfirmRecord')" @click="emit('submit', { type: 'campaign.proposal.resolve', proposal_id: item.proposal_id, option: 'confirm' })">
              <Check class="h-3.5 w-3.5" />
            </DfButton>
            <DfButton size="xs" variant="danger" :loading="busy" :title="t('campaignRejectProposal')" @click="emit('submit', { type: 'campaign.proposal.resolve', proposal_id: item.proposal_id, option: 'reject' })">
              <X class="h-3.5 w-3.5" />
            </DfButton>
          </div>
        </div>
      </div>

      <!-- Confirmed Entities -->
      <div v-if="entityGroups.length" class="space-y-2">
        <div v-for="[kind, values] in entityGroups" :key="kind" class="space-y-1">
          <div class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ campaignEnumLabel('kind', kind, t) }}</div>
          <div v-for="ent in values" :key="String(ent.id)" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5">
            <div class="flex items-center justify-between gap-2">
              <strong class="text-[var(--text-primary)]">{{ ent.title }}</strong>
              <span v-if="ent.status" class="shrink-0 px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[10px] text-[var(--text-secondary)]">{{ campaignEnumLabel('status', ent.status, t) }}</span>
            </div>
            <p class="text-[var(--text-secondary)] mt-0.5">{{ ent.summary }}</p>
          </div>
        </div>
      </div>
      <p v-else class="text-[var(--text-muted)] py-3 text-center">{{ t('campaignNoRecords') }}</p>
    </template>
    <p v-else class="text-[var(--text-muted)] py-3 text-center">{{ t('campaignSessionIntro') }}</p>
  </div>
</template>
