import { nextTick, ref } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  stream: vi.fn(),
  session: vi.fn(),
  cancel: vi.fn(),
  confirm: vi.fn(),
  resume: vi.fn(),
}))

vi.mock('../src/api/assistant', () => ({
  streamAssistantAgent: mocks.stream,
  getAssistantAgentSession: mocks.session,
  cancelAssistantAgent: mocks.cancel,
  streamAssistantAgentConfirm: mocks.confirm,
  streamAssistantAgentResume: mocks.resume,
  authorizeAssistantAgent: vi.fn(),
  reviewAssistantAgent: vi.fn(),
}))

import { useCreatorAssistant } from '../src/composables/useCreatorAssistant'
import { useAssistant } from '../src/composables/useAssistant'
import {
  ASSISTANT_CONVERSATIONS_STORAGE_KEY,
  useAssistantConversations,
} from '../src/composables/useAssistantConversations'

describe('useCreatorAssistant', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.clearAllMocks()
    mocks.cancel.mockResolvedValue({ ok: true })
    mocks.session.mockResolvedValue({ status: 'idle', pending: null, task: null })
    useAssistant().clear()
  })

  it('keeps project conversations separate and restores each project transcript', async () => {
    const scope = ref<string | undefined>('project-a')
    const assistant = useCreatorAssistant(scope)
    await nextTick()
    assistant.messages.value.push({ role: 'user', content: '给 A 加一个 NPC' })

    scope.value = 'project-b'
    await nextTick()
    await Promise.resolve()
    expect(assistant.messages.value).toEqual([])
    assistant.messages.value.push({ role: 'user', content: '给 B 加一条规则' })

    scope.value = 'project-a'
    await nextTick()
    await Promise.resolve()
    expect(assistant.messages.value.map(message => message.content)).toEqual(['给 A 加一个 NPC'])
  })

  it('rejects late SSE deltas, events, and errors after switching projects', async () => {
    let releaseStream!: () => void
    let failStream!: (error: Error) => void
    let capturedHandlers: {
      onDelta: (delta: string) => void
      onAgentEvent: (event: string, payload: Record<string, unknown>) => void
    } | null = null
    let capturedSignal: AbortSignal | undefined

    mocks.stream.mockImplementation((_messages, _locale, handlers, signal) => {
      capturedHandlers = handlers
      capturedSignal = signal
      return new Promise<void>((resolve, reject) => {
        releaseStream = resolve
        failStream = reject
      })
    })

    const scope = ref<string | undefined>('project-a')
    const assistant = useCreatorAssistant(scope)
    await nextTick()

    const sendPromise = assistant.send('为 A 写第一章', 'zh-CN')
    expect(assistant.streaming.value).toBe(true)

    // Switch to project B mid-stream
    scope.value = 'project-b'
    await nextTick()
    await Promise.resolve()

    expect(capturedSignal?.aborted).toBe(true)
    expect(assistant.streaming.value).toBe(false)
    expect(assistant.messages.value).toEqual([])
    expect(assistant.sessionId.value).toBeNull()

    // Late events from project A arrive after switching to project B
    capturedHandlers!.onDelta('late delta from A')
    capturedHandlers!.onAgentEvent('session', { session_id: 'session-a-leaked' })
    capturedHandlers!.onAgentEvent('status', { message: 'leaked status' })
    capturedHandlers!.onAgentEvent('approval', {
      approval_id: 'apr-a',
      plan_digest: 'dig-a',
      tool: 'creator_project_update',
    })
    capturedHandlers!.onAgentEvent('task', { status: 'running', completed_steps: 2 })
    failStream(new Error('late network error from A'))
    await sendPromise

    // Project B must remain completely clean
    expect(assistant.messages.value).toEqual([])
    expect(assistant.sessionId.value).toBeNull()
    expect(assistant.status.value).toBe('')
    expect(assistant.pendingApproval.value).toBeNull()
    expect(assistant.task.value).toBeNull()
    expect(localStorage.getItem('diceframe_creator_assistant_session_project-b')).toBeNull()

    void releaseStream
  })

  it('isolates scoped creator conversation archives from global assistant and other projects', async () => {
    const globalAssistant = useAssistant()
    const globalHistory = useAssistantConversations()
    globalAssistant.messages.value.push({ role: 'user', content: '全局助手问题' })
    await nextTick()
    expect(globalHistory.conversations.value.map(item => item.title)).toEqual(['全局助手问题'])

    const scope = ref<string | undefined>('project-a')
    const creatorAssistant = useCreatorAssistant(scope)
    const creatorHistory = useAssistantConversations({ scope, assistant: creatorAssistant })
    await nextTick()

    creatorAssistant.messages.value.push({ role: 'user', content: '工程 A 第一段' })
    await nextTick()
    expect(creatorHistory.conversations.value.map(item => item.title)).toEqual(['工程 A 第一段'])
    const firstCreatorId = creatorHistory.activeId.value

    // Starting a new conversation in Creator must NOT clear Global assistant
    expect(creatorHistory.startNew()).toBe(true)
    expect(creatorAssistant.messages.value).toEqual([])
    expect(globalAssistant.messages.value.map(m => m.content)).toEqual(['全局助手问题'])

    creatorAssistant.messages.value.push({ role: 'user', content: '工程 A 第二段' })
    await nextTick()
    expect(creatorHistory.conversations.value.map(item => item.title)).toEqual(['工程 A 第二段', '工程 A 第一段'])

    // Switching to Project B must show Project B's own empty archive, never Project A or Global
    scope.value = 'project-b'
    await nextTick()
    await Promise.resolve()
    expect(creatorHistory.conversations.value).toEqual([])
    expect(creatorAssistant.messages.value).toEqual([])

    creatorAssistant.messages.value.push({ role: 'user', content: '工程 B 对话' })
    await nextTick()
    expect(creatorHistory.conversations.value.map(item => item.title)).toEqual(['工程 B 对话'])

    // Switching back to Project A restores Project A's archive without B's messages
    scope.value = 'project-a'
    await nextTick()
    await Promise.resolve()
    expect(creatorHistory.conversations.value.map(item => item.title)).toEqual(['工程 A 第二段', '工程 A 第一段'])

    await creatorHistory.open(firstCreatorId)
    expect(creatorAssistant.messages.value.map(m => m.content)).toEqual(['工程 A 第一段'])

    // Global storage and Global assistant remain completely unaffected
    expect(globalAssistant.messages.value.map(m => m.content)).toEqual(['全局助手问题'])
    const globalStored = JSON.parse(localStorage.getItem(ASSISTANT_CONVERSATIONS_STORAGE_KEY) || '{}')
    expect(globalStored.items.map((item: { title: string }) => item.title)).toEqual(['全局助手问题'])
  })

  it('archives an in-flight project transcript under the old scope when switching', async () => {
    const scope = ref<string | undefined>('project-a')
    const assistant = useCreatorAssistant(scope)
    const history = useAssistantConversations({ scope, assistant })
    await nextTick()

    // Project A already has one archived conversation.
    assistant.messages.value.push({ role: 'user', content: '工程 A 旧对话' })
    await nextTick()
    expect(history.conversations.value.map(item => item.title)).toEqual(['工程 A 旧对话'])

    // Start a second conversation and leave the reply streaming.
    expect(history.startNew()).toBe(true)
    assistant.messages.value.push({ role: 'user', content: '工程 A 新对话' })
    assistant.streaming.value = true
    await nextTick()

    // Switch to B while A is still streaming. The streaming watcher now fires
    // with the scope already changed, so the outgoing transcript must have
    // been flushed before the switch.
    scope.value = 'project-b'
    await nextTick()
    await Promise.resolve()

    expect(assistant.messages.value).toEqual([])
    expect(history.conversations.value).toEqual([])

    scope.value = 'project-a'
    await nextTick()
    await Promise.resolve()

    const titles = history.conversations.value.map(item => item.title)
    expect(titles).toEqual(['工程 A 新对话', '工程 A 旧对话'])
    expect(titles).not.toContain('工程 B 对话')

    // The archive on disk is project A's, not a cross-project overwrite.
    const stored = JSON.parse(localStorage.getItem(
      'diceframe_creator_assistant_conversations_project-a',
    ) || '{}')
    expect(stored.items.map((item: { title: string }) => item.title))
      .toEqual(['工程 A 新对话', '工程 A 旧对话'])
  })

  it('discards stale scopedOpen results when conversations are opened rapidly', async () => {
    const scope = ref<string | undefined>('project-a')
    const assistant = useCreatorAssistant(scope)
    const history = useAssistantConversations({ scope, assistant })
    await nextTick()

    assistant.messages.value.push({ role: 'user', content: '第一段' })
    await nextTick()
    const firstId = history.activeId.value

    expect(history.startNew()).toBe(true)
    assistant.messages.value.push({ role: 'user', content: '第二段' })
    await nextTick()
    const secondId = history.activeId.value

    expect(history.startNew()).toBe(true)
    assistant.messages.value.push({ role: 'user', content: '第三段' })
    await nextTick()
    expect(history.activeId.value).not.toBe(firstId)

    // Fire two opens without awaiting the first; only the newest may win.
    const firstOpen = history.open(firstId)
    const secondOpen = history.open(secondId)
    expect(await firstOpen).toBe(false)
    expect(await secondOpen).toBe(true)

    expect(history.activeId.value).toBe(secondId)
    expect(assistant.messages.value.map(message => message.content)).toEqual(['第二段'])
  })

  it('rejects late confirmApproval and restoreSession results after switching projects', async () => {
    let resolveRestoreA!: (snapshot: Record<string, unknown>) => void
    let releaseConfirmA!: () => void

    localStorage.setItem('diceframe_creator_assistant_session_project-a', 'session-a')
    localStorage.setItem('diceframe_creator_assistant_session_project-b', 'session-b')

    mocks.session.mockImplementation((id: string) => {
      if (id === 'session-a') {
        return new Promise((resolve) => { resolveRestoreA = resolve })
      }
      return Promise.resolve({ session_id: 'session-b', status: 'idle', pending: null, task: null })
    })

    mocks.confirm.mockImplementation(async (_sid, _aid, _digest, _approved, handlers) => {
      await new Promise<void>((resolve) => { releaseConfirmA = resolve })
      handlers.onDelta('late approval delta from A')
      handlers.onAgentEvent('status', { message: 'leaked confirm status' })
      handlers.onAgentEvent('task', { status: 'completed', completed_steps: 3 })
      handlers.onConfirmResult({
        ok: true,
        pending: { approval_id: 'apr-next', plan_digest: 'dig-next', tool: 'creator_project_update' },
      })
    })

    const scope = ref<string | undefined>('project-a')
    const assistant = useCreatorAssistant(scope)
    await nextTick()

    // Seed a pending approval on project A and start confirming it while restoreSession(A) is also pending
    assistant.pendingApproval.value = {
      approval_id: 'apr-a',
      plan_digest: 'dig-a',
      tool: 'creator_project_update',
    }
    const confirmPromise = assistant.confirmApproval(true)
    expect(assistant.actionBusy.value).toBe(true)

    // Switch to project B mid-confirmApproval and mid-restoreSession
    scope.value = 'project-b'
    await nextTick()
    await Promise.resolve()

    // Both stale restoreSession(A) and stale confirmApproval(A) resolve after the switch
    resolveRestoreA({
      session_id: 'session-a',
      status: 'approval_required',
      pending: { approval_id: 'apr-stale', plan_digest: 'dig-stale', tool: 'creator_project_update' },
      task: { status: 'approval_required', completed_steps: 1 },
    })
    releaseConfirmA()
    await confirmPromise
    await Promise.resolve()
    await nextTick()

    // Project B must remain completely clean
    expect(assistant.sessionId.value).toBe('session-b')
    expect(assistant.messages.value).toEqual([])
    expect(assistant.status.value).toBe('idle')
    expect(assistant.pendingApproval.value).toBeNull()
    expect(assistant.task.value).toBeNull()
    expect(assistant.actionBusy.value).toBe(false)
  })

  it('does not auto-confirm expired or recovery_required approvals when autoApprove is enabled', async () => {
    localStorage.setItem('diceframe_creator_auto_approve', '1')
    localStorage.setItem('diceframe_creator_assistant_session_project-a', 'session-a')

    const scope = ref<string | undefined>('project-a')
    const assistant = useCreatorAssistant(scope)
    await nextTick()
    await Promise.resolve()
    expect(assistant.autoApprove.value).toBe(true)

    assistant.pendingApproval.value = {
      approval_id: 'apr-expired',
      plan_digest: 'dig-expired',
      tool: 'creator_project_update',
      expired: true,
    }
    await nextTick()
    expect(mocks.confirm).not.toHaveBeenCalled()

    assistant.pendingApproval.value = {
      approval_id: 'apr-recovery',
      plan_digest: 'dig-recovery',
      tool: 'creator_project_update',
      recovery_required: true,
    }
    await nextTick()
    expect(mocks.confirm).not.toHaveBeenCalled()
  })
})
