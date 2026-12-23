<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  FileUp, Layers, Maximize2, Mic, Minimize2,
  PanelRight, Plus, RotateCcw, Send, Square, Trash2, X,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import AssistantOrbAvatar, { type AssistantAvatarMood } from './AssistantOrbAvatar.vue'
import AgentAuthorizationPanel from './AgentAuthorizationPanel.vue'
import AgentCapabilitiesPanel from './AgentCapabilitiesPanel.vue'
import AgentExecutionSummary from './AgentExecutionSummary.vue'
import AgentMessageItem, { type AgentUiMessage } from './AgentMessageItem.vue'
import AgentTaskCard from './AgentTaskCard.vue'
import {
  authorizeAssistantAgent,
  cancelAssistantAgent,
  getAssistantAgentSession,
  reviewAssistantAgent,
  speakAssistantText,
  streamAssistantAgent,
  streamAssistantAgentConfirm,
  streamAssistantAgentResume,
  uploadAssistantAttachment,
  type AgentApproval,
  type AgentAuthorization,
  type AgentAuthorizationMode,
  type AgentConfirmResult,
  type AgentDraftReview,
  type AgentTaskState,
} from './api'
import {
  dispatchAgentDomainRefresh,
  isMutatingTool,
  normalizeApproval,
  safeAgentNavigation,
  toRouterLocation,
  type SafeAgentNavigation,
} from './agentNavigation'
import { ProgressiveTextQueue } from './progressiveTextQueue'
import { useAssistantVoice } from './useAssistantVoice'
import { buildAgentContext, resetAssistantGeometry, useAssistantGeometry, type ResizeEdge } from './useAssistantShell'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { browserSpeak, stopBrowserSpeak } from '@/lib/voice'
import { useGamesStore } from '@/stores/useGamesStore'
import { useToastStore } from '@/stores/useToastStore'

type UiMessage = AgentUiMessage

interface StoredThread {
  id: string
  title: string
  sessionId?: string
  updatedAt: number
  messages: UiMessage[]
}

const THREADS_KEY = 'df_v3_agent_threads_v2'
const RESIZE_EDGES: ResizeEdge[] = ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw']

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const gamesStore = useGamesStore()
const toast = useToastStore()

const voice = useAssistantVoice((txt) => {
  draft.value = draft.value ? `${draft.value} ${txt}` : txt
})
const isPlayRoute = computed(() => route.name === 'play')
const geo = useAssistantGeometry(isPlayRoute)

const open = ref(false)
const showSessions = ref(false)
const showWorkspace = ref(true)
const narrowPane = ref<'chat' | 'task' | 'capabilities'>('chat')
const workspaceTab = ref<'task' | 'capabilities'>('task')
const threads = ref<StoredThread[]>([])
const activeThreadId = ref('')
const draft = ref('')
const sending = ref(false)
const statusText = ref('')
const abortController = ref<AbortController | null>(null)
const listEl = ref<HTMLElement | null>(null)
const attachInput = ref<HTMLInputElement | null>(null)

// Live Agent Session State
const authorization = ref<AgentAuthorization | null>(null)
const taskState = ref<AgentTaskState | null>(null)
const pendingApproval = ref<AgentApproval | null>(null)
const activeDraftId = ref('')
const activeDraftReview = ref<AgentDraftReview | null>(null)
const authBusy = ref(false)
const actionBusy = ref(false)

// Speech state
const speakingId = ref('')
let activeAudio: HTMLAudioElement | null = null
let activeAudioUrl = ''
let activeQueue: ProgressiveTextQueue | null = null

const activeThread = computed(() => threads.value.find(th => th.id === activeThreadId.value) || threads.value[0])
const messages = computed(() => activeThread.value?.messages || [])
const agentContext = computed(() => buildAgentContext(route, gamesStore.currentGameKey))
const approvalInvalid = computed(() => Boolean(pendingApproval.value?.expired || pendingApproval.value?.recovery_required))

