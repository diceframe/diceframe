<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { errorMessage } from '@/api/client'
import { rulesetGameplayApi, type JsonRecord, type RestVote } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  gameKey: string
  targetUid: string
  restType: 'short' | 'long'
  revision: number
  session: JsonRecord | null
  plans: JsonRecord[]
  isGm?: boolean
  busy: boolean
}>(), {
  isGm: false,
})

const emit = defineEmits<{ agree: []; refresh: [] }>()

const { t } = useAppLocale()
const toast = useToastStore()
const working = ref(false)

const status = computed(() => String(props.session?.status || 'idle'))
const participants = computed<JsonRecord[]>(() => (
  Array.isArray(props.session?.participants) ? props.session!.participants as JsonRecord[] : []
))
const active = computed(() => ['collecting', 'awaiting_approval', 'resolving'].includes(status.value))
const restLabel = computed(() => (
  String(props.session?.rest || props.restType) === 'long' ? t('rulesetRestLong') : t('rulesetRestShort')
))
const openPlans = computed(() => props.plans.filter(row => (
  ['active', 'paused'].includes(String(row.status || ''))
)))

function voteLabel(vote: unknown): string {
  if (vote === 'agree') return t('restVoteAgree')
  if (vote === 'agree_abstain') return t('restVoteAgreeAbstain')
  if (vote === 'disagree') return t('restVoteDisagree')
  return t('restVotePending')
}

async function act(run: () => Promise<unknown>): Promise<void> {
  if (working.value || props.busy) return
  working.value = true
  try {
    await run()
    toast.success(t('saved'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    working.value = false
  }
}

async function castVote(vote: RestVote): Promise<void> {
  if (vote === 'agree') {
    emit('agree')
    return
  }
  await act(() => rulesetGameplayApi.submitRest(
    props.gameKey,
    props.targetUid,
    props.restType,
    {},
    props.revision,
    `rest-vote-${Date.now()}`,
    { vote },
  ))
}

async function decideRest(approve: boolean): Promise<void> {
  await act(() => rulesetGameplayApi.decideRest(
    props.gameKey, approve, `rest-dec-${Date.now()}`,
  ))
}

async function togglePlan(userId: string, resume: boolean): Promise<void> {
  await act(() => (
    resume
      ? rulesetGameplayApi.resumeRestPlan(props.gameKey, userId)
      : rulesetGameplayApi.pauseRestPlan(props.gameKey, userId)
  ))
}
</script>

<template>
  <div v-if="active || openPlans.length" class="space-y-3">
    <div
      v-if="active"
      class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-4 py-3 space-y-2.5"
      data-testid="rest-vote-bar"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="text-xs font-semibold text-[var(--accent-strong)]">
          {{ restLabel }} · {{ t('restVoteTitle') }}
        </span>
        <span v-if="session?.blocked" class="text-[11px] text-[var(--danger)]">
          {{ t('restVoteBlocked') }}
        </span>
      </div>

      <ul class="space-y-1.5 text-xs">
        <li
          v-for="row in participants"
          :key="String(row.user_id)"
          class="flex items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-2.5 py-1.5"
        >
          <span class="font-medium text-[var(--text-primary)]">{{ row.character_name }}</span>
          <span
            :class="row.vote === 'disagree'
              ? 'text-[var(--danger)]'
              : row.vote ? 'text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'"
          >
            {{ voteLabel(row.vote) }}
          </span>
        </li>
      </ul>

      <div v-if="status === 'collecting'" class="flex flex-wrap gap-1.5">
        <DfButton
          size="xs"
          variant="primary"
          :disabled="working || busy"
          data-testid="rest-vote-agree"
          @click="castVote('agree')"
        >
          {{ t('restVoteAgree') }}
        </DfButton>
        <DfButton
          size="xs"
          variant="outline"
          :disabled="working || busy"
          data-testid="rest-vote-abstain"
          @click="castVote('agree_abstain')"
        >
          {{ t('restVoteAgreeAbstain') }}
        </DfButton>
        <DfButton
          size="xs"
          variant="danger"
          :disabled="working || busy"
          data-testid="rest-vote-disagree"
          @click="castVote('disagree')"
        >
          {{ t('restVoteDisagree') }}
        </DfButton>
      </div>

      <div
        v-if="status === 'awaiting_approval'"
        class="flex flex-wrap items-center justify-between gap-2 text-xs"
      >
        <span class="font-semibold text-[var(--accent-strong)]">{{ t('restVoteAwaitingApproval') }}</span>
        <div v-if="isGm" class="flex gap-1.5">
          <DfButton
            size="xs"
            variant="primary"
            :disabled="working || busy"
            data-testid="rest-decide-approve"
            @click="decideRest(true)"
          >
            <Check class="h-3.5 w-3.5" /><span>{{ t('rulesetRestApprove') }}</span>
          </DfButton>
          <DfButton
            size="xs"
            variant="danger"
            :disabled="working || busy"
            data-testid="rest-decide-reject"
            @click="decideRest(false)"
          >
            <X class="h-3.5 w-3.5" /><span>{{ t('rulesetRestReject') }}</span>
          </DfButton>
        </div>
      </div>
    </div>

    <div
      v-if="openPlans.length"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-4 py-3 space-y-2"
      data-testid="rest-plan-list"
    >
      <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('restPlanTitle') }}</div>
      <div
        v-for="plan in openPlans"
        :key="String(plan.user_id)"
        class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-2.5 py-1.5 text-xs"
      >
        <span class="font-medium text-[var(--text-primary)]">
          {{ plan.character_name }} · {{ String(plan.rest) === 'long' ? t('rulesetRestLong') : t('rulesetRestShort') }}
        </span>
        <span class="text-[var(--text-muted)]">
          {{ String(plan.status) === 'paused'
            ? t('restPlanPaused')
            : t('restPlanActive', { minutes: String(plan.remaining_minutes ?? '') }) }}
        </span>
        <DfButton
          v-if="String(plan.user_id) === targetUid"
          size="xs"
          variant="outline"
          :disabled="working || busy"
          :data-testid="`rest-plan-${plan.status}`"
          @click="togglePlan(String(plan.user_id), String(plan.status) === 'paused')"
        >
          {{ String(plan.status) === 'paused' ? t('restPlanResume') : t('restPlanPause') }}
        </DfButton>
      </div>
    </div>
  </div>
</template>
