<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { PlayerSeat } from '@/api/types'
import type { JsonRecord } from '@/features/rulesets/api'
import { useAppLocale } from '@/lib/i18n'
import RecoveryGmSection from './RecoveryGmSection.vue'

const props = withDefaults(defineProps<{
  recoveryData: JsonRecord | null
  players?: PlayerSeat[]
  activeUserId: string
  isGm: boolean
  busy: boolean
}>(), {
  players: () => [],
})

const emit = defineEmits<{
  'recovery-action': [action: 'request' | 'approve' | 'reject' | 'claim' | 'reward' | 'luck', extra: JsonRecord]
}>()

const { t } = useAppLocale()

const requestKind = ref<'overnight' | 'therapy'>('overnight')
const requestActorUid = ref('')
const healerUid = ref('')
const skillId = ref('')

interface RecoveryActor {
  uid: string
  name: string
  eligible: boolean
  reason: string
  skills: Array<{ id: string; name: string }>
}

const actors = computed<RecoveryActor[]>(() => {
  const raw = props.recoveryData?.actors
  if (Array.isArray(raw) && raw.length) {
    return (raw as JsonRecord[]).map(row => ({
      uid: String(row.uid || ''),
      name: String(row.name || row.uid || ''),
      eligible: row.eligible !== false,
      reason: String(row.reason || ''),
      skills: Array.isArray(row.skills)
        ? (row.skills as JsonRecord[]).map(sk => ({
            id: String(sk.id || ''),
            name: String(sk.name || sk.id || ''),
          })).filter(sk => sk.id)
        : [],
    })).filter(row => row.uid)
  }
  return props.players.map(p => ({
    uid: p.user_id,
    name: String(p.character_name || p.name || p.user_id),
    eligible: true,
    reason: '',
    skills: [],
  }))
})

const actorOptions = computed(() =>
  actors.value.map(a => ({ value: a.uid, label: a.name })),
)

const availableKinds = computed<Array<{ value: 'overnight' | 'therapy'; label: string }>>(() => {
  const raw = props.recoveryData?.actions
  const ids = Array.isArray(raw) && raw.length
    ? (raw as JsonRecord[])
        .map(a => String(a.id || ''))
        .filter((id): id is 'overnight' | 'therapy' => id === 'overnight' || id === 'therapy')
    : (['overnight', 'therapy'] as const)
  return Array.from(new Set(ids)).map(id => ({
    value: id,
    label: id === 'therapy' ? t('recoveryKindTherapy') : t('recoveryKindOvernight'),
  }))
})

const healerActors = computed(() => {
  const skilled = actors.value.filter(a => a.skills.length > 0)
  return skilled.length ? skilled : actors.value
})

const healerOptions = computed(() =>
  healerActors.value.map(a => ({ value: a.uid, label: a.name })),
)

const selectedHealer = computed(() =>
  actors.value.find(a => a.uid === healerUid.value) || null,
)

const skillOptions = computed(() =>
  (selectedHealer.value?.skills || []).map(sk => ({ value: sk.id, label: sk.name })),
)

const managedResourceOptions = computed(() => {
  const raw = props.recoveryData?.managed_resources
  const fromApi = Array.isArray(raw) ? raw.map(String).filter(Boolean) : []
  const keys = fromApi.length ? fromApi : ['sanity', 'luck']
  return Array.from(new Set(keys)).map(key => ({
    value: key,
    label: key === 'sanity' ? t('recoveryResourceSanity') : key === 'luck' ? t('recoveryResourceLuck') : key,
  }))
})

const blockers = computed<string[]>(() =>
  Array.isArray(props.recoveryData?.blockers)
    ? props.recoveryData!.blockers.map(String).filter(Boolean)
    : [],
)

const recoverySources = computed<JsonRecord[]>(() => {
  const raw = props.recoveryData?.sources || props.recoveryData?.requests || props.recoveryData?.pending || props.recoveryData?.items
  if (Array.isArray(raw)) return raw as JsonRecord[]
  if (raw && typeof raw === 'object') return Object.values(raw as Record<string, JsonRecord>)
  return []
})

const receipts = computed<JsonRecord[]>(() =>
  Array.isArray(props.recoveryData?.receipts) ? (props.recoveryData!.receipts as JsonRecord[]) : [],
)

