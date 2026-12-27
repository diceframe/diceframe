import { computed, onBeforeUnmount, onMounted, reactive, ref, watch, type Ref } from 'vue'
import { useRoute } from 'vue-router'
import {
  authorizeAssistantAgent,
  cancelAssistantAgent,
  getAssistantAgentSession,
  isRecoverableAgentSessionError,
  reviewAssistantAgent,
  steerAssistantAgent,
  streamAssistantAgent,
  streamAssistantAgentConfirm,
  streamAssistantAgentResume,
  uploadAssistantAttachment,
  type AgentApproval,
  type AgentAuthorization,
  type AgentAuthorizationMode,
  type AgentConfirmResult,
  type AgentDraftReview,
  type AgentTaskPlan,
  type AgentTaskState,
} from './api'
import { dispatchAgentDomainRefresh, normalizeApproval, safeAgentNavigation } from './agentNavigation'
import { applyAgentEvent, createEventSeqTracker, settleApprovalCard, type AgentEventContext } from './agentEvents'
import { createStoredThread, findLastUserMessageIndex, loadStoredThreads, persistStoredThreads, type StoredThread, type UiMessage } from './agentThreads'
import { ProgressiveTextQueue } from './progressiveTextQueue'
import { buildAgentContext } from './useAssistantShell'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useGamesStore } from '@/stores/useGamesStore'
import { useToastStore } from '@/stores/useToastStore'

export interface AgentChatOptions {
  wide: Ref<boolean>
  narrowPane: Ref<'chat' | 'task' | 'capabilities'>
  workspaceTab: Ref<'task' | 'capabilities'>
  showWorkspace: Ref<boolean>
  scrollBottom: () => Promise<void>
}