const launcherHover = ref(false)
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

function persistThreads() {
  try {
    localStorage.setItem(THREADS_KEY, JSON.stringify(threads.value.slice(0, 30)))
  } catch { /* ignore */ }
}

function createThread(): StoredThread {
  const th: StoredThread = {
    id: `th_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`,
    title: t('agentNewSession'),
    updatedAt: Date.now(),
    messages: [],
  }
  threads.value.unshift(th)
  activeThreadId.value = th.id
  authorization.value = null
  taskState.value = null
  pendingApproval.value = null
  activeDraftId.value = ''
  activeDraftReview.value = null
  persistThreads()
  return th
}

function initThreads() {
  try {
    const raw = JSON.parse(localStorage.getItem(THREADS_KEY) || '[]') as StoredThread[]
    if (Array.isArray(raw) && raw.length) {
      threads.value = raw
      activeThreadId.value = raw[0].id
      return
    }
  } catch { /* ignore */ }
  createThread()
}

function deleteThread(id: string) {
  threads.value = threads.value.filter(th => th.id !== id)
  if (!threads.value.length) createThread()
  else if (activeThreadId.value === id) activeThreadId.value = threads.value[0].id
  persistThreads()
}

async function restoreServerSession() {
  const sid = activeThread.value?.sessionId
  if (!sid) {
    authorization.value = null
    taskState.value = null
    pendingApproval.value = null
    activeDraftId.value = ''
    activeDraftReview.value = null
    return
  }
  try {
    const snap = await getAssistantAgentSession(sid)
    authorization.value = snap.authorization || null
    taskState.value = snap.task || null
    pendingApproval.value = normalizeApproval(snap.pending)
    const draftEntries = Object.entries(snap.drafts || {})
    if (draftEntries.length) {
      const [did, rev] = draftEntries[draftEntries.length - 1]
      activeDraftId.value = did
      activeDraftReview.value = rev
    } else {
      activeDraftId.value = ''
      activeDraftReview.value = null
    }
  } catch { /* session may have expired */ }
}

async function scrollBottom() {
  await nextTick()
  if (listEl.value) listEl.value.scrollTop = listEl.value.scrollHeight
}

function openWorkspacePane(tab: 'task' | 'capabilities' = 'task') {
  workspaceTab.value = tab
  if (geo.wide.value) showWorkspace.value = true
  else narrowPane.value = tab
}

function toggleWorkspaceButton() {
  if (geo.wide.value) {
    showWorkspace.value = !showWorkspace.value
  } else {
    narrowPane.value = narrowPane.value === 'chat' ? workspaceTab.value : 'chat'
  }
}

