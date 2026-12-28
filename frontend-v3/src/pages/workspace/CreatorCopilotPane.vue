<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  ArrowDown, Check, FileCode2, Paperclip, PanelRightClose, Play, RotateCcw,
  Send, ShieldCheck, Sparkles, Square, X,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import AssistantOrbAvatar, { type AssistantAvatarMood } from '@/features/assistant/AssistantOrbAvatar.vue'
import type { CreatorTask } from '@/features/assistant/api'
import AgentAuthorizationPanel from '@/features/assistant/AgentAuthorizationPanel.vue'
import AgentExecutionSummary from '@/features/assistant/AgentExecutionSummary.vue'
import AgentMessageItem, { type AgentUiMessage } from '@/features/assistant/AgentMessageItem.vue'
import { toRouterLocation, type SafeAgentNavigation } from '@/features/assistant/agentNavigation'
import { resolveCopilotStatusMeta, type CreatorValidation } from './creatorToolResults'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import {
  useCreatorCopilot,
  type CreatorFileChange,
  type StudioProjectKind,
} from './useCreatorCopilot'

const props = withDefaults(defineProps<{
  projectId: string
  projectKind: StudioProjectKind
  activeFilePath: string
  activeView?: string
  lastChange?: CreatorFileChange | null
  initialPrompt?: string
}>(), {
  activeView: 'overview',
  lastChange: null,
  initialPrompt: '',
})

const emit = defineEmits<{
  'files-changed': [change: CreatorFileChange]
  validation: [check: CreatorValidation]
  'jump-file': [path: string]
  'undo-ai': []
  collapse: []
}>()

const router = useRouter()
const { locale, t } = useAppLocale()
const toast = useToastStore()

const projectIdRef = computed(() => props.projectId)
const copilot = useCreatorCopilot({
  projectId: projectIdRef,
  locale,
  onFilesChanged: change => emit('files-changed', change),
  onValidation: check => emit('validation', check),
})

const {
  messages, sending, statusText, authorization, taskState,
  pendingApproval, approvalInvalid, authBusy, actionBusy, actionError, agentContext,
} = copilot

const draft = ref('')
const showAuthPanel = ref(false)
const attachActiveFile = ref(true)
const planFirst = ref(true)
const transcriptEl = ref<HTMLElement | null>(null)
const attachInput = ref<HTMLInputElement | null>(null)
const consumedInitialPrompt = ref('')
const pinnedToBottom = ref(true)
const hasUnreadBelow = ref(false)
const taskStatusMeta = computed(() =>
  resolveCopilotStatusMeta(taskState.value?.status, Boolean(pendingApproval.value), sending.value || actionBusy.value),
)
const canSteerNow = computed(() => Boolean(copilot.sessionId.value && (sending.value || actionBusy.value || pendingApproval.value)))

const orbMood = computed<AssistantAvatarMood>(() => {
  if (pendingApproval.value) return 'attention'
  if (sending.value || actionBusy.value) return 'thinking'
  if (taskState.value?.status === 'failed' || taskState.value?.error) return 'sad'
  if (taskState.value?.status === 'completed') return 'cheer'
  return 'idle'
})

const isAuthorized = computed(() =>
  Boolean(authorization.value && authorization.value.mode !== 'suggest'),
)

const starterPrompts = computed<Array<{ id: string; text: string }>>(() => {
  if (props.activeView === 'scenes') {
    return [
      { id: 'branch', text: t('creatorSceneAiExpandPrompt', { name: props.activeFilePath }) },
      { id: 'npcs', text: t('creatorAiPromptAdvNpcs') },
      { id: 'review', text: t('creatorAiPromptValidateFix') },
    ]
  }
  if (props.activeView === 'rule' || props.projectKind === 'rule') {
    return [
      { id: 'attrs', text: t('creatorAiPromptRuleAttrs') },
      { id: 'checks', text: t('creatorAiPromptRuleChecks') },
      { id: 'combat', text: t('creatorAiPromptRuleCombat') },
      { id: 'review', text: t('creatorAiPromptValidateFix') },
    ]
  }
  if (props.activeView === 'toolkit' || props.projectKind === 'toolkit') {
    return [
      { id: 'core', text: t('creatorAiPromptToolkitCore') },
      { id: 'schema', text: t('creatorAiPromptToolkitSchema') },
      { id: 'docs', text: t('creatorAiPromptToolkitDocs') },
      { id: 'review', text: t('creatorAiPromptValidateFix') },
    ]
  }
  return [
    { id: 'outline', text: t('creatorAiPromptAdvOutline') },
    { id: 'npcs', text: t('creatorAiPromptAdvNpcs') },
    { id: 'world', text: t('creatorAiPromptAdvWorld') },
    { id: 'review', text: t('creatorAiPromptValidateFix') },
  ]
})

