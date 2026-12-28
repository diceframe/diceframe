<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Layers, Maximize2, Minimize2, PanelRight, Plus, RotateCcw, Trash2, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import AssistantOrbAvatar, { type AssistantAvatarMood } from './AssistantOrbAvatar.vue'
import AgentChatPane from './AgentChatPane.vue'
import AgentWorkspacePane from './AgentWorkspacePane.vue'
import type { SafeAgentNavigation } from './agentNavigation'
import { toRouterLocation } from './agentNavigation'
import { useAgentChat } from './useAgentChat'
import { useAgentSpeech } from './useAgentSpeech'
import { useAssistantVoice } from './useAssistantVoice'
import { resetAssistantGeometry, useAssistantGeometry, type ResizeEdge } from './useAssistantShell'
import { useAppLocale } from '@/lib/i18n'
import { useGamesStore } from '@/stores/useGamesStore'
import { useToastStore } from '@/stores/useToastStore'

const RESIZE_EDGES: ResizeEdge[] = ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw']

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const gamesStore = useGamesStore()
const toast = useToastStore()

const open = ref(false)
const showSessions = ref(false)
const showWorkspace = ref(true)
const narrowPane = ref<'chat' | 'task' | 'capabilities'>('chat')
const workspaceTab = ref<'task' | 'capabilities'>('task')
const launcherHover = ref(false)
const chatPaneRef = ref<{ scrollToBottom: () => Promise<void> } | null>(null)

const isPlayRoute = computed(() => route.name === 'play')
const geo = useAssistantGeometry(isPlayRoute)

async function scrollBottom() {
  await chatPaneRef.value?.scrollToBottom()
}

const chat = useAgentChat({
  wide: geo.wide,
  narrowPane,
  workspaceTab,
  showWorkspace,
  scrollBottom,
})
const {
  threads, activeThreadId, draft, sending, statusText, authorization, taskState, taskPlan, queuedSteerCount, pendingApproval,
  activeDraftId, activeDraftReview, authBusy, actionBusy, messages, agentContext, approvalInvalid,
  createThread, deleteThread, restoreServerSession, sendPrompt, retryLastTurn, continueBudgetedTask,
  stopGeneration, handleAuthorize, handleApproval, invalidateApprovalForDraft, handleDraftReview,
  handleDraftSave, handleServerAttach,
} = chat

const voice = useAssistantVoice((txt) => {
  draft.value = draft.value ? `${draft.value} ${txt}` : txt
})
const voiceState = computed(() => ({
  recording: voice.recording.value,
  transcribing: voice.transcribing.value,
  interim: voice.interim.value,
  engine: voice.engine.value,
}))
const { speakingId, toggleSpeakMsg } = useAgentSpeech(locale)

const orbMood = computed<AssistantAvatarMood>(() => {
  if (pendingApproval.value) return 'attention'
  if (sending.value || actionBusy.value) return 'thinking'
  if (voice.recording.value) return 'listening'
  if (speakingId.value) return 'speaking'
  if (taskState.value?.status === 'failed' || taskState.value?.error) return 'sad'
  if (taskState.value?.status === 'completed') return 'cheer'
  if (launcherHover.value && !open.value) return 'happy'
  return 'idle'
})

// Wide mode (>= 760px): side-by-side split. Narrow mode (< 760px): full-width tab switcher (never squashes chat!).
const showSideWorkspace = computed(() => geo.wide.value && showWorkspace.value)
const showChatPane = computed(() => geo.wide.value || narrowPane.value === 'chat')
const showNarrowWorkspace = computed(() => !geo.wide.value && narrowPane.value !== 'chat')

function toggleWorkspaceButton() {
  if (geo.wide.value) {
    showWorkspace.value = !showWorkspace.value
  } else {
    narrowPane.value = narrowPane.value === 'chat' ? workspaceTab.value : 'chat'
  }
}

function followNavigation(nav: SafeAgentNavigation) {
  if (geo.compact.value) open.value = false
  void router.push(toRouterLocation(nav))
}

function toggleVoice() {
  void voice.toggle(locale.value)
}

function onLauncherPointerUp(e: PointerEvent) {
  if (geo.onLauncherUp(e)) open.value = !open.value
}

function onLauncherClick(e: MouseEvent) {
  if (geo.consumeLauncherClick(e)) return
  open.value = !open.value
}

watch(voice.error, (code) => {
  if (!code) return
  if (code === 'mic-denied') toast.error(t('asrMicDenied'))
  else if (code === 'unsupported') toast.error(t('voiceUnsupported'))
  else toast.error(code)
})
watch(open, (v) => {
  if (v) {
    void restoreServerSession()
    void scrollBottom()
  }
})
</script>

