<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { CheckCircle2, ChevronRight, Compass, FileUp, Layers, Maximize2, Mic, Minimize2, PanelRight, Plus, RotateCcw, Search, Send, ShieldCheck, Square, Trash2, Volume2, Wrench, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import AssistantOrbAvatar, { type AssistantAvatarMood } from './AssistantOrbAvatar.vue'
import {
  authorizeAssistantAgent,
  cancelAssistantAgent,
  getAssistantAgentCapabilities,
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
  type AgentCapability,
  type AgentDraftReview,
  type AgentSourceCitation,
  type AgentTaskState,
} from './api'
import { buildAgentContext, resetAssistantGeometry, useAssistantGeometry, type ResizeEdge } from './useAssistantShell'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'
import { browserSpeak, stopBrowserSpeak, useVoiceInput } from '@/lib/voice'
import { useGamesStore } from '@/stores/useGamesStore'
import { useToastStore } from '@/stores/useToastStore'

interface ToolTraceItem {
  id: string
  tool: string
  status: 'running' | 'done' | 'error'
  summary?: string
  detail?: string
}

interface UiMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  tools?: ToolTraceItem[]
  sources?: AgentSourceCitation[]
  navigateTo?: string
}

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
const voice = useVoiceInput((txt) => {
  draft.value = draft.value ? `${draft.value} ${txt}` : txt
})
const isPlayRoute = computed(() => route.name === 'play')
const geo = useAssistantGeometry(isPlayRoute)

const open = ref(false)
const showSessions = ref(false)
const showWorkspace = ref(true)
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
const draftEditText = ref('')
const authSteps = ref(32)
const authBusy = ref(false)
const actionBusy = ref(false)

// Capability Catalog
const capSearch = ref('')
const capabilities = ref<AgentCapability[]>([])
const capsLoaded = ref(false)
const workspaceTab = ref<'task' | 'capabilities'>('task')

// Speech state
const speakingId = ref('')
let activeAudio: HTMLAudioElement | null = null

const activeThread = computed(() => threads.value.find(th => th.id === activeThreadId.value) || threads.value[0])
const messages = computed(() => activeThread.value?.messages || [])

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

const showSplitWorkspace = computed(() => (geo.wide.value && showWorkspace.value) || (!geo.wide.value && showWorkspace.value && Boolean(pendingApproval.value || activeDraftReview.value || workspaceTab.value === 'capabilities')))

const filteredCapabilities = computed(() => {
  const q = capSearch.value.trim().toLowerCase()
  if (!q) return capabilities.value
  return capabilities.value.filter(c => `${c.name} ${c.label} ${c.domain} ${c.description}`.toLowerCase().includes(q))
})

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
    activeDraftReview.value = null
    return
  }
  try {
    const snap = await getAssistantAgentSession(sid)
    authorization.value = snap.authorization || null
    taskState.value = snap.task || null
    pendingApproval.value = snap.pending || null
    const draftEntries = Object.entries(snap.drafts || {})
    if (draftEntries.length) {
      const [did, rev] = draftEntries[draftEntries.length - 1]
      activeDraftId.value = did
      activeDraftReview.value = rev
      draftEditText.value = typeof rev.draft === 'string' ? rev.draft : JSON.stringify(rev.draft ?? rev, null, 2)
    } else {
      activeDraftId.value = ''
      activeDraftReview.value = null
    }
  } catch { /* session may have expired */ }
}

async function loadCapabilities() {
  try {
    const res = await getAssistantAgentCapabilities({
      q: capSearch.value.trim() || undefined,
      game_key: gamesStore.currentGameKey || undefined,
    })
    capabilities.value = res.capabilities || []
    capsLoaded.value = true
  } catch {
    capabilities.value = []
  }
}