function applyAgentEvent(thread: StoredThread, msg: UiMessage, event: string, payload: Record<string, unknown>) {
  if (event === 'session' && typeof payload.session_id === 'string') {
    thread.sessionId = payload.session_id
    persistThreads()
  } else if (event === 'status') {
    if (activeThreadId.value === thread.id) statusText.value = String(payload.message || payload.status || '')
  } else if (event === 'authorization') {
    if (activeThreadId.value === thread.id) authorization.value = (payload.authorization as AgentAuthorization | null) ?? null
  } else if (event === 'task') {
    if (activeThreadId.value === thread.id) taskState.value = (payload.task as AgentTaskState | null) ?? (payload as unknown as AgentTaskState)
  } else if (event === 'approval') {
    if (activeThreadId.value === thread.id) {
      pendingApproval.value = normalizeApproval(payload.approval ?? payload)
      if (pendingApproval.value) openWorkspacePane('task')
    }
  } else if (event === 'draft') {
    if (activeThreadId.value === thread.id) {
      activeDraftId.value = String(payload.draft_id || 'draft')
      activeDraftReview.value = (payload.review as AgentDraftReview | undefined) || (payload as unknown as AgentDraftReview)
      openWorkspacePane('task')
    }
  } else if (event === 'navigate') {
    const nav = safeAgentNavigation(payload)
    if (nav) msg.navigateTo = nav
  } else if (event === 'tool_start') {
    if (!msg.tools) msg.tools = []
    msg.tools.push({
      id: String(payload.call_id || `${Date.now()}_${msg.tools.length}`),
      tool: String(payload.label || payload.tool || payload.name || 'tool'),
      status: 'running',
    })
  } else if (event === 'tool_result') {
    if (!msg.tools) msg.tools = []
    const rawTool = String(payload.tool || payload.name || '')
    const toolLabel = String(payload.label || rawTool || 'tool')
    const existing = [...msg.tools].reverse().find(x => x.status === 'running' && (x.id === payload.call_id || x.tool === toolLabel))
    const ok = payload.ok !== false && !payload.error
    const summary = String(payload.summary || payload.error || '')
    if (existing) {
      existing.status = ok ? 'done' : 'error'
      existing.summary = summary
      existing.result = payload.result
    } else {
      msg.tools.push({
        id: String(payload.call_id || `${Date.now()}_${msg.tools.length}`),
        tool: toolLabel,
        status: ok ? 'done' : 'error',
        summary,
        result: payload.result,
      })
    }
    if (ok && isMutatingTool(rawTool, typeof payload.effect === 'string' ? payload.effect : undefined)) {
      dispatchAgentDomainRefresh({ tool: rawTool || toolLabel })
    }
  }
}

async function sendPrompt(overrideText?: string) {
  const txt = (overrideText ?? draft.value).trim()
  if (!txt || sending.value) return
  const th = activeThread.value || createThread()
  if (!th.messages.length) th.title = txt.slice(0, 26)
  th.messages.push({ id: `u_${Date.now()}`, role: 'user', content: txt })
  if (!overrideText) draft.value = ''

  const replyMsg = reactive<UiMessage>({ id: `a_${Date.now() + 1}`, role: 'assistant', content: '', tools: [], sources: [] })
  th.messages.push(replyMsg)
  th.updatedAt = Date.now()
  persistThreads()
  if (!geo.wide.value) narrowPane.value = 'chat'
  await scrollBottom()

  sending.value = true
  statusText.value = ''
  const ac = new AbortController()
  abortController.value = ac
  let resolveDisplay!: () => void
  const displayComplete = new Promise<void>(resolve => { resolveDisplay = resolve })
  const queue = new ProgressiveTextQueue({
    onText: (chunk) => { replyMsg.content += chunk; void scrollBottom() },
    onIdle: () => resolveDisplay(),
  })
  activeQueue = queue

  try {
    const history = th.messages
      .filter(m => m.id !== replyMsg.id)
      .slice(-16)
      .map(m => ({ role: m.role, content: m.content }))
    await streamAssistantAgent(
      history,
      locale.value,
      {
        onDelta: (delta) => { queue.push(delta) },
        onSources: (sources) => { replyMsg.sources = sources },
        onReset: () => { queue.resetPending(); replyMsg.content = '' },
        onAgentEvent: (ev, payload) => { applyAgentEvent(th, replyMsg, ev, payload); void scrollBottom() },
      },
      { signal: ac.signal, sessionId: th.sessionId, context: agentContext.value },
    )
    queue.closeInput()
    await displayComplete
    if (!replyMsg.content.trim() && !replyMsg.tools?.length) replyMsg.content = t('done')
  } catch (err) {
    queue.flush()
    if ((err as Error).name === 'AbortError') {
      replyMsg.stopped = true
    } else {
      const msg = errorMessage(err)
      replyMsg.error = msg
      if (!replyMsg.content) replyMsg.content = msg
      toast.error(msg)
    }
  } finally {
    if (activeQueue === queue) activeQueue = null
    queue.cancel()
    sending.value = false
    statusText.value = ''
    abortController.value = null
    th.updatedAt = Date.now()
    persistThreads()
    await scrollBottom()
  }
}

