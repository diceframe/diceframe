import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, enableAutoUnmount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { nextTick } from 'vue'
import * as api from '@/features/assistant/api'
import CreatorVisualEditor from '../CreatorVisualEditor.vue'
import CreatorStudioPage from '../CreatorStudioPage.vue'
import CreatorOverviewDashboard from '../studio/CreatorOverviewDashboard.vue'
import CreatorCopilotPane from '../CreatorCopilotPane.vue'

const detail = vi.hoisted(() => vi.fn())
vi.mock('@/api/endpoints', () => ({ catalogApi: { creatorDetail: detail } }))
vi.mock('@/features/assistant/api', () => ({
  getAssistantAgentSession: vi.fn(),
  steerAssistantAgent: vi.fn(),
  streamAssistantAgent: vi.fn(),
  streamAssistantAgentConfirm: vi.fn(),
}))
vi.mock('vue-router', async importOriginal => ({
  ...await importOriginal<typeof import('vue-router')>(),
  useRouter: () => ({}), useRoute: () => ({ params: { projectId: 'pid' }, query: {} }),
}))
vi.mock('../useCreatorStudioGuide', () => ({ useCreatorStudioGuide() {} }))
vi.mock('@/composables', () => ({ useUnsavedGuard: () => ({}) }))

enableAutoUnmount(afterEach)
const send = vi.mocked(api.streamAssistantAgent)
const updated = { id: 'pid', revision: 2, files: {
  'plugin.json': JSON.stringify({ name: 'Fog', id: 'fog', description: 'A mystery' }),
} }
const write = { ok: true, project: updated, changed: ['plugin.json'], auto_validation: { ok: true } }
const tool = 'creator_project_patch_file'

async function studio() {
  const wrapper = mount(CreatorStudioPage, { global: { plugins: [createPinia()], stubs: {
    DfPageShell: { template: '<div><slot /></div>' },
    CreatorStudioHeader: true, CreatorBlueprintRail: true, CreatorVisualEditor: true,
    CreatorAddModuleModal: true, SubmissionWizard: true, DfModal: true,
    AssistantOrbAvatar: true, AgentAuthorizationPanel: true,
    AgentMessageItem: { props: ['message'], template: '<div>{{ message.content }}</div>' },
  } } })
  await flushPromises()
  const dashboard = wrapper.getComponent(CreatorOverviewDashboard)
  const click = () => dashboard.findAll('ul li button')[0]!.trigger('click')
  const done = (id: string) => dashboard.props('blueprint').readiness.find(r => r.id === id)?.done
  return { wrapper, click, done, dashboard }
}

beforeEach(() => {
  localStorage.clear()
  vi.resetAllMocks()
  detail.mockResolvedValue({ project: { id: 'pid', revision: 1, files: { 'plugin.json': '{}' } } })
})

