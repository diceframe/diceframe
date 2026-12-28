<script setup lang="ts">
import { CheckCircle2, Circle, Loader2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import AgentAuthorizationPanel from './AgentAuthorizationPanel.vue'
import AgentCapabilitiesPanel from './AgentCapabilitiesPanel.vue'
import AgentExecutionSummary from './AgentExecutionSummary.vue'
import AgentTaskCard from './AgentTaskCard.vue'
import type {
  AgentApproval,
  AgentAuthorization,
  AgentAuthorizationMode,
  AgentContextPayload,
  AgentDraftReview,
  AgentTaskPlan,
  AgentTaskState,
} from './api'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  wide: boolean
  narrowPane: 'chat' | 'task' | 'capabilities'
  authorization: AgentAuthorization | null
  taskState: AgentTaskState | null
  taskPlan?: AgentTaskPlan | null
  agentContext: AgentContextPayload
  authBusy: boolean
  actionBusy: boolean
  pendingApproval: AgentApproval | null
  approvalInvalid: boolean
  activeDraftId: string
  activeDraftReview: AgentDraftReview | null
  sending: boolean
  gameKey?: string
}>()

const workspaceTab = defineModel<'task' | 'capabilities'>('workspaceTab', { required: true })

const emit = defineEmits<{
  authorize: [payload: { mode: AgentAuthorizationMode; scope: Record<string, string>; max_steps: number }]
  continueTask: []
  approve: []
  reject: []
  resume: []
  edit: []
  review: [payload: { draft_id: string; draft: unknown }]
  save: [draftId: string]
}>()

const { t } = useAppLocale()
</script>

<template>
  <aside
    class="flex flex-col min-h-0 overflow-hidden bg-[var(--bg-surface-1)]/55"
    :class="props.wide ? 'w-[300px] shrink-0 border-l border-[var(--border-subtle)]' : 'flex-1 w-full'"
  >
    <div v-if="props.wide" class="p-2 border-b border-[var(--border-subtle)] grid grid-cols-2 gap-1 text-[11px]">
      <button
        type="button"
        class="h-7 rounded-lg font-semibold cursor-pointer"
        :class="workspaceTab === 'task' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'"
        @click="workspaceTab = 'task'"
      >
        {{ t('agentWorkspaceTitle') }}
      </button>
      <button
        type="button"
        class="h-7 rounded-lg font-semibold cursor-pointer"
        :class="workspaceTab === 'capabilities' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'"
        @click="workspaceTab = 'capabilities'"
      >
        {{ t('agentCapabilitiesTitle') }}
      </button>
    </div>

    <div
      v-if="(props.wide && workspaceTab === 'task') || (!props.wide && props.narrowPane === 'task')"
      class="flex-1 overflow-y-auto p-3 space-y-3 text-xs"
    >
      <AgentAuthorizationPanel
        :authorization="props.authorization"
        :task="props.taskState"
        :context="props.agentContext"
        :busy="props.authBusy || props.actionBusy"
        @authorize="emit('authorize', $event)"
        @continue-task="emit('continueTask')"
      />

      <!-- Active Task Checklist Plan -->
      <section
        v-if="props.taskPlan?.steps?.length"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-2"
        data-testid="agent-task-plan-card"
      >
        <div class="flex items-center justify-between gap-2">
          <strong class="text-[11.5px] font-semibold text-[var(--text-primary)] truncate">
            {{ props.taskPlan.goal || props.taskPlan.intent || t('agentTaskPlanTitle') }}
          </strong>
          <span class="text-[10.5px] font-mono text-[var(--text-muted)] shrink-0">
            {{ props.taskPlan.steps.filter(s => s.status === 'done').length }}/{{ props.taskPlan.steps.length }}
          </span>
        </div>
        <ul class="space-y-1.5">
          <li
            v-for="(step, idx) in props.taskPlan.steps"
            :key="step.id || idx"
            class="flex items-start gap-1.5 text-[11px] leading-snug"
            :class="step.status === 'done' ? 'text-[var(--text-muted)] line-through' : 'text-[var(--text-secondary)]'"
          >
            <CheckCircle2 v-if="step.status === 'done'" class="h-3.5 w-3.5 text-[var(--success)] shrink-0 mt-0.5" />
            <Loader2 v-else-if="step.status === 'in_progress'" class="h-3.5 w-3.5 text-[var(--accent-strong)] animate-spin shrink-0 mt-0.5" />
            <Circle v-else class="h-3.5 w-3.5 text-[var(--text-muted)] shrink-0 mt-0.5" />
            <span class="min-w-0 break-words">{{ step.title || step.summary || step.path }}</span>
          </li>
        </ul>
      </section>

      <!-- Pending Approval Card with AgentExecutionSummary & Mutually Exclusive Approve/Resume -->
      <div v-if="props.pendingApproval" class="rounded-xl border border-[var(--warning)]/50 bg-[var(--warning-soft)] p-3 space-y-2.5">
        <strong class="block text-xs font-bold text-[var(--warning)]">{{ t('agentApprovalTitle') }}</strong>
        <p class="text-[11.5px] font-semibold text-[var(--text-primary)]">{{ props.pendingApproval.label || props.pendingApproval.tool }}</p>
        <p v-if="props.approvalInvalid" class="text-[11px] text-[var(--danger)] font-medium">{{ t('agentApprovalInvalid') }}</p>
        <AgentExecutionSummary :approval="props.pendingApproval" />
        <div class="flex flex-wrap gap-1.5">
          <DfButton
            v-if="!props.pendingApproval.resumable"
            size="xs"
            variant="primary"
            :loading="props.actionBusy"
            :disabled="props.actionBusy || props.approvalInvalid"
            @click="emit('approve')"
          >
            {{ t('agentApprovalConfirm') }}
          </DfButton>
          <DfButton
            v-else
            size="xs"
            variant="primary"
            :loading="props.actionBusy"
            :disabled="props.actionBusy || props.approvalInvalid"
            @click="emit('resume')"
          >
            {{ t('agentApprovalResume') }}
          </DfButton>
          <DfButton size="xs" variant="danger" :loading="props.actionBusy" :disabled="props.actionBusy" @click="emit('reject')">
            {{ t('agentApprovalReject') }}
          </DfButton>
        </div>
      </div>

      <!-- Structured Draft Review Card -->
      <AgentTaskCard
        v-if="props.activeDraftReview && props.activeDraftId"
        :draft-id="props.activeDraftId"
        :review="props.activeDraftReview"
        :busy="props.actionBusy"
        :streaming="props.sending"
        @edit="emit('edit')"
        @review="emit('review', $event)"
        @save="emit('save', $event)"
      />
    </div>

    <AgentCapabilitiesPanel
      v-else
      :game-key="props.gameKey"
    />
  </aside>
</template>