async function retryLastTurn() {
  if (sending.value || !activeThread.value) return
  const list = activeThread.value.messages
  let lastUserIdx = -1
  for (let i = list.length - 1; i >= 0; i -= 1) {
    if (list[i].role === 'user') { lastUserIdx = i; break }
  }
  if (lastUserIdx < 0) return
  const text = list[lastUserIdx].content
  list.splice(lastUserIdx)
  persistThreads()
  await sendPrompt(text)
}

async function continueBudgetedTask() {
  if (sending.value || actionBusy.value) return
  await sendPrompt(t('agentContinueTaskPrompt'))
}

async function stopGeneration() {
  activeQueue?.flush()
  abortController.value?.abort()
  const sid = activeThread.value?.sessionId
  if (sid) await cancelAssistantAgent(sid).catch(() => null)
  sending.value = false
  statusText.value = ''
}

async function handleAuthorize(payload: { mode: AgentAuthorizationMode; scope: Record<string, string>; max_steps: number }) {
  authBusy.value = true
  try {
    const res = await authorizeAssistantAgent({
      session_id: activeThread.value?.sessionId,
      mode: payload.mode,
      scope: payload.scope,
      max_steps: payload.max_steps,
    })
    if (res.session_id && activeThread.value) {
      activeThread.value.sessionId = res.session_id
      persistThreads()
    }
    authorization.value = res.authorization
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    authBusy.value = false
  }
}

async function handleApproval(kind: 'approve' | 'reject' | 'resume') {
  const sid = activeThread.value?.sessionId
  const ap = pendingApproval.value
  if (!sid || !ap || actionBusy.value) return
  if (kind !== 'reject' && (ap.expired || ap.recovery_required)) return
  if (kind === 'resume' && !ap.resumable) return
  if (kind === 'approve' && ap.resumable) return

  actionBusy.value = true
  const th = activeThread.value!
  const logMsg: UiMessage = { id: `c_${Date.now()}`, role: 'assistant', content: '', tools: [] }
  th.messages.push(logMsg)
  await scrollBottom()

  try {
    let confirmResult: AgentConfirmResult | null = null
    const handlers = {
      onDelta: (d: string) => { logMsg.content += d; void scrollBottom() },
      onAgentEvent: (ev: string, p: Record<string, unknown>) => applyAgentEvent(th, logMsg, ev, p),
      onConfirmResult: (res: AgentConfirmResult) => {
        confirmResult = res
        pendingApproval.value = res.pending ? normalizeApproval(res.pending) : null
        const nav = safeAgentNavigation(res.navigation)
        if (nav) logMsg.navigateTo = nav
        if (!res.ok && res.error) toast.error(res.error)
      },
    }
    if (kind === 'resume') {
      await streamAssistantAgentResume(sid, ap.approval_id, ap.plan_digest, handlers)
    } else {
      await streamAssistantAgentConfirm(sid, ap.approval_id, ap.plan_digest, kind === 'approve', handlers)
    }
    if (kind === 'reject') pendingApproval.value = null
    if (kind !== 'reject' && (confirmResult as AgentConfirmResult | null)?.ok) {
      dispatchAgentDomainRefresh({ tool: ap.tool })
    }
    if (!logMsg.content.trim()) logMsg.content = kind === 'reject' ? t('agentApprovalReject') : t('done')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    actionBusy.value = false
    persistThreads()
    await scrollBottom()
  }
}

function invalidateApprovalForDraft() {
  if (pendingApproval.value) {
    pendingApproval.value = { ...pendingApproval.value, expired: true, recovery_required: true }
  }
}

async function handleDraftReview(payload: { draft_id: string; draft: unknown }) {
  const sid = activeThread.value?.sessionId
  if (!sid) return
  actionBusy.value = true
  try {
    const res = await reviewAssistantAgent(sid, payload.draft_id, payload.draft)
    activeDraftReview.value = res.review
    if (res.approval) pendingApproval.value = normalizeApproval(res.approval)
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    actionBusy.value = false
  }
}