const intermissionOptions = computed(() => {
  const list = Array.isArray(props.recoveryData?.intermissions) ? (props.recoveryData!.intermissions as JsonRecord[]) : []
  return list
    .map(row => ({
      value: String(row.id || ''),
      label: row.round ? t('paymentHistoryRound', { round: row.round }) : String(row.id || ''),
    }))
    .filter(opt => opt.value)
})

watch(
  () => [props.recoveryData, props.activeUserId, props.players.length],
  () => {
    const firstKind = availableKinds.value[0]?.value
    if (firstKind && !availableKinds.value.some(k => k.value === requestKind.value)) {
      requestKind.value = firstKind
    }
    const defaultActor = props.activeUserId || actors.value[0]?.uid || ''
    if (!requestActorUid.value || !actors.value.some(a => a.uid === requestActorUid.value)) {
      requestActorUid.value = defaultActor
    }
    if (!healerUid.value || !healerActors.value.some(a => a.uid === healerUid.value)) {
      healerUid.value = healerActors.value[0]?.uid || ''
    }
  },
  { immediate: true },
)

watch(
  selectedHealer,
  (healer) => {
    const skills = healer?.skills || []
    if (!skills.some(sk => sk.id === skillId.value)) {
      skillId.value = skills[0]?.id || ''
    }
  },
  { immediate: true },
)

const effectiveRequestActor = computed(() =>
  props.isGm ? (requestActorUid.value || props.activeUserId) : props.activeUserId,
)

const canSubmitRequest = computed(() => {
  if (!effectiveRequestActor.value || blockers.value.length > 0) return false
  if (requestKind.value === 'therapy') return Boolean(healerUid.value && skillId.value)
  return true
})

function actorName(uid?: unknown): string {
  const id = String(uid || '')
  return actors.value.find(a => a.uid === id)?.name || id
}

function sourceIdOf(row: JsonRecord): string {
  return String(row.source_id || row.id || '')
}

function canClaimSource(row: JsonRecord): boolean {
  if (String(row.status || '') !== 'approved') return false
  return props.isGm || String(row.actor_uid || '') === props.activeUserId
}

function submitRequest() {
  if (!canSubmitRequest.value) return
  const payload: JsonRecord = {
    kind: requestKind.value,
    actor_uid: effectiveRequestActor.value,
  }
  if (requestKind.value === 'therapy') {
    payload.healer_uid = healerUid.value
    payload.skill_id = skillId.value
  }
  emit('recovery-action', 'request', payload)
}
</script>