async function scrollBottom() {
  await nextTick()
  if (listEl.value) listEl.value.scrollTop = listEl.value.scrollHeight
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
      pendingApproval.value = (payload.approval as AgentApproval | null) ?? (payload as unknown as AgentApproval)
      showWorkspace.value = true
      workspaceTab.value = 'task'
    }
  } else if (event === 'draft') {
    if (activeThreadId.value === thread.id) {
      activeDraftId.value = String(payload.draft_id || 'draft')
      const rev = (payload.review as AgentDraftReview | undefined) || (payload as unknown as AgentDraftReview)
      activeDraftReview.value = rev
      draftEditText.value = typeof rev.draft === 'string' ? rev.draft : JSON.stringify(rev.draft ?? rev, null, 2)
      showWorkspace.value = true
      workspaceTab.value = 'task'
    }
  } else if (event === 'navigate' && typeof payload.route === 'string') {
    const target = payload.route.startsWith('/') ? payload.route : `/${payload.route}`
    msg.navigateTo = target
  } else if (event === 'tool_start') {
    if (!msg.tools) msg.tools = []
    msg.tools.push({
      id: String(payload.call_id || `${Date.now()}_${msg.tools.length}`),
      tool: String(payload.label || payload.tool || payload.name || 'tool'),
      status: 'running',
    })
  } else if (event === 'tool_result') {
    if (!msg.tools) msg.tools = []
    const toolName = String(payload.label || payload.tool || payload.name || 'tool')
    const existing = [...msg.tools].reverse().find(x => x.status === 'running' && (x.id === payload.call_id || x.tool === toolName))
    const ok = payload.ok !== false && !payload.error
    const detail = JSON.stringify(payload.result ?? payload, null, 2).slice(0, 1200)
    if (existing) {
      existing.status = ok ? 'done' : 'error'
      existing.summary = String(payload.summary || payload.error || '')
      existing.detail = detail
    } else {
      msg.tools.push({
        id: String(payload.call_id || `${Date.now()}_${msg.tools.length}`),
        tool: toolName,
        status: ok ? 'done' : 'error',
        summary: String(payload.summary || payload.error || ''),
        detail,
      })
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

  const replyMsg: UiMessage = { id: `a_${Date.now() + 1}`, role: 'assistant', content: '', tools: [], sources: [] }
  th.messages.push(replyMsg)
  th.updatedAt = Date.now()
  persistThreads()
  await scrollBottom()

  sending.value = true
  statusText.value = ''
  const ac = new AbortController()
  abortController.value = ac

  try {
    const history = th.messages
      .filter(m => m.id !== replyMsg.id)
      .slice(-16)
      .map(m => ({ role: m.role, content: m.content }))
    await streamAssistantAgent(
      history,
      locale.value,
      {
        onDelta: (delta) => {
          replyMsg.content += delta
          void scrollBottom()
        },
        onSources: (sources) => {
          replyMsg.sources = sources
        },
        onReset: () => {
          replyMsg.content = ''
        },
        onAgentEvent: (ev, payload) => {
          applyAgentEvent(th, replyMsg, ev, payload)
          void scrollBottom()
        },
      },
      {
        signal: ac.signal,
        sessionId: th.sessionId,
        context: buildAgentContext(route, gamesStore.currentGameKey),
      },
    )
    if (!replyMsg.content.trim() && !replyMsg.tools?.length) {
      replyMsg.content = t('done')
    }
  } catch (err) {
    if ((err as Error).name !== 'AbortError') {
      replyMsg.content = replyMsg.content || errorMessage(err)
      toast.error(errorMessage(err))
    }
  } finally {
    sending.value = false
    statusText.value = ''
    abortController.value = null
    th.updatedAt = Date.now()
    persistThreads()
    await scrollBottom()
  }
}

async function stopGeneration() {
  abortController.value?.abort()
  const sid = activeThread.value?.sessionId
  if (sid) {
    await cancelAssistantAgent(sid).catch(() => null)
  }
  sending.value = false
  statusText.value = ''
}

async function setAuthMode(mode: AgentAuthorizationMode) {
  authBusy.value = true
  try {
    const ctx = buildAgentContext(route, gamesStore.currentGameKey)
    const scope: Record<string, string> = {}
    if (ctx.game_key) scope.game_key = ctx.game_key
    if (ctx.world_id) scope.world_id = ctx.world_id
    if (ctx.project_id) scope.project_id = ctx.project_id
    const res = await authorizeAssistantAgent({
      session_id: activeThread.value?.sessionId,
      mode,
      scope,
      max_steps: authSteps.value,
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
  if (!sid || !ap) return
  actionBusy.value = true
  const th = activeThread.value!
  const logMsg: UiMessage = { id: `c_${Date.now()}`, role: 'assistant', content: '', tools: [] }
  th.messages.push(logMsg)
  await scrollBottom()

  try {
    const handlers = {
      onDelta: (d: string) => { logMsg.content += d; void scrollBottom() },
      onAgentEvent: (ev: string, p: Record<string, unknown>) => applyAgentEvent(th, logMsg, ev, p),
      onConfirmResult: (res: { ok: boolean; pending?: AgentApproval | null; navigation?: { route: string }; error?: string }) => {
        pendingApproval.value = res.pending ?? null
        if (res.navigation?.route) logMsg.navigateTo = res.navigation.route
        if (!res.ok && res.error) toast.error(res.error)
      },
    }
    if (kind === 'resume') {
      await streamAssistantAgentResume(sid, ap.approval_id, ap.plan_digest, handlers)
    } else {
      await streamAssistantAgentConfirm(sid, ap.approval_id, ap.plan_digest, kind === 'approve', handlers)
    }
    if (kind === 'reject') pendingApproval.value = null
    if (!logMsg.content.trim()) logMsg.content = kind === 'reject' ? t('agentApprovalReject') : t('done')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    actionBusy.value = false
    persistThreads()
    await scrollBottom()
  }
}

async function submitDraftReview() {
  const sid = activeThread.value?.sessionId
  if (!sid || !activeDraftId.value) return
  actionBusy.value = true
  try {
    let parsed: unknown = draftEditText.value
    try { parsed = JSON.parse(draftEditText.value) } catch { /* plain text draft */ }
    const res = await reviewAssistantAgent(sid, activeDraftId.value, parsed)
    activeDraftReview.value = res.review
    if (res.approval) pendingApproval.value = res.approval
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    actionBusy.value = false
  }
}

async function handleServerAttach(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  try {
    const res = await uploadAssistantAttachment(file, activeThread.value?.sessionId)
    const refId = String(res.attachment_id || res.id || file.name)
    draft.value = `${draft.value ? `${draft.value}\n` : ''}[attachment: ${file.name} (${refId})]`
    toast.success(file.name)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    ;(e.target as HTMLInputElement).value = ''
  }
}

let activeAudioUrl = ''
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

function toggleVoice() {
  void voice.toggle(true)
}

function onLauncherPointerUp(e: PointerEvent) {
  if (geo.onLauncherUp(e)) {
    open.value = !open.value
  }
}

function onLauncherClick(e: MouseEvent) {
  if (geo.consumeLauncherClick(e)) return
  open.value = !open.value
}

watch(voice.error, (msg) => { if (msg) toast.error(msg) })
watch(activeThreadId, () => { void restoreServerSession() })
watch(open, (v) => {
  if (v) {
    void restoreServerSession()
    if (!capsLoaded.value) void loadCapabilities()
    void scrollBottom()
  }
})

onMounted(() => { initThreads() })
onBeforeUnmount(() => {
  abortController.value?.abort()
  stopAgentAudio()
})
</script>

<template>
  <Teleport to="body">
    <!-- Draggable Frameless Liquid-Glass D20 Familiar Launcher -->
    <button
      type="button"
      class="fixed z-40 h-14 w-14 bg-transparent border-0 p-0 grid place-items-center transition-transform hover:scale-105 cursor-grab active:cursor-grabbing"
      :class="geo.launcherDragging.value ? 'scale-105' : ''"
      :style="geo.launcherStyle.value"
      :title="t('aiAssistantTitle')"
      @mouseenter="launcherHover = true"
      @mouseleave="launcherHover = false"
      @pointerdown="geo.onLauncherDown"
      @pointermove="geo.onLauncherMove"
      @pointerup="onLauncherPointerUp"
      @click="onLauncherClick"
    >
      <AssistantOrbAvatar :mood="orbMood" :size="54" :has-badge="Boolean(pendingApproval)" hands />
    </button>

    <!-- Non-Modal Movable & 8-Way Resizable Floating DF Agent Window (v-show preserves live SSE & drafts) -->
    <section
      v-show="open"
      class="df-liquid-glass fixed z-50 flex flex-col overflow-hidden"
      :class="geo.compact.value ? 'inset-2 rounded-2xl' : 'rounded-2xl'"
      :style="geo.windowStyle.value"
    >
      <!-- 8-Way Edge Resize Handles (Desktop) -->
      <template v-if="!geo.compact.value">
        <span
          v-for="edge in RESIZE_EDGES" :key="edge"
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

      <!-- Draggable Window Titlebar -->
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
            :class="showWorkspace ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'text-[var(--text-muted)] hover:bg-[var(--bg-hover)]'"
            :title="t('agentWorkspaceTitle')"
            @click="showWorkspace = !showWorkspace"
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

      <!-- Collapsible Session Switcher Strip -->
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

      <!-- Main Body: Adaptive 7:3 Split (Transcript + Task Workspace) -->
      <div class="flex-1 min-h-0 flex overflow-hidden">
        <!-- Left: Live Streaming Conversation -->
        <div class="flex-1 min-w-0 flex flex-col min-h-0">
          <div ref="listEl" class="flex-1 min-h-0 overflow-y-auto p-3.5 space-y-3">
            <!-- Empty-state Quick Starters -->
            <div v-if="!messages.length" class="py-6 space-y-4">
              <div class="text-center space-y-1.5">
                <p class="text-xs text-[var(--text-secondary)] leading-relaxed max-w-sm mx-auto">{{ t('aiAssistantGreeting') }}</p>
              </div>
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

            <div
              v-for="m in messages"
              :key="m.id"
              class="flex flex-col gap-1.5"
              :class="m.role === 'user' ? 'items-end' : 'items-start'"
            >
              <!-- Inline Tool Call Pills -->
              <div v-if="m.tools?.length" class="flex flex-wrap gap-1.5 max-w-[92%]">
                <details
                  v-for="tc in m.tools"
                  :key="tc.id"
                  class="rounded-lg border px-2 py-1 text-[11px]"
                  :class="tc.status === 'error'
                    ? 'border-[var(--danger)]/40 bg-[var(--danger-soft)] text-[var(--danger)]'
                    : tc.status === 'done'
                      ? 'border-[var(--accent-border)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'
                      : 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'"
                >
                  <summary class="inline-flex items-center gap-1 cursor-pointer select-none">
                    <Wrench class="h-3 w-3 shrink-0" />
                    <span class="font-medium">{{ tc.tool }}</span>
                    <CheckCircle2 v-if="tc.status === 'done'" class="h-3 w-3 text-[var(--success)]" />
                  </summary>
                  <pre v-if="tc.detail" class="mt-1.5 max-h-32 overflow-auto font-mono text-[10px] text-[var(--text-muted)]">{{ tc.detail }}</pre>
                </details>
              </div>

              <!-- Message Bubble -->
              <div
                class="max-w-[90%] rounded-2xl px-3.5 py-2.5 text-[13px] leading-relaxed"
                :class="m.role === 'user'
                  ? 'bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[var(--text-primary)]'
                  : 'bg-[var(--bg-surface-2)]/90 border border-[var(--border-subtle)] text-[var(--text-primary)]'"
              >
                <div v-if="m.role === 'assistant'" class="df-prose text-[13px]" v-html="renderMarkdown(m.content || '…')" />
                <p v-else class="whitespace-pre-wrap">{{ m.content }}</p>

                <!-- Assistant Actions & Citations -->
                <div v-if="m.role === 'assistant' && (m.content || m.navigateTo || m.sources?.length)" class="mt-2 pt-1.5 border-t border-[var(--border-subtle)]/70 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <div class="flex flex-wrap items-center gap-1.5">
                    <button
                      v-if="m.navigateTo"
                      type="button"
                      class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--accent-soft)] text-[var(--accent-strong)] font-medium cursor-pointer"
                      @click="router.push(m.navigateTo!)"
                    >
                      <Compass class="h-3 w-3" />
                      <span>{{ t('agentNavigateAction') }}</span>
                      <ChevronRight class="h-3 w-3" />
                    </button>
                    <details v-if="m.sources?.length" class="text-[var(--text-muted)]">
                      <summary class="cursor-pointer">{{ t('agentSourcesTitle') }} ({{ m.sources.length }})</summary>
                      <ul class="mt-1 space-y-0.5 text-[10.5px]">
                        <li v-for="(s, idx) in m.sources" :key="idx">{{ s.source }} · {{ s.heading }}</li>
                      </ul>
                    </details>
                  </div>
                  <button
                    v-if="m.content"
                    type="button"
                    class="h-6 w-6 rounded grid place-items-center text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer"
                    :title="speakingId === m.id ? t('stopSpeaking') : t('speakPassage')"
                    @click="toggleSpeakMsg(m)"
                  >
                    <Square v-if="speakingId === m.id" class="h-3 w-3" />
                    <Volume2 v-else class="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            </div>
          </div>

          <!-- Composer Footer -->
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
                class="h-9 w-9 shrink-0 rounded-xl border grid place-items-center cursor-pointer"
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
                :placeholder="t('aiAssistantPlaceholder')"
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

        <!-- Right: Collapsible Task Workspace (Authorization, Approvals, Drafts, Capabilities) -->
        <aside
          v-if="showSplitWorkspace"
          class="w-[290px] shrink-0 border-l border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/55 flex flex-col min-h-0 overflow-hidden"
        >
          <div class="p-2 border-b border-[var(--border-subtle)] grid grid-cols-2 gap-1 text-[11px]">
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
              @click="workspaceTab = 'capabilities'; if (!capsLoaded) loadCapabilities()"
            >
              {{ t('agentCapabilitiesTitle') }}
            </button>
          </div>

          <div v-if="workspaceTab === 'task'" class="flex-1 overflow-y-auto p-3 space-y-3 text-xs">
            <!-- 3-Tier Authorization Selector -->
            <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-2">
              <div class="flex items-center justify-between">
                <strong class="inline-flex items-center gap-1.5 text-[11.5px] font-semibold text-[var(--text-primary)]">
                  <ShieldCheck class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                  <span>{{ t('agentAuthStepsLabel') }}: {{ authorization?.remaining_steps ?? authSteps }}</span>
                </strong>
                <button
                  v-if="authorization && authorization.mode !== 'suggest'"
                  type="button"
                  class="text-[10.5px] text-[var(--danger)] hover:underline cursor-pointer"
                  @click="setAuthMode('suggest')"
                >
                  {{ t('agentAuthRevoke') }}
                </button>
              </div>
              <div class="grid grid-cols-3 gap-1">
                <button
                  v-for="m in ([
                    { id: 'suggest', label: t('agentAuthModeSuggest') },
                    { id: 'routine', label: t('agentAuthModeRoutine') },
                    { id: 'task', label: t('agentAuthModeTask') },
                  ] as const)"
                  :key="m.id"
                  type="button"
                  :disabled="authBusy"
                  class="h-7 rounded-lg border text-[10.5px] font-medium cursor-pointer transition-colors"
                  :class="(authorization?.mode || 'suggest') === m.id
                    ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
                    : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)]'"
                  @click="setAuthMode(m.id)"
                >
                  {{ m.label }}
                </button>
              </div>
            </div>

            <!-- Live Task Progress & Token Budget -->
            <div v-if="taskState" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-1.5">
              <div class="flex items-center justify-between text-[11px]">
                <span class="font-semibold text-[var(--text-primary)]">{{ t('agentTaskProgress') }}</span>
                <span class="font-mono text-[var(--accent-strong)]">{{ taskState.completed_steps }} / {{ taskState.total_steps || '—' }}</span>
              </div>
              <div v-if="taskState.token_budget" class="text-[10.5px] font-mono text-[var(--text-muted)]">
                Token: {{ taskState.used_tokens || 0 }} / {{ taskState.token_budget }}
              </div>
              <p v-if="taskState.error" class="text-[11px] text-[var(--danger)]">{{ taskState.error }}</p>
            </div>

            <!-- Pending Approval Card -->
            <div v-if="pendingApproval" class="rounded-xl border border-[var(--warning)]/50 bg-[var(--warning-soft)] p-3 space-y-2.5">
              <strong class="block text-xs font-bold text-[var(--warning)]">{{ t('agentApprovalTitle') }}</strong>
              <p class="text-[11.5px] font-semibold text-[var(--text-primary)]">{{ pendingApproval.label || pendingApproval.tool }}</p>
              <pre v-if="pendingApproval.preview || pendingApproval.arguments" class="max-h-28 overflow-auto rounded-lg bg-black/30 p-2 font-mono text-[10px] text-[var(--text-secondary)]">{{ JSON.stringify(pendingApproval.preview ?? pendingApproval.arguments, null, 2) }}</pre>
              <div class="flex flex-wrap gap-1.5">
                <DfButton size="xs" variant="primary" :loading="actionBusy" @click="handleApproval('approve')">{{ t('agentApprovalConfirm') }}</DfButton>
                <DfButton v-if="pendingApproval.resumable" size="xs" variant="accent-soft" :loading="actionBusy" @click="handleApproval('resume')">{{ t('agentApprovalResume') }}</DfButton>
                <DfButton size="xs" variant="danger" :loading="actionBusy" @click="handleApproval('reject')">{{ t('agentApprovalReject') }}</DfButton>
              </div>
            </div>

            <!-- Editable Draft Review Card -->
            <div v-if="activeDraftReview" class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/80 p-3 space-y-2">
              <div class="flex items-center justify-between">
                <strong class="text-xs font-semibold text-[var(--accent-strong)]">{{ t('agentDraftTitle') }}</strong>
                <DfButton size="xs" variant="outline" :loading="actionBusy" @click="submitDraftReview">{{ t('agentDraftReviewAction') }}</DfButton>
              </div>
              <textarea
                v-model="draftEditText"
                rows="6"
                class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/70 p-2 font-mono text-[10.5px] text-[var(--text-primary)] outline-none"
              />
            </div>
          </div>

          <!-- Searchable Capability Catalog -->
          <div v-else class="flex-1 flex flex-col min-h-0 p-3 space-y-2.5 text-xs">
            <div class="relative">
              <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
              <DfInput v-model="capSearch" :placeholder="t('agentCapabilitiesSearch')" class="pl-8 h-8 text-xs" @keydown.enter.prevent="loadCapabilities" />
            </div>
            <div class="flex-1 overflow-y-auto space-y-1.5">
              <p v-if="!filteredCapabilities.length" class="py-8 text-center text-[var(--text-muted)]">{{ t('none') }}</p>
              <article
                v-for="cap in filteredCapabilities"
                :key="cap.name"
                class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 p-2.5 space-y-0.5"
              >
                <div class="flex items-center justify-between gap-1.5">
                  <strong class="text-[11.5px] text-[var(--text-primary)] truncate">{{ cap.label || cap.name }}</strong>
                  <span class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-1)] text-[9.5px] font-mono text-[var(--text-muted)]">{{ cap.domain }}</span>
                </div>
                <p class="text-[10.5px] text-[var(--text-muted)] line-clamp-2">{{ cap.description }}</p>
              </article>
            </div>
          </div>
        </aside>
      </div>
    </section>
  </Teleport>
</template>