async function handleDraftSave(draftId: string) {
  if (pendingApproval.value && !approvalInvalid.value) {
    await handleApproval(pendingApproval.value.resumable ? 'resume' : 'approve')
    return
  }
  await sendPrompt(t('agentDraftSavePrompt', { id: draftId }))
}

async function handleServerAttach(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  try {
    const res = await uploadAssistantAttachment(file, activeThread.value?.sessionId)
    if (typeof res.session_id === 'string' && res.session_id && activeThread.value) {
      activeThread.value.sessionId = res.session_id
    }
    const att = res.attachment && typeof res.attachment === 'object' ? (res.attachment as Record<string, unknown>) : null
    const refId = String(att?.id || res.attachment_id || res.id || file.name)
    draft.value = `${draft.value ? `${draft.value}\n` : ''}[attachment: ${file.name} (${refId})]`
    toast.success(file.name)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    ;(e.target as HTMLInputElement).value = ''
  }
}

function stopAgentAudio() {
  stopBrowserSpeak()
  if (activeAudio) { activeAudio.pause(); activeAudio = null }
  if (activeAudioUrl) { URL.revokeObjectURL(activeAudioUrl); activeAudioUrl = '' }
  speakingId.value = ''
}

async function toggleSpeakMsg(msg: UiMessage) {
  if (speakingId.value === msg.id) { stopAgentAudio(); return }
  stopAgentAudio()
  speakingId.value = msg.id
  try {
    const blob = await speakAssistantText(msg.content.slice(0, 1800), locale.value)
    activeAudioUrl = URL.createObjectURL(blob)
    activeAudio = new Audio(activeAudioUrl)
    activeAudio.onended = stopAgentAudio
    activeAudio.onerror = stopAgentAudio
    await activeAudio.play()
  } catch {
    browserSpeak(msg.content.slice(0, 1200), () => { speakingId.value = '' })
  }
}