<template>
  <div class="space-y-4 text-xs">
    <DfAlert v-if="blockers.length" variant="warning" data-testid="recovery-blockers">
      {{ blockers.join(' · ') }}
    </DfAlert>

    <!-- Request Recovery Form (strict whitelist: kind, actor_uid, optional healer_uid, skill_id) -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
      <div class="font-semibold text-[var(--text-primary)]">{{ t('recoveryRequest') }}</div>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <DfField :label="t('recoveryKindLabel')">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              v-model="requestKind"
              :options="availableKinds"
              :disabled="busy"
              :aria-label="t('recoveryKindLabel')"
              data-testid="recovery-kind-select"
            />
          </template>
        </DfField>
        <DfField v-if="isGm" :label="t('recoveryTargetActorLabel')">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              v-model="requestActorUid"
              :options="actorOptions"
              :disabled="busy"
              :aria-label="t('recoveryTargetActorLabel')"
              data-testid="recovery-actor-select"
            />
          </template>
        </DfField>
      </div>

      <div v-if="requestKind === 'therapy'" class="grid grid-cols-1 sm:grid-cols-2 gap-3" data-testid="recovery-therapy-fields">
        <DfField :label="t('recoveryHealerLabel')">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              v-model="healerUid"
              :options="healerOptions"
              :disabled="busy"
              :aria-label="t('recoveryHealerLabel')"
              data-testid="recovery-healer-select"
            />
          </template>
        </DfField>
        <DfField :label="t('recoverySkillLabel')">
          <template #default="{ id }">
            <DfSelect
              v-if="skillOptions.length"
              :id="id"
              v-model="skillId"
              :options="skillOptions"
              :disabled="busy"
              :aria-label="t('recoverySkillLabel')"
              data-testid="recovery-skill-select"
            />
            <DfInput
              v-else
              :id="id"
              v-model="skillId"
              type="text"
              :disabled="busy"
              :placeholder="t('recoverySkillPlaceholder')"
              data-testid="recovery-skill-input"
            />
          </template>
        </DfField>
      </div>

      <div class="flex justify-end">
        <DfButton
          size="xs"
          variant="primary"
          :loading="busy"
          :disabled="!canSubmitRequest"
          data-testid="recovery-request-btn"
          @click="submitRequest"
        >
          {{ t('recoveryRequest') }}
        </DfButton>
      </div>
    </section>

    <!-- Pending / Approved Sources List (per-row Claim, Approve, Reject) -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-2.5">
      <div class="font-semibold text-[var(--text-primary)]">{{ t('recoverySourcesTitle') }}</div>
      <div v-if="!recoverySources.length" class="text-[var(--text-muted)]">{{ t('none') }}</div>
      <div
        v-for="(req, idx) in recoverySources"
        :key="sourceIdOf(req) || idx"
        class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 flex flex-wrap items-center justify-between gap-2"
        data-testid="recovery-source-row"
      >
        <div class="min-w-0 space-y-0.5">
          <strong class="block text-[var(--text-primary)] truncate">
            {{ actorName(req.actor_uid) }} · {{ req.kind || '' }}
            <span v-if="req.resource_key" class="font-mono text-[var(--accent-strong)]">
              ({{ req.resource_key }} {{ req.resource_delta ?? '' }})
            </span>
          </strong>
          <p v-if="req.reason" class="text-[11px] text-[var(--text-secondary)] truncate">{{ req.reason }}</p>
          <span v-if="req.status" class="text-[10.5px] font-mono text-[var(--text-muted)]">{{ req.status }}</span>
        </div>
        <div class="flex items-center gap-1.5 shrink-0">
          <DfButton
            v-if="canClaimSource(req)"
            size="xs"
            variant="primary"
            :loading="busy"
            :disabled="blockers.length > 0"
            :data-testid="`recovery-claim-${sourceIdOf(req)}`"
            @click="emit('recovery-action', 'claim', { source_id: sourceIdOf(req) })"
          >
            {{ t('recoveryClaim') }}
          </DfButton>
          <template v-if="isGm && req.status === 'pending'">
            <DfButton
              size="xs"
              variant="primary"
              :loading="busy"
              :disabled="blockers.length > 0"
              :data-testid="`recovery-approve-${sourceIdOf(req)}`"
              @click="emit('recovery-action', 'approve', { source_id: sourceIdOf(req) })"
            >
              {{ t('recoveryApprove') }}
            </DfButton>
            <DfButton
              size="xs"
              variant="danger"
              :loading="busy"
              :data-testid="`recovery-reject-${sourceIdOf(req)}`"
              @click="emit('recovery-action', 'reject', { source_id: sourceIdOf(req) })"
            >
              {{ t('recoveryReject') }}
            </DfButton>
          </template>
        </div>
      </div>
    </section>

    <RecoveryGmSection
      v-if="isGm"
      :actor-options="actorOptions"
      :managed-resource-options="managedResourceOptions"
      :intermission-options="intermissionOptions"
      :default-actor-uid="activeUserId"
      :blocked="blockers.length > 0"
      :busy="busy"
      @recovery-action="(action, extra) => emit('recovery-action', action, extra)"
    />

    <!-- Settled Receipts -->
    <section v-if="receipts.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3.5 space-y-1.5">
      <div class="font-semibold text-[var(--text-primary)]">{{ t('recoveryReceiptsTitle') }}</div>
      <div
        v-for="(rc, idx) in receipts"
        :key="String(rc.source_id || idx)"
        class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-1.5 flex items-center justify-between gap-2"
      >
        <span class="truncate text-[var(--text-primary)]">{{ actorName(rc.actor_uid) }} · {{ rc.kind || '' }}</span>
        <span class="font-mono text-[var(--accent-strong)] shrink-0">{{ rc.resource_key }}: {{ rc.before }} → {{ rc.after }}</span>
      </div>
    </section>
  </div>
</template>