describe('Creator checklist and chat', () => {
  it('opens a collapsed pane and sends the missing manifest fields on the first click', async () => {
    const { wrapper, click } = await studio()
    wrapper.getComponent(CreatorCopilotPane).vm.$emit('collapse')
    await nextTick()
    await click()
    await flushPromises()
    expect(send).toHaveBeenCalledOnce()
    const request = send.mock.calls[0]![0].at(-1)!.content
    expect(request).toContain('plugin.json')
    expect(request).toContain('description')
    expect(request).not.toContain('README')
    expect(request).not.toContain('plan_first')
  })

  it('renders deltas while streaming and follows text and tools to the bottom', async () => {
    const { wrapper, click } = await studio()
    let finish!: () => void
    send.mockImplementation(() => new Promise<void>(resolve => { finish = resolve }))
    await click()
    await flushPromises()
    const handlers = send.mock.calls[0]![2]
    const list = wrapper.get('[data-testid="creator-copilot-pane"] .flex-1.overflow-y-auto').element
    Object.defineProperty(list, 'scrollHeight', { value: 500 })
    handlers.onDelta?.('streaming now')
    await flushPromises()
    expect(wrapper.text()).toContain('streaming now')
    expect(list.scrollTop).toBe(500)
    list.scrollTop = 0
    handlers.onAgentEvent?.('tool_start', { tool })
    await flushPromises()
    expect(list.scrollTop).toBe(500)
    finish()
  })

  it('syncs nested automatic receipts and ignores stale checks or another project', async () => {
    const { click, done, dashboard } = await studio()
    detail.mockResolvedValue({ project: updated })
    send.mockImplementation(async (_, __, handlers) => {
      handlers.onAgentEvent?.('tool_result', { tool, result: { ok: true, result: write } })
      handlers.onAgentEvent?.('tool_result', { tool: 'creator_project_validate', result: {
        project_id: 'pid', revision: 1, ok: false, errors: ['old'],
      } })
      handlers.onAgentEvent?.('tool_result', { tool, result: { ok: true, result: {
        ...write, project: { ...updated, id: 'other' },
      } } })
    })
    await click()
    await flushPromises()
    expect(detail).toHaveBeenCalledTimes(2)
    expect(dashboard.props('blueprint').description).toBe('A mystery')
    expect(done('validated')).toBe(true)
  })

  it('keeps a dirty editor when a write changes the selected file', async () => {
    const { wrapper, dashboard } = await studio()
    dashboard.vm.$emit('navigate', 'manifest', 'plugin.json')
    await flushPromises()
    const editor = wrapper.getComponent(CreatorVisualEditor)
    editor.vm.$emit('update:modelValue', 'unsaved draft')
    await nextTick()
    detail.mockResolvedValue({ project: updated })
    wrapper.getComponent(CreatorCopilotPane).vm.$emit('files-changed', { tool, revision: 2, paths: ['plugin.json'] })
    await flushPromises()
    expect(editor.props('modelValue')).toBe('unsaved draft')
  })

  it.each([false, true])('refreshes after approval (partial batch %s)', async (batch) => {
    const { wrapper, click, dashboard } = await studio()
    detail.mockResolvedValue({ project: updated })
    send.mockImplementation(async (_, __, handlers) => {
      handlers.onAgentEvent?.('session', { session_id: 'sid' })
      handlers.onAgentEvent?.('approval', { tool: batch ? '__batch__' : tool, approval_id: 'a', plan_digest: 'd', preview: { target_name: 'plugin.json' } })
    })
    vi.mocked(api.streamAssistantAgentConfirm).mockImplementation(async (_, __, ___, ____, handlers) => {
      handlers.onConfirmResult?.(batch ? { ok: false, result: { status: 'partial', results: [
        { tool, ok: true, result: write }, { tool, ok: false, error: 'failed' },
      ] } } : { ok: true, result: write })
    })
    await click()
    await flushPromises()
    expect(wrapper.get('[data-testid="creator-copilot-approval"]').text()).toContain('plugin.json')
    await wrapper.get('[data-testid="creator-copilot-approval"] button').trigger('click')
    await flushPromises()
    expect(dashboard.props('blueprint').description).toBe('A mystery')
    expect(wrapper.find('[data-testid="creator-copilot-approval"]').exists()).toBe(false)
  })

  it('applies current validation and does not count compile as a write', async () => {
    const { click, done } = await studio()
    send.mockImplementation(async (_, __, handlers) => {
      for (const name of ['creator_project_validate', 'creator_project_compile']) {
        handlers.onAgentEvent?.('tool_result', { tool: name, result: { project_id: 'pid', revision: 1, ok: true } })
      }
    })
    await click()
    await flushPromises()
    expect(done('validated')).toBe(true)
    expect(detail).toHaveBeenCalledOnce()
  })

  it('AI fill refreshes name, id, description and checklist only from authoritative write + revision check, never model self-claim', async () => {
    const { click, done, dashboard } = await studio()
    // 1) Model self-claims completion with no write receipt and an outdated revision validation:
    // checklist and blueprint metadata must NOT be checked off.
    send.mockImplementation(async (_, __, handlers) => {
      handlers.onDelta?.('I updated name, id, and description in plugin.json and validated everything!')
      handlers.onAgentEvent?.('task', { status: 'unverified', completion_evidence: { verified: false } })
      handlers.onAgentEvent?.('tool_result', {
        tool: 'creator_project_validate',
        result: { project_id: 'pid', revision: 0, ok: true },
      })
    })
    await click()
    await flushPromises()
    expect(detail).toHaveBeenCalledOnce()
    expect(dashboard.props('blueprint').description).toBe('')
    expect(done('validated')).toBe(false)

    // 2) Authoritative write receipt at revision 2 refreshes name, id, description and readiness.
    detail.mockResolvedValue({ project: updated })
    send.mockImplementation(async (_, __, handlers) => {
      handlers.onAgentEvent?.('tool_result', { tool, result: { ok: true, result: write } })
    })
    await click()
    await flushPromises()
    expect(detail).toHaveBeenCalledTimes(2)
    expect(dashboard.props('blueprint').name).toBe('Fog')
    expect(dashboard.props('blueprint').description).toBe('A mystery')
    expect(done('meta')).toBe(true)
    expect(done('validated')).toBe(true)
  })

  it('keeps second approval card intact when old confirm_result arrives and deduplicates old seq events', async () => {
    const { wrapper, click } = await studio()
    detail.mockResolvedValue({ project: updated })
    send.mockImplementation(async (_, __, handlers) => {
      handlers.onAgentEvent?.('session', { session_id: 'sid', seq: 1 })
      handlers.onAgentEvent?.('approval', {
        tool, approval_id: 'app-1', plan_digest: 'd1', preview: { target_name: 'plugin.json' },
      })
    })
    vi.mocked(api.streamAssistantAgentConfirm).mockImplementation(async (_, __, ___, ____, handlers) => {
      // Continuation emits a brand new second approval card BEFORE old confirm_result finishes.
      handlers.onAgentEvent?.('task', { status: 'approval_required', completed_steps: 1, seq: 5 })
      handlers.onAgentEvent?.('approval', {
        tool, approval_id: 'app-2', plan_digest: 'd2', preview: { target_name: 'content/npcs/hero.json' },
      })
      // Stale/duplicate lower seq task event must be ignored.
      handlers.onAgentEvent?.('task', { status: 'completed', completed_steps: 99, seq: 2 })
      // Old confirm_result for app-1 arrives last; must NOT wipe app-2.
      handlers.onConfirmResult?.({ approval_id: 'app-1', ok: true, result: write })
    })
    await click()
    await flushPromises()
    await wrapper.get('[data-testid="creator-copilot-approval"] button').trigger('click')
    await flushPromises()
    const card = wrapper.find('[data-testid="creator-copilot-approval"]')
    expect(card.exists()).toBe(true)
    expect(card.text()).toContain('content/npcs/hero.json')
    expect(wrapper.get('[data-testid="creator-copilot-task-status"]').text()).not.toContain('99')
  })

  it('pauses auto-scroll when user scrolls up and resumes after jumping to bottom', async () => {
    const { wrapper, click } = await studio()
    let finish!: () => void
    send.mockImplementation(() => new Promise<void>(resolve => { finish = resolve }))
    await click()
    await flushPromises()
    const handlers = send.mock.calls[0]![2]
    const list = wrapper.get('[data-testid="creator-copilot-pane"] .flex-1.overflow-y-auto')
    Object.defineProperty(list.element, 'scrollHeight', { value: 600, configurable: true })
    Object.defineProperty(list.element, 'clientHeight', { value: 200, configurable: true })

    // User scrolls up far from bottom.
    list.element.scrollTop = 50
    await list.trigger('scroll')
    handlers.onDelta?.('more streamed output')
    await flushPromises()
    // Should NOT yank scrollTop back to 600; instead show jump-to-bottom pill.
    expect(list.element.scrollTop).toBe(50)
    const jumpBtn = wrapper.find('[data-testid="creator-copilot-jump-bottom"]')
    expect(jumpBtn.exists()).toBe(true)

    // Clicking jump-to-bottom snaps to bottom and re-enables auto-follow.
    await jumpBtn.trigger('click')
    await flushPromises()
    expect(list.element.scrollTop).toBe(600)
    expect(wrapper.find('[data-testid="creator-copilot-jump-bottom"]').exists()).toBe(false)
    finish()
  })

  it('distinguishes saved_validation_failed and waiting_input task states clearly', async () => {
    const { wrapper, click } = await studio()
    send.mockImplementation(async (_, __, handlers) => {
      handlers.onAgentEvent?.('task', { status: 'saved_validation_failed', completed_steps: 1, seq: 1 })
    })
    await click()
    await flushPromises()
    const statusEl = wrapper.get('[data-testid="creator-copilot-task-status"]')
    expect(statusEl.html()).toContain('var(--danger)')
  })

  it('resets seqTracker when restoreSession fails so a rebuilt session seq=1 is not dropped', async () => {
    localStorage.setItem('df_v3_creator_copilot_session_pid', 'expired-sid')
    vi.mocked(api.getAssistantAgentSession).mockRejectedValueOnce(new Error('404 expired'))
    const { wrapper, click } = await studio()
    send.mockImplementation(async (_, __, handlers) => {
      handlers.onAgentEvent?.('session', { session_id: 'fresh-sid', seq: 1 })
      handlers.onAgentEvent?.('task', { status: 'approval_required', completed_steps: 1, seq: 2 })
      handlers.onAgentEvent?.('approval', {
        tool, approval_id: 'fresh-app', plan_digest: 'd-fresh', preview: { target_name: 'plugin.json' },
      })
    })
    await click()
    await flushPromises()
    expect(wrapper.find('[data-testid="creator-copilot-approval"]').exists()).toBe(true)
    expect(localStorage.getItem('df_v3_creator_copilot_session_pid')).toBe('fresh-sid')
  })

  it('shows continuing status during confirm busy and keeps draft when steer is rejected', async () => {
    const { wrapper, click } = await studio()
    send.mockImplementation(async (_, __, handlers) => {
      handlers.onAgentEvent?.('session', { session_id: 'sid', seq: 1 })
      handlers.onAgentEvent?.('task', { status: 'approval_required', completed_steps: 1, seq: 2 })
      handlers.onAgentEvent?.('approval', {
        tool, approval_id: 'a1', plan_digest: 'd1', preview: { target_name: 'plugin.json' },
      })
    })
    await click()
    await flushPromises()

    // Rejected steer must preserve user input draft.
    vi.mocked(api.steerAssistantAgent).mockResolvedValueOnce({
      ok: true, session_id: 'sid', queued: false, active: false, rejected_reason: 'task_closed',
    })
    const input = wrapper.get('[data-testid="creator-copilot-pane"] textarea')
    await input.setValue('keep this draft')
    await input.trigger('keydown.enter')
    await flushPromises()
    expect((input.element as HTMLTextAreaElement).value).toBe('keep this draft')

    // While confirm continuation is in-flight, task status must reflect busy rather than awaiting approval.
    let finishConfirm!: () => void
    vi.mocked(api.streamAssistantAgentConfirm).mockImplementation(() => new Promise<void>(resolve => {
      finishConfirm = resolve
    }))
    await wrapper.get('[data-testid="creator-copilot-approval"] button').trigger('click')
    await flushPromises()
    const statusEl = wrapper.get('[data-testid="creator-copilot-task-status"]')
    expect(statusEl.text()).toContain('Continuing')
    expect(statusEl.html()).not.toContain('var(--amber)')
    finishConfirm()
    await flushPromises()
  })
})