function followNavigation(nav: SafeAgentNavigation) {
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
watch(activeThreadId, () => { void restoreServerSession() })
watch(open, (v) => {
  if (v) {
    void restoreServerSession()
    void scrollBottom()
  }
})

onMounted(() => { initThreads() })
onBeforeUnmount(() => {
  activeQueue?.cancel()
  abortController.value?.abort()
  stopAgentAudio()
})
</script>

<template>
  <Teleport to="body">
    <button
      type="button"
      data-guide-target="df-agent-launcher"
      class="fixed z-[var(--z-overlay)] h-14 w-14 bg-transparent border-0 p-0 grid place-items-center transition-transform hover:scale-105 cursor-grab active:cursor-grabbing touch-none select-none"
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
      <AssistantOrbAvatar :mood="orbMood" :size="54" :has-badge="Boolean(pendingApproval)" hands />
    </button>

    <section
      v-show="open"
      class="df-liquid-glass fixed z-[var(--z-modal)] flex flex-col overflow-hidden"
      :class="geo.compact.value ? 'inset-2 rounded-2xl' : 'rounded-2xl'"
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
            class="h-7 px-2 rounded-lg text-[11px] inline-flex items-center gap-1 cursor-pointer"
            :class="showSessions ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)] hover:bg-[var(--bg-hover)]'"
            :title="t('agentSessions')"
            @click="showSessions = !showSessions"
          >
            <Layers class="h-3.5 w-3.5" />
            <span class="hidden sm:inline">{{ threads.length }}</span>
          </button>
          <button
            type="button"
            class="h-7 w-7 rounded-lg grid place-items-center cursor-pointer"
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
            type="button"
            class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:bg-[var(--bg-hover)] cursor-pointer"
            :title="t('agentResetWindow')"
            @click="resetAssistantGeometry()"
          >
            <RotateCcw class="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer"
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
          class="h-7 rounded-lg font-semibold cursor-pointer"
          :class="narrowPane === 'chat' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'"
          @click="narrowPane = 'chat'"
        >
          {{ t('agentChatTab') }}
        </button>
        <button
          type="button"
          class="h-7 rounded-lg font-semibold cursor-pointer inline-flex items-center justify-center gap-1"
          :class="narrowPane === 'task' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)]'"
          @click="narrowPane = 'task'"
        >
          <span>{{ t('agentWorkspaceTitle') }}</span>
          <span v-if="pendingApproval" class="h-2 w-2 rounded-full bg-[var(--warning)]" />
        </button>
        <button
          type="button"
          class="h-7 rounded-lg font-semibold cursor-pointer"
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
          <button type="button" class="h-5 w-5 rounded grid place-items-center hover:text-[var(--danger)] cursor-pointer" @click.stop="deleteThread(th.id)">
            <Trash2 class="h-3 w-3" />
          </button>
        </div>
      </div>

      <div class="flex-1 min-h-0 flex overflow-hidden">
        <!-- Left: Live Streaming Conversation -->
        <div v-show="showChatPane" class="flex-1 min-w-0 flex flex-col min-h-0">
          <div ref="listEl" class="flex-1 min-h-0 overflow-y-auto p-3.5 space-y-3">
            <div v-if="!messages.length" class="py-6 space-y-4">
              <p class="text-xs text-center text-[var(--text-secondary)] leading-relaxed max-w-sm mx-auto">{{ t('aiAssistantGreeting') }}</p>
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <button
                  v-for="prompt in [t('agentQuickCreate'), t('agentQuickSetup'), t('agentQuickLore'), t('agentQuickRules')]"
                  :key="prompt"
                  type="button"
                  class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 hover:border-[var(--accent-border)] px-3 py-2.5 text-left text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors cursor-pointer"
                  @click="sendPrompt(prompt)"
                >
                  {{ prompt }}
                </button>
              </div>
            </div>

            <AgentMessageItem
              v-for="(m, idx) in messages"
              :key="m.id"
              :message="m"
              :is-last="idx === messages.length - 1"
              :sending="sending"
              :speaking="speakingId === m.id"
              @retry="retryLastTurn"
              @navigate="followNavigation"
              @toggle-speak="toggleSpeakMsg"
            />

            <div
              v-if="taskState?.status === 'budget_reached' && !sending"
              class="rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-3 flex items-center justify-between gap-2 text-xs"
            >
              <span class="text-[var(--warning)]">{{ t('agentBudgetReachedHint') }}</span>
              <DfButton size="xs" variant="primary" :disabled="actionBusy" @click="continueBudgetedTask">
                {{ t('agentContinueTask') }}
              </DfButton>
            </div>
          </div>

          <footer class="p-3 border-t border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/60 space-y-2 shrink-0">
            <input ref="attachInput" type="file" accept=".txt,.md,.json,.csv,.log" class="hidden" @change="handleServerAttach" />
            <div class="flex items-end gap-1.5">
              <button
                type="button"
                class="h-9 w-9 shrink-0 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] grid place-items-center text-[var(--text-secondary)] hover:text-[var(--accent-strong)] cursor-pointer"
                :title="t('agentAttachServerFile')"
                @click="attachInput?.click()"
              >
                <FileUp class="h-4 w-4" />
              </button>
              <button
                type="button"
                class="h-9 w-9 shrink-0 rounded-xl border grid place-items-center cursor-pointer disabled:opacity-45"
                :disabled="voice.engine.value === 'none' || voice.transcribing.value"
                :class="voice.recording.value
                  ? 'border-[var(--danger)] bg-[var(--danger-soft)] text-[var(--danger)]'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:text-[var(--accent-strong)]'"
                :title="voice.recording.value ? t('voiceInputStop') : t('voiceInputStart')"
                @click="toggleVoice"
              >
                <Square v-if="voice.recording.value" class="h-3.5 w-3.5" />
                <Mic v-else class="h-4 w-4" />
              </button>
              <textarea
                v-model="draft"
                rows="2"
                :placeholder="voice.transcribing.value ? t('asrTranscribing') : voice.recording.value ? (voice.interim.value || t('voiceListening')) : t('aiAssistantPlaceholder')"
                class="flex-1 min-w-0 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 py-2 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none focus:border-[var(--accent-border)] resize-none"
                @keydown.enter.exact.prevent="sendPrompt()"
              />
              <DfButton v-if="sending" size="icon" variant="danger" :title="t('agentStopAction')" @click="stopGeneration">
                <Square class="h-3.5 w-3.5" />
              </DfButton>
              <DfButton v-else size="icon" variant="primary" :disabled="!draft.trim()" @click="sendPrompt()">
                <Send class="h-4 w-4" />
              </DfButton>
            </div>
          </footer>
        </div>

        <!-- Right (Wide) or Full-Width (Narrow): Task Workspace & Capabilities -->
        <aside
          v-if="showSideWorkspace || showNarrowWorkspace"
          class="flex flex-col min-h-0 overflow-hidden bg-[var(--bg-surface-1)]/55"
          :class="geo.wide.value ? 'w-[300px] shrink-0 border-l border-[var(--border-subtle)]' : 'flex-1 w-full'"
        >
          <div v-if="geo.wide.value" class="p-2 border-b border-[var(--border-subtle)] grid grid-cols-2 gap-1 text-[11px]">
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
            v-if="(geo.wide.value && workspaceTab === 'task') || (!geo.wide.value && narrowPane === 'task')"
            class="flex-1 overflow-y-auto p-3 space-y-3 text-xs"
          >
            <AgentAuthorizationPanel
              :authorization="authorization"
              :task="taskState"
              :context="agentContext"
              :busy="authBusy || actionBusy"
              @authorize="handleAuthorize"
              @continue-task="continueBudgetedTask"
            />

            <!-- Pending Approval Card with AgentExecutionSummary & Mutually Exclusive Approve/Resume -->
            <div v-if="pendingApproval" class="rounded-xl border border-[var(--warning)]/50 bg-[var(--warning-soft)] p-3 space-y-2.5">
              <strong class="block text-xs font-bold text-[var(--warning)]">{{ t('agentApprovalTitle') }}</strong>
              <p class="text-[11.5px] font-semibold text-[var(--text-primary)]">{{ pendingApproval.label || pendingApproval.tool }}</p>
              <p v-if="approvalInvalid" class="text-[11px] text-[var(--danger)] font-medium">{{ t('agentApprovalInvalid') }}</p>
              <AgentExecutionSummary :approval="pendingApproval" />
              <div class="flex flex-wrap gap-1.5">
                <DfButton
                  v-if="!pendingApproval.resumable"
                  size="xs"
                  variant="primary"
                  :loading="actionBusy"
                  :disabled="actionBusy || approvalInvalid"
                  @click="handleApproval('approve')"
                >
                  {{ t('agentApprovalConfirm') }}
                </DfButton>
                <DfButton
                  v-else
                  size="xs"
                  variant="primary"
                  :loading="actionBusy"
                  :disabled="actionBusy || approvalInvalid"
                  @click="handleApproval('resume')"
                >
                  {{ t('agentApprovalResume') }}
                </DfButton>
                <DfButton size="xs" variant="danger" :loading="actionBusy" :disabled="actionBusy" @click="handleApproval('reject')">
                  {{ t('agentApprovalReject') }}
                </DfButton>
              </div>
            </div>

            <!-- Structured Draft Review Card -->
            <AgentTaskCard
              v-if="activeDraftReview && activeDraftId"
              :draft-id="activeDraftId"
              :review="activeDraftReview"
              :busy="actionBusy"
              :streaming="sending"
              @edit="invalidateApprovalForDraft"
              @review="handleDraftReview"
              @save="handleDraftSave"
            />
          </div>

          <AgentCapabilitiesPanel
            v-else
            :game-key="gamesStore.currentGameKey || undefined"
          />
        </aside>
      </div>
    </section>
  </Teleport>
</template>