<template>
  <Teleport to="body">
    <button
      type="button"
      data-guide-target="df-agent-launcher"
      class="fixed z-[var(--z-overlay)] h-11 w-11 sm:h-14 sm:w-14 bg-transparent border-0 p-0 grid place-items-center transition-transform hover:scale-105 cursor-grab active:cursor-grabbing touch-none select-none"
      :class="geo.launcherDragging.value ? 'scale-105' : ''"
      :style="geo.launcherStyle.value"
      :title="t('aiAssistantTitle')"
      @mouseenter="launcherHover = true"
      @mouseleave="launcherHover = false"
      @pointerdown="geo.onLauncherDown"
      @pointermove="geo.onLauncherMove"
      @pointerup="onLauncherPointerUp"
      @pointercancel="geo.onLauncherCancel"
      @click="onLauncherClick"
    >
      <AssistantOrbAvatar :mood="orbMood" :size="geo.compact.value ? 42 : 54" :has-badge="Boolean(pendingApproval)" hands />
    </button>

    <section
      v-show="open"
      class="df-liquid-glass fixed z-[var(--z-modal)] flex flex-col overflow-hidden"
      :class="geo.compact.value ? 'inset-0 h-dvh rounded-none pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)]' : 'rounded-2xl'"
      :style="geo.windowStyle.value"
    >
      <template v-if="!geo.compact.value">
        <span
          v-for="edge in RESIZE_EDGES"
          :key="edge"
          class="absolute z-20"
          :class="{
            'top-0 inset-x-2 h-1.5 cursor-ns-resize': edge === 'n',
            'bottom-0 inset-x-2 h-1.5 cursor-ns-resize': edge === 's',
            'right-0 inset-y-2 w-1.5 cursor-ew-resize': edge === 'e',
            'left-0 inset-y-2 w-1.5 cursor-ew-resize': edge === 'w',
            'top-0 right-0 h-3 w-3 cursor-nesw-resize': edge === 'ne',
            'top-0 left-0 h-3 w-3 cursor-nwse-resize': edge === 'nw',
            'bottom-0 right-0 h-3 w-3 cursor-nwse-resize': edge === 'se',
            'bottom-0 left-0 h-3 w-3 cursor-nesw-resize': edge === 'sw',
          }"
          @pointerdown="geo.startResize($event, edge)"
        />
      </template>

      <header
        class="h-12 px-3.5 shrink-0 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2 select-none"
        :class="geo.compact.value ? '' : 'cursor-move'"
        @pointerdown="geo.startMove"
      >
        <div class="flex items-center gap-2 min-w-0">
          <AssistantOrbAvatar :mood="orbMood" :size="30" :has-badge="Boolean(pendingApproval)" :hands="false" />
          <div class="min-w-0">
            <strong class="block text-[13px] font-bold text-[var(--text-primary)] truncate">{{ t('aiAssistantTitle') }}</strong>
            <small v-if="statusText" class="block text-[10.5px] text-[var(--accent-strong)] truncate">{{ statusText }}</small>
          </div>
        </div>
        <div class="flex items-center gap-1 shrink-0">
          <button
            type="button"
            class="h-9 sm:h-7 px-2.5 sm:px-2 rounded-lg text-[11px] inline-flex items-center gap-1 cursor-pointer"
            :class="showSessions ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)] hover:bg-[var(--bg-hover)]'"
            :title="t('agentSessions')"
            @click="showSessions = !showSessions"
          >
            <Layers class="h-3.5 w-3.5" />
            <span class="hidden sm:inline">{{ threads.length }}</span>
          </button>
          <button
            type="button"
            class="h-9 w-9 sm:h-7 sm:w-7 rounded-lg grid place-items-center cursor-pointer"
            :class="(geo.wide.value ? showWorkspace : narrowPane !== 'chat') ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)] hover:bg-[var(--bg-hover)]'"
            :title="t('agentWorkspaceTitle')"
            @click="toggleWorkspaceButton"
          >
            <PanelRight class="h-3.5 w-3.5" />
          </button>
          <button
            v-if="!geo.compact.value"
            type="button"
            class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer"
            :title="geo.wide.value ? t('agentResetWindow') : t('agentWorkspaceTitle')"
            @click="geo.toggleWidePreset()"
          >
            <Minimize2 v-if="geo.wide.value" class="h-3.5 w-3.5" />
            <Maximize2 v-else class="h-3.5 w-3.5" />
          </button>
          <button
            v-if="!geo.compact.value"
            type="button"
            class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:bg-[var(--bg-hover)] cursor-pointer"
            :title="t('agentResetWindow')"
            @click="resetAssistantGeometry()"
          >
            <RotateCcw class="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            class="h-9 w-9 sm:h-7 sm:w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer"
            :aria-label="t('close')"
            @click="open = false"
          >
            <X class="h-4 w-4" />
          </button>
        </div>
      </header>

      <!-- Narrow-screen full-width tab switcher (prevents chat collapsing below 170px) -->
      <nav v-if="!geo.wide.value" class="px-3 py-1.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/70 grid grid-cols-3 gap-1 text-[11px] shrink-0">
        <button
          type="button"
          class="h-9 sm:h-7 rounded-lg font-semibold cursor-pointer"
          :class="narrowPane === 'chat' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'"
          @click="narrowPane = 'chat'"
        >
          {{ t('agentChatTab') }}
        </button>
        <button
          type="button"
          class="h-9 sm:h-7 rounded-lg font-semibold cursor-pointer inline-flex items-center justify-center gap-1"
          :class="narrowPane === 'task' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'"
          @click="narrowPane = 'task'"
        >
          <span>{{ t('agentWorkspaceTitle') }}</span>
          <span v-if="pendingApproval" class="h-2 w-2 rounded-full bg-[var(--warning)]" />
        </button>
        <button
          type="button"
          class="h-9 sm:h-7 rounded-lg font-semibold cursor-pointer"
          :class="narrowPane === 'capabilities' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'"
          @click="narrowPane = 'capabilities'"
        >
          {{ t('agentCapabilitiesTitle') }}
        </button>
      </nav>

      <div v-if="showSessions" class="px-3 py-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 flex items-center gap-1.5 overflow-x-auto shrink-0">
        <DfButton size="xs" variant="accent-soft" @click="createThread()">
          <Plus class="h-3 w-3" />
          <span>{{ t('agentNewSession') }}</span>
        </DfButton>
        <div
          v-for="th in threads"
          :key="th.id"
          class="inline-flex items-center gap-1 h-7 pl-2.5 pr-1 rounded-lg border text-xs shrink-0 cursor-pointer"
          :class="th.id === activeThreadId
            ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
          @click="activeThreadId = th.id"
        >
          <span class="max-w-[120px] truncate">{{ th.title }}</span>
          <button type="button" class="h-7 w-7 sm:h-5 sm:w-5 rounded grid place-items-center hover:text-[var(--danger)] cursor-pointer" @click.stop="deleteThread(th.id)" :aria-label="t('agentDeleteSession')">
            <Trash2 class="h-3 w-3" />
          </button>
        </div>
      </div>

      <div class="flex-1 min-h-0 flex overflow-hidden">
        <!-- Left: Live Streaming Conversation -->
        <AgentChatPane
          v-show="showChatPane"
          ref="chatPaneRef"
          v-model:draft="draft"
          :messages="messages"
          :sending="sending"
          :speaking-id="speakingId"
          :task-state="taskState"
          :queued-steer-count="queuedSteerCount"
          :action-busy="actionBusy"
          :voice="voiceState"
          @retry="retryLastTurn"
          @navigate="followNavigation"
          @toggle-speak="toggleSpeakMsg"
          @send="sendPrompt"
          @stop="stopGeneration"
          @attach="handleServerAttach"
          @toggle-voice="toggleVoice"
          @continue-task="continueBudgetedTask"
        />

        <!-- Right (Wide) or Full-Width (Narrow): Task Workspace & Capabilities -->
        <AgentWorkspacePane
          v-if="showSideWorkspace || showNarrowWorkspace"
          v-model:workspace-tab="workspaceTab"
          :wide="geo.wide.value"
          :narrow-pane="narrowPane"
          :authorization="authorization"
          :task-state="taskState"
          :task-plan="taskPlan"
          :agent-context="agentContext"
          :auth-busy="authBusy"
          :action-busy="actionBusy"
          :pending-approval="pendingApproval"
          :approval-invalid="approvalInvalid"
          :active-draft-id="activeDraftId"
          :active-draft-review="activeDraftReview"
          :sending="sending"
          :game-key="gamesStore.currentGameKey || undefined"
          @authorize="handleAuthorize"
          @continue-task="continueBudgetedTask"
          @approve="handleApproval('approve')"
          @reject="handleApproval('reject')"
          @resume="handleApproval('resume')"
          @edit="invalidateApprovalForDraft"
          @review="handleDraftReview"
          @save="handleDraftSave"
        />
      </div>
    </section>
  </Teleport>
</template>