export function useAgentChat(options: AgentChatOptions) {
  const route = useRoute()
  const { locale, t } = useAppLocale()
  const gamesStore = useGamesStore()
  const toast = useToastStore()

  const threads = ref<StoredThread[]>([])
  const activeThreadId = ref('')
  const draft = ref('')
  const sending = ref(false)
  const statusText = ref('')
  const abortController = ref<AbortController | null>(null)

  // Live Agent Session State
  const authorization = ref<AgentAuthorization | null>(null)
  const taskState = ref<AgentTaskState | null>(null)
  const taskPlan = ref<AgentTaskPlan | null>(null)
  const queuedSteerCount = ref(0)
  const pendingApproval = ref<AgentApproval | null>(null)
  const activeDraftId = ref('')
  const activeDraftReview = ref<AgentDraftReview | null>(null)
  const authBusy = ref(false)
  const actionBusy = ref(false)

  let activeQueue: ProgressiveTextQueue | null = null
  let sessionHasAttachment = false
  const seqTracker = createEventSeqTracker()

  const activeThread = computed(() => threads.value.find(th => th.id === activeThreadId.value) || threads.value[0])
  const messages = computed(() => activeThread.value?.messages || [])
  const agentContext = computed(() => buildAgentContext(route, gamesStore.currentGameKey))
  const approvalInvalid = computed(() => Boolean(pendingApproval.value?.expired || pendingApproval.value?.recovery_required))

  function persistThreads() {
    persistStoredThreads(threads.value)
  }

  function resetSessionState() {
    seqTracker.reset()
    sessionHasAttachment = false
    authorization.value = null
    taskState.value = null
    taskPlan.value = null
    queuedSteerCount.value = 0
    pendingApproval.value = null
    activeDraftId.value = ''
    activeDraftReview.value = null
  }

  function createThread(): StoredThread {
    const th = createStoredThread(t('agentNewSession'))
    threads.value.unshift(th)
    activeThreadId.value = th.id
    resetSessionState()
    persistThreads()
    return th
  }

  function initThreads() {
    const raw = loadStoredThreads()
    if (raw.length) {
      threads.value = raw
      activeThreadId.value = raw[0].id
      return
    }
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
      resetSessionState()
      return
    }
    seqTracker.reset()
    try {
      const snap = await getAssistantAgentSession(sid)
      seqTracker.sync(snap.last_event_seq)
      authorization.value = snap.authorization || null
      taskState.value = snap.task || null
      taskPlan.value = snap.task_plan || null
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
    } catch {
      seqTracker.reset()
    }
  }

  function openWorkspacePane(tab: 'task' | 'capabilities' = 'task') {
    options.workspaceTab.value = tab
    if (options.wide.value) options.showWorkspace.value = true
    else options.narrowPane.value = tab
  }

  function handleStreamEvent(thread: StoredThread, msg: UiMessage, ev: string, payload: Record<string, unknown>) {
    const active = activeThreadId.value === thread.id
    if (ev === 'session' && typeof payload.session_id === 'string' && payload.session_id !== thread.sessionId) {
      if (active) seqTracker.reset()
    }
    if (active && !seqTracker.accept(payload)) return
    applyAgentEvent(eventContext(thread, msg), ev, payload)
  }

  function eventContext(thread: StoredThread, msg: UiMessage): AgentEventContext {
    return {
      thread,
      msg,
      isActive: () => activeThreadId.value === thread.id,
      statusText,
      authorization,
      taskState,
      taskPlan,
      queuedSteerCount,
      pendingApproval,
      activeDraftId,
      activeDraftReview,
      persistThreads,
      openWorkspacePane,
    }
  }

  async function sendPrompt(overrideText?: string, continuing = false) {
    const txt = (overrideText ?? draft.value).trim()
    if (!txt) return
    if (sending.value) {
      const th = activeThread.value
      const sid = th?.sessionId
      if (!th || !sid) return
      try {
        const res = await steerAssistantAgent(sid, txt)
        if (res.queued) {
          if (!overrideText) draft.value = ''
          th.messages.push({ id: `u_${Date.now()}`, role: 'user', content: txt })
          queuedSteerCount.value = Number(res.queue_size ?? (queuedSteerCount.value + 1))
          persistThreads()
          toast.info(t('agentSteeringQueued'))
          await options.scrollBottom()
        }
      } catch (err) {
        toast.error(errorMessage(err))
      }
      return
    }
    const th = activeThread.value || createThread()
    if (!th.messages.length) th.title = txt.slice(0, 26)
    th.messages.push({ id: `u_${Date.now()}`, role: 'user', content: txt })
    if (!overrideText) draft.value = ''

    const replyMsg = reactive<UiMessage>({ id: `a_${Date.now() + 1}`, role: 'assistant', content: '', tools: [], sources: [] })
    th.messages.push(replyMsg)
    th.updatedAt = Date.now()
    persistThreads()
    if (!options.wide.value) options.narrowPane.value = 'chat'
    await options.scrollBottom()

    sending.value = true
    statusText.value = ''
    const ac = new AbortController()
    abortController.value = ac
    let resolveDisplay!: () => void
    const displayComplete = new Promise<void>(resolve => { resolveDisplay = resolve })
    const queue = new ProgressiveTextQueue({
      onText: (chunk) => { replyMsg.content += chunk; void options.scrollBottom() },
      onIdle: () => resolveDisplay(),
    })
    activeQueue = queue

    try {
      const history = th.messages
        .filter(m => m.id !== replyMsg.id)
        .slice(-16)
        .map(m => ({ role: m.role, content: m.content }))
      const runStream = (sid: string | undefined) => streamAssistantAgent(
        history,
        locale.value,
        {
          onDelta: (delta) => { queue.push(delta) },
          onSources: (sources) => { replyMsg.sources = sources },
          onReset: () => { queue.resetPending(); replyMsg.content = '' },
          onAgentEvent: (ev, payload) => { handleStreamEvent(th, replyMsg, ev, payload); void options.scrollBottom() },
        },
        { signal: ac.signal, sessionId: sid, context: continuing ? { ...agentContext.value, task_action: 'continue' } : agentContext.value },
      )
      try {
        await runStream(th.sessionId)
      } catch (firstErr) {
        const hasElevatedAuth = Boolean(authorization.value?.mode && authorization.value.mode !== 'suggest')
        const canRecover = Boolean(
          th.sessionId && !continuing && !ac.signal.aborted
          && !sessionHasAttachment && !hasElevatedAuth
          && activeThread.value?.id === th.id && isRecoverableAgentSessionError(firstErr),
        )
        if (!canRecover) throw firstErr
        th.sessionId = ''
        resetSessionState()
        queue.resetPending()
        statusText.value = ''
        replyMsg.content = ''
        replyMsg.tools = []
        replyMsg.sources = []
        replyMsg.navigateTo = undefined
        persistThreads()
        await runStream(undefined)
      }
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
      queuedSteerCount.value = 0
      statusText.value = ''
      abortController.value = null
      th.updatedAt = Date.now()
      persistThreads()
      await options.scrollBottom()
    }
  }

  async function retryLastTurn() {
    if (sending.value || !activeThread.value) return
    const list = activeThread.value.messages
    const lastUserIdx = findLastUserMessageIndex(list)
    if (lastUserIdx < 0) return
    const text = list[lastUserIdx].content
    list.splice(lastUserIdx)
    persistThreads()
    await sendPrompt(text)
  }

  async function continueBudgetedTask() {
    if (sending.value || actionBusy.value) return
    await sendPrompt(t('agentContinueTaskPrompt'), true)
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
    await options.scrollBottom()

    try {
      let confirmResult: AgentConfirmResult | null = null
      const handlers = {
        onDelta: (d: string) => { logMsg.content += d; void options.scrollBottom() },
        onAgentEvent: (ev: string, p: Record<string, unknown>) => handleStreamEvent(th, logMsg, ev, p),
        onConfirmResult: (res: AgentConfirmResult) => {
          confirmResult = res
          pendingApproval.value = settleApprovalCard(pendingApproval.value, ap, res)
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
      await options.scrollBottom()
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
        sessionHasAttachment = true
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

  watch(activeThreadId, () => { void restoreServerSession() })

  onMounted(() => { initThreads() })
  onBeforeUnmount(() => {
    activeQueue?.cancel()
    abortController.value?.abort()
  })

  return {
    activeThread,
    activeThreadId,
    messages,
    threads,
    draft,
    sending,
    statusText,
    authorization,
    taskState,
    taskPlan,
    queuedSteerCount,
    pendingApproval,
    activeDraftId,
    activeDraftReview,
    authBusy,
    actionBusy,
    agentContext,
    approvalInvalid,
    persistThreads,
    createThread,
    deleteThread,
    restoreServerSession,
    openWorkspacePane,
    sendPrompt,
    retryLastTurn,
    continueBudgetedTask,
    stopGeneration,
    handleAuthorize,
    handleApproval,
    invalidateApprovalForDraft,
    handleDraftReview,
    handleDraftSave,
    handleServerAttach,
  }
}