function isNearBottom(el: HTMLElement): boolean {
  return el.scrollHeight - el.scrollTop - el.clientHeight <= 40
}
function onTranscriptScroll() {
  const el = transcriptEl.value
  if (!el) return
  if (isNearBottom(el)) { pinnedToBottom.value = true; hasUnreadBelow.value = false }
  else pinnedToBottom.value = false
}
function scrollToBottom(force = false) {
  void nextTick(() => {
    const el = transcriptEl.value
    if (!el) return
    if (force || pinnedToBottom.value) {
      el.scrollTop = el.scrollHeight
      pinnedToBottom.value = true
      hasUnreadBelow.value = false
    } else {
      hasUnreadBelow.value = true
    }
  })
}

watch(
  () => {
    const last = messages.value.at(-1)
    return [last?.id, last?.content, last?.tools?.map(tool => tool.status).join(),
      last?.error, pendingApproval.value?.approval_id, props.lastChange, actionError.value, sending.value, actionBusy.value]
  },
  () => scrollToBottom(false),
  { immediate: true, flush: 'post' },
)

function buildContextNote(includeFile: boolean, direct = false): string {
  const parts: string[] = []
  if (props.projectId) parts.push(`project_id=${props.projectId}`)
  if (props.activeView) parts.push(`view=${props.activeView}`)
  if (includeFile && props.activeFilePath) parts.push(`active_file=${props.activeFilePath}`)
  if (!direct && planFirst.value) parts.push('mode=plan_first_concise_before_writing')
  return parts.length ? `[Creator Context: ${parts.join(', ')}]` : ''
}

async function submitPrompt(text: string, includeFile = attachActiveFile.value, operation?: CreatorTask) {
  const value = text.trim()
  if (!value || sending.value || actionBusy.value || pendingApproval.value) return
  await copilot.send(value, buildContextNote(includeFile), false, operation)
}

async function onSend() {
  const value = draft.value.trim()
  if (!value) return
  if (sending.value || actionBusy.value || pendingApproval.value) {
    if (!copilot.sessionId.value) return
    const res = await copilot.steer(value)
    if (res.queued) {
      if (draft.value.trim() === value) draft.value = ''
      toast.success(res.invalidated_approval ? t('creatorAiSteerInvalidatedApproval') : t('creatorAiSteerSent'))
    } else if (res.rejected_reason === 'task_closed') {
      toast.info(t('creatorAiSteerRejectedClosed'))
    }
    return
  }
  draft.value = ''
  scrollToBottom(true)
  await submitPrompt(value, attachActiveFile.value)
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    void onSend()
  }
}

async function onAttachFile(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  const uploaded = await copilot.uploadAttachment(file)
  if (uploaded) {
    const note = uploaded.chars ? `${uploaded.name} (${uploaded.chars})` : uploaded.name
    draft.value = draft.value ? `${draft.value}\n[${t('creatorAiAttachedLabel')}: ${note}]` : `[${t('creatorAiAttachedLabel')}: ${note}]\n`
    toast.success(t('done'))
  }
}

function handleNavigate(nav: SafeAgentNavigation) {
  void router.push(toRouterLocation(nav))
}

async function enableQuickTaskAuth() {
  if (!props.projectId) return
  await copilot.grantAuthorization({
    mode: 'task',
    scope: { project_id: props.projectId },
    max_steps: 32,
  })
  if (!actionError.value && isAuthorized.value) toast.success(t('creatorAiAuthEnabledToast'))
}

function ask(prompt: string, opts?: { includeActiveFile?: boolean; direct?: boolean; operation?: CreatorTask }) {
  if (!prompt.trim()) return
  if (pendingApproval.value || sending.value || actionBusy.value) {
    draft.value = prompt
    scrollToBottom()
    return
  }
  void copilot.send(prompt, buildContextNote(opts?.includeActiveFile ?? attachActiveFile.value, opts?.direct), false, opts?.operation)
}

watch(
  () => [props.projectId, props.initialPrompt] as const,
  ([pid, initial]) => {
    const trimmed = (initial || '').trim()
    const key = `${pid}:${trimmed}`
    if (!pid || !trimmed || consumedInitialPrompt.value === key || messages.value.length > 0) return
    consumedInitialPrompt.value = key
    void submitPrompt(trimmed, false)
  },
  { immediate: true },
)

defineExpose({ ask, scrollToBottom })
</script>

<template>
  <aside
    data-guide-target="studio-copilot"
    class="flex flex-col h-full min-h-0 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/95 overflow-hidden"
    data-testid="creator-copilot-pane"
  >
    <!-- Copilot Header -->
    <header class="shrink-0 px-3.5 py-2.5 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2 bg-[var(--bg-surface-2)]/50">
      <div class="flex items-center gap-2 min-w-0 flex-1">
        <AssistantOrbAvatar :mood="orbMood" :size="28" class="shrink-0" />
        <div class="min-w-0">
          <h3 class="text-xs font-semibold text-[var(--text-primary)] truncate">{{ t('creatorAiTitle') }}</h3>
          <p class="text-[10.5px] text-[var(--text-muted)] truncate">
            {{ statusText || (sending ? t('generating') : t('creatorAiSubtitle')) }}
          </p>
        </div>
      </div>

      <div class="flex items-center gap-1 shrink-0">
        <button
          type="button"
          class="h-7 px-1.5 sm:px-2 rounded-lg border text-[10.5px] font-medium inline-flex items-center gap-1 cursor-pointer transition-colors"
          :class="isAuthorized ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
          :title="t('creatorAiAuthToggleTitle')"
          :aria-label="t('creatorAiAuthToggleTitle')"
          @click="showAuthPanel = !showAuthPanel"
        ><ShieldCheck class="h-3.5 w-3.5 shrink-0" /><span class="max-w-[64px] sm:max-w-none truncate">{{ isAuthorized ? t('creatorAiAuthActive') : t('creatorAiAuthSuggest') }}</span></button>
        <button type="button" class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer" :title="t('creatorAiNewChat')" :aria-label="t('creatorAiNewChat')" @click="copilot.clearConversation()"><RotateCcw class="h-3.5 w-3.5" /></button>
        <button type="button" class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer" :title="t('close')" :aria-label="t('close')" @click="emit('collapse')"><PanelRightClose class="h-3.5 w-3.5" /></button>
      </div>
    </header>

    <!-- Collapsible Task Authorization & Progress Drawer -->
    <div
      v-if="showAuthPanel || taskState?.status === 'budget_reached'"
      class="shrink-0 px-3 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/35 max-h-64 overflow-y-auto"
    >
      <AgentAuthorizationPanel
        :authorization="authorization"
        :task="taskState"
        :context="agentContext"
        :busy="authBusy"
        @authorize="copilot.grantAuthorization($event)"
        @continue-task="copilot.send(t('agentContinueTaskPrompt'), '', true)"
      />
    </div>
    <div
      v-else-if="taskStatusMeta || taskState"
      class="shrink-0 px-3.5 py-1.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/35 flex items-center justify-between gap-2 text-[11px]"
      data-testid="creator-copilot-task-status"
    >
      <span class="font-medium truncate" :class="taskStatusMeta?.tone === 'danger' ? 'text-[var(--danger)]' : taskStatusMeta?.tone === 'warning' ? 'text-[var(--warning)]' : taskStatusMeta?.tone === 'success' ? 'text-[var(--success)]' : 'text-[var(--text-secondary)]'">
        {{ taskStatusMeta ? t(taskStatusMeta.labelKey) : t('agentTaskProgress') }}
      </span>
      <span v-if="taskState" class="font-mono text-[var(--accent-strong)] shrink-0">
        {{ taskState.completed_steps }} / {{ taskState.total_steps || '—' }}
      </span>
    </div>

    <!-- Transcript / Empty Starter Guide -->
    <div ref="transcriptEl" class="relative flex-1 min-h-0 overflow-y-auto px-3.5 py-3.5 space-y-3" @scroll="onTranscriptScroll">
      <div v-if="!messages.length" class="space-y-3.5 pt-2">
        <div class="rounded-xl border border-[var(--accent-border)]/60 bg-[var(--accent-soft)]/35 p-3.5 space-y-2">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--accent-strong)]">
            <Sparkles class="h-4 w-4 shrink-0" />
            <span>{{ t('creatorAiWelcomeTitle') }}</span>
          </div>
          <p class="text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
            {{ t('creatorAiWelcomeDesc') }}
          </p>
          <div v-if="!isAuthorized" class="pt-1">
            <DfButton size="xs" variant="accent-soft" :loading="authBusy" @click="enableQuickTaskAuth">
              <ShieldCheck class="h-3.5 w-3.5" />
              <span>{{ t('creatorAiQuickAuthorize') }}</span>
            </DfButton>
          </div>
        </div>

        <div class="space-y-1.5">
          <p class="text-[11px] font-semibold text-[var(--text-muted)] px-0.5">{{ t('creatorAiTryPrompts') }}</p>
          <button
            v-for="item in starterPrompts"
            :key="item.id"
            type="button"
            class="w-full text-left rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 hover:border-[var(--accent-border)] hover:bg-[var(--bg-surface-2)] px-3 py-2.5 text-xs text-[var(--text-primary)] transition-colors cursor-pointer flex items-start gap-2"
            :disabled="sending || actionBusy"
            @click="submitPrompt(item.text, false, item.id === 'review' ? 'validate_fix' : 'edit')"
          >
            <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0 mt-0.5" />
            <span class="leading-snug">{{ item.text }}</span>
          </button>
        </div>
      </div>

      <AgentMessageItem
        v-for="(msg, idx) in messages"
        :key="msg.id"
        :message="msg"
        :is-last="idx === messages.length - 1"
        :sending="sending"
        :speaking="false"
        @retry="copilot.retryLast()"
        @navigate="handleNavigate"
        @toggle-speak="(_m: AgentUiMessage) => {}"
      />

      <!-- Inline Pending Approval Card -->
      <div
        v-if="pendingApproval"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/40 p-3 space-y-2.5 text-xs"
        data-testid="creator-copilot-approval"
      >
        <div class="flex items-center justify-between gap-2">
          <strong class="text-[var(--accent-strong)] truncate">{{ pendingApproval.label || pendingApproval.tool }}</strong>
          <span class="text-[10px] font-mono text-[var(--text-muted)]">{{ pendingApproval.tool }}</span>
        </div>
        <AgentExecutionSummary :approval="pendingApproval" />
        <p v-if="approvalInvalid" class="text-[11px] text-[var(--danger)]">{{ t('agentApprovalInvalid') }}</p>
        <div class="flex flex-wrap items-center gap-1.5">
          <DfButton v-if="pendingApproval.resumable && !approvalInvalid" size="xs" variant="primary" :loading="actionBusy" @click="copilot.handleApproval('resume')"><Play class="h-3 w-3" /><span>{{ t('agentApprovalResume') }}</span></DfButton>
          <DfButton v-else-if="!approvalInvalid" size="xs" variant="primary" :loading="actionBusy" @click="copilot.handleApproval('confirm')"><Check class="h-3 w-3" /><span>{{ t('agentApprovalConfirm') }}</span></DfButton>
          <DfButton size="xs" variant="outline" :disabled="actionBusy" @click="copilot.handleApproval('cancel')"><X class="h-3 w-3" /><span>{{ t('agentApprovalReject') }}</span></DfButton>
        </div>
      </div>

      <!-- Latest AI File Change Summary Card with Jump & Undo -->
      <div
        v-if="lastChange && lastChange.paths.length"
        class="rounded-xl border border-[color-mix(in_srgb,var(--success)_40%,transparent)] bg-[var(--success-soft)]/35 p-2.5 space-y-1.5 text-[11px]"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="font-semibold text-[var(--success)]">
            {{ t('creatorAiUpdatedSummary', { count: lastChange.paths.length }) }}
          </span>
          <button
            type="button"
            class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[10.5px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
            @click="emit('undo-ai')"
          >
            <RotateCcw class="h-3 w-3" />
            <span>{{ t('creatorUndoAiChange') }}</span>
          </button>
        </div>
        <div class="flex flex-wrap gap-1">
          <button
            v-for="p in lastChange.paths"
            :key="p"
            type="button"
            class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[10px] text-[var(--text-primary)] hover:border-[var(--accent-border)] cursor-pointer truncate max-w-[200px]"
            @click="emit('jump-file', p)"
          >
            {{ p }}
          </button>
        </div>
      </div>

      <p v-if="actionError" class="rounded-lg border border-[var(--danger)]/40 bg-[var(--danger-soft)] px-2.5 py-2 text-[11px] text-[var(--danger)]">
        {{ actionError }}
      </p>
      <div v-if="hasUnreadBelow" class="sticky bottom-1 flex justify-center pointer-events-none">
        <DfButton size="xs" variant="accent-soft" class="pointer-events-auto shadow-sm" data-testid="creator-copilot-jump-bottom" @click="scrollToBottom(true)">
          <ArrowDown class="h-3 w-3" /><span>{{ t('creatorAiNewMessagesBelow') }}</span>
        </DfButton>
      </div>
    </div>

    <!-- Composer Footer -->
    <footer class="shrink-0 p-3 border-t border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 space-y-2">
      <div class="flex items-center justify-between gap-1.5 text-[10.5px]">
        <div class="flex items-center gap-1.5 min-w-0">
          <button
            v-if="activeFilePath"
            type="button"
            class="h-8 sm:h-6 inline-flex items-center gap-1 px-2 rounded-md border transition-colors cursor-pointer max-w-[140px] truncate"
            :class="attachActiveFile
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/60 text-[var(--accent-strong)]'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)]'"
            :title="t('creatorAiActiveFileHint')"
            @click="attachActiveFile = !attachActiveFile"
          >
            <FileCode2 class="h-3 w-3 shrink-0" />
            <span class="truncate font-mono">{{ activeFilePath }}</span>
          </button>
          <button
            type="button"
            class="h-8 sm:h-6 inline-flex items-center gap-1 px-2 rounded-md border transition-colors cursor-pointer shrink-0"
            :class="planFirst
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/60 text-[var(--accent-strong)] font-medium'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)]'"
            :title="t('creatorAiPlanFirstHint')"
            @click="planFirst = !planFirst"
          >
            <span>{{ t('creatorAiPlanFirstLabel') }}</span>
          </button>
        </div>
        <input ref="attachInput" type="file" class="hidden" @change="onAttachFile" />
        <button
          type="button"
          class="h-8 sm:h-6 px-2 sm:px-1.5 rounded-md inline-flex items-center gap-1 text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer shrink-0"
          :title="t('agentAttachServerFile')"
          :aria-label="t('agentAttachServerFile')"
          @click="attachInput?.click()"
        >
          <Paperclip class="h-3 w-3" />
        </button>
      </div>

      <div class="flex items-end gap-2">
        <textarea
          v-model="draft"
          rows="2"
          :disabled="Boolean(pendingApproval) && !canSteerNow"
          :placeholder="canSteerNow ? t('creatorAiSteerPlaceholder') : (pendingApproval ? t('creatorAiWaitApproval') : t('creatorAiInputPlaceholder'))"
          class="flex-1 resize-none rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2 text-[16px] sm:text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--accent-border)] disabled:opacity-60"
          @keydown="onKeydown"
        />
        <DfButton v-if="(sending || actionBusy) && !draft.trim()" size="sm" variant="danger" class="shrink-0" :title="t('agentStopAction')" @click="copilot.stop()">
          <Square class="h-3.5 w-3.5" />
        </DfButton>
        <DfButton v-else size="sm" variant="primary" class="shrink-0" :disabled="!draft.trim() || (Boolean(pendingApproval) && !canSteerNow)" :title="t('send')" @click="onSend">
          <Send class="h-3.5 w-3.5" />
        </DfButton>
      </div>
    </footer>
  </aside>
</template>
