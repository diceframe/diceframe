import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import { i18n } from '@/lib/i18n'
import { parseAgentConfirmResponse } from '../agentConfirmParser'

const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  apiBlob: vi.fn(),
  gameLorebooks: vi.fn(),
  directorGet: vi.fn(),
  directorSet: vi.fn(),
  directorClear: vi.fn(),
  rollRequests: vi.fn(),
  createRollRequest: vi.fn(),
  resolveRoll: vi.fn(),
  cancelRoll: vi.fn(),
  freeRoll: vi.fn(),
  storyRecap: vi.fn(),
  preferencesGet: vi.fn(),
  preferencesSave: vi.fn(),
  preferencesApplyDefaults: vi.fn(),
  contextTrace: vi.fn(),
  askGm: vi.fn(),
  negotiateGm: vi.fn(),
  adoptNegotiation: vi.fn(),
  storyboardDraft: vi.fn(),
  analyzeStoryboard: vi.fn(),
  generateCurrentRoundImage: vi.fn(),
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
}))

vi.mock('@/api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/client')>()
  return {
    ...actual,
    api: mocks.api,
    apiBlob: mocks.apiBlob,
  }
})

vi.mock('@/api/endpoints', () => ({
  gamesApi: {
    gameLorebooks: mocks.gameLorebooks,
    directorGet: mocks.directorGet,
    directorSet: mocks.directorSet,
    directorClear: mocks.directorClear,
    rollRequests: mocks.rollRequests,
    createRollRequest: mocks.createRollRequest,
    resolveRoll: mocks.resolveRoll,
    cancelRoll: mocks.cancelRoll,
    freeRoll: mocks.freeRoll,
    storyRecap: mocks.storyRecap,
    preferencesGet: mocks.preferencesGet,
    preferencesSave: mocks.preferencesSave,
    preferencesApplyDefaults: mocks.preferencesApplyDefaults,
    contextTrace: mocks.contextTrace,
    askGm: mocks.askGm,
    negotiateGm: mocks.negotiateGm,
    adoptNegotiation: mocks.adoptNegotiation,
  },
}))

vi.mock('@/features/rulesets/api', () => ({
  playDeepApi: {
    storyboardDraft: mocks.storyboardDraft,
    analyzeStoryboard: mocks.analyzeStoryboard,
    generateCurrentRoundImage: mocks.generateCurrentRoundImage,
  },
}))

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({
    error: mocks.toastError,
    success: mocks.toastSuccess,
    info: vi.fn(),
    warning: vi.fn(),
  }),
}))

import GameLorebookSelectionModal from '../GameLorebookSelectionModal.vue'
import PlayDirectorSteerModal from '../PlayDirectorSteerModal.vue'
import ManualRollsPanel from '../ManualRollsPanel.vue'
import CurrentRoundImageModal from '../CurrentRoundImageModal.vue'
import PlayStoryRecapModal from '../PlayStoryRecapModal.vue'
import PlayKpDialog from '../PlayKpDialog.vue'
import PlayPreferencesModal from '../PlayPreferencesModal.vue'
import PlayFreeRollModal from '../PlayFreeRollModal.vue'

const modalStub = {
  template: '<div v-if="open" data-testid="modal-stub"><slot /><slot name="footer" /></div>',
  props: ['open', 'title', 'width', 'size'],
  emits: ['close', 'update:open'],
}

describe('Play core modals & parsers', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    Object.values(mocks).forEach(fn => fn.mockReset())
  })

  it('parses both JSON and SSE confirm_result / error payloads', () => {
    expect(parseAgentConfirmResponse('{"ok":true,"result":{"ok":true}}', 'fail')).toEqual({
      ok: true,
      result: { ok: true },
    })
    const sse = 'event: delta\ndata: {"text":"working"}\n\nevent: confirm_result\ndata: {"ok":true,"result":{"ok":true}}\n\nevent: done\ndata: complete\n\n'
    expect(parseAgentConfirmResponse(sse, 'fail')).toEqual({
      ok: true,
      result: { ok: true },
    })
    const errSse = 'event: error\ndata: {"error":"AGENT_REJECTED"}\n\n'
    expect(() => parseAgentConfirmResponse(errSse, 'fail')).toThrow('AGENT_REJECTED')
  })

  it('GameLorebookSelectionModal parses SSE confirm_result and always closes on cancel failure', async () => {
    mocks.gameLorebooks.mockResolvedValue({
      ok: true,
      game_key: 'g1',
      world_id: 'w1',
      world_name: 'Mistvale',
      mode: 'explicit',
      max_books: 5,
      books: [{ id: 'b1', name: 'Lore A', enabled: true, entry_count: 4, selected: true }],
    })
    mocks.api.mockResolvedValue({
      ok: true,
      session_id: 's1',
      approval: { approval_id: 'a1', plan_digest: 'sha256:' + 'a'.repeat(64), label: 'Set', preview: { books: [{ id: 'b1', name: 'Lore A' }] } },
    })
    mocks.apiBlob.mockResolvedValue({
      text: async () => 'event: confirm_result\ndata: {"ok":true,"result":{"ok":true}}\n\nevent: done\ndata: complete\n\n',
    })

    const wrapper = mount(GameLorebookSelectionModal, {
      props: { open: true, gameKey: 'g1' },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub } },
    })
    await flushPromises()

    const saveBtn = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('saveAction')))
    await saveBtn!.trigger('click')
    await flushPromises()

    const confirmBtn = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('confirm')))
    await confirmBtn!.trigger('click')
    await flushPromises()

    expect(wrapper.emitted('changed')).toHaveLength(1)
    expect(wrapper.emitted('update:open')?.at(-1)).toEqual([false])

    // Now test cancel failure still closes modal cleanly
    mocks.apiBlob.mockRejectedValueOnce(new Error('network down'))
    const wrapper2 = mount(GameLorebookSelectionModal, {
      props: { open: true, gameKey: 'g1' },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub } },
    })
    await flushPromises()
    await wrapper2.findAll('button').find(b => b.text().includes(i18n.global.t('saveAction')))!.trigger('click')
    await flushPromises()
    await wrapper2.findAll('button').find(b => b.text().includes(i18n.global.t('cancel')))!.trigger('click')
    await flushPromises()
    expect(wrapper2.emitted('update:open')?.at(-1)).toEqual([false])
  })

  it('PlayDirectorSteerModal aligns 6 backend presets and disables empty submit', async () => {
    mocks.directorGet.mockResolvedValue({ armed: false, preset: '', text: '' })
    mocks.directorSet.mockResolvedValue({ ok: true })
    const wrapper = mount(PlayDirectorSteerModal, {
      props: { open: true, gameKey: 'g1', isGm: true },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub } },
    })
    await flushPromises()

    const confirmBtn = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('confirm')))!
    expect((confirmBtn.element as HTMLButtonElement).disabled).toBe(true)

    const windfallBtn = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('chronicleDirectorPresetWindfall')))
    expect(windfallBtn).toBeTruthy()
    await windfallBtn!.trigger('click')
    expect((confirmBtn.element as HTMLButtonElement).disabled).toBe(false)
    await confirmBtn.trigger('click')
    await flushPromises()
    expect(mocks.directorSet).toHaveBeenCalledWith('g1', { preset: 'windfall', text: '' })
  })

  it('ManualRollsPanel enforces ability/skill mutual exclusion, DC 1-100, and capability gating', async () => {
    mocks.rollRequests.mockResolvedValue({ requests: [] })
    mocks.createRollRequest.mockResolvedValue({ ok: true })

    // Legacy / non-rules-aware game hides structured check selectors
    const legacyWrapper = mount(ManualRollsPanel, {
      props: {
        open: true,
        gameKey: 'g1',
        game: { game_key: 'g1' } as never,
        isGm: true,
        players: [{ user_id: 'u1', character_name: 'Aria' }] as never,
      },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub } },
    })
    await flushPromises()
    await legacyWrapper.get('#manual-roll-purpose').setValue('check')
    expect(legacyWrapper.find('#manual-roll-ability').exists()).toBe(false)

    // Rules-aware game shows structured check selectors with mutual exclusion & DC 1-100 validation
    const awareWrapper = mount(ManualRollsPanel, {
      props: {
        open: false,
        gameKey: 'g1',
        game: {
          game_key: 'g1',
          ruleset_runtime: { capabilities: { character_lifecycle: 'rules_aware', authoritative_intents: true } },
        } as never,
        runId: 'run1',
        isGm: true,
        players: [{ user_id: 'u1', character_name: 'Aria' }] as never,
      },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub } },
    })
    await awareWrapper.setProps({ open: true })
    await flushPromises()
    await awareWrapper.get('#manual-roll-purpose').setValue('check')
    await awareWrapper.get('#manual-roll-ability').setValue('str')
    await awareWrapper.get('#manual-roll-skill').setValue('stealth')
    expect((awareWrapper.get('#manual-roll-ability').element as HTMLSelectElement).value).toBe('')
    expect((awareWrapper.get('#manual-roll-skill').element as HTMLSelectElement).value).toBe('stealth')

    await awareWrapper.get('#manual-roll-dc-target').setValue('150')
    const sendBtn = awareWrapper.findAll('button').find(b => b.text().includes(i18n.global.t('send')))!
    await sendBtn.trigger('click')
    expect(mocks.toastError).toHaveBeenCalledWith(i18n.global.t('manualRollDcRangeError'))
    expect(mocks.createRollRequest).not.toHaveBeenCalled()

    await awareWrapper.get('#manual-roll-dc-target').setValue('15')
    await sendBtn.trigger('click')
    await flushPromises()
    expect(mocks.createRollRequest).toHaveBeenCalledWith('g1', expect.objectContaining({
      check: expect.objectContaining({ ability: '', skill: 'stealth', dc: 15 }),
    }))
  })

  it('CurrentRoundImageModal disables generate when fixed panelCount lacks matching draft', async () => {
    mocks.storyboardDraft.mockResolvedValue({ panels: [] })
    mocks.analyzeStoryboard.mockResolvedValue({
      panels: [
        { location: 'Hall', description: 'Beat 1', participants: [] },
        { location: 'Gate', description: 'Beat 2', participants: [] },
      ],
    })
    const wrapper = mount(CurrentRoundImageModal, {
      props: {
        open: false,
        gameKey: 'g1',
        game: { game_key: 'g1', scene: 'Hall', round_number: 2 } as never,
        log: [{ round: 2, gm_response: 'Storm rolls over the hall.' }],
        players: [],
      },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub } },
    })
    await wrapper.setProps({ open: true })
    await flushPromises()

    await wrapper.get('#storyboard-panel-count').setValue('2')
    const genBtn = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('storyboardGenerateRound')))!
    expect((genBtn.element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.find('[data-testid="storyboard-needs-analysis-hint"]').exists()).toBe(true)

    await wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('storyboardAnalyze')))!.trigger('click')
    await flushPromises()
    await wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('storyboardApplyCandidate')))!.trigger('click')
    expect((genBtn.element as HTMLButtonElement).disabled).toBe(false)
  })

  it('PlayStoryRecapModal reuses latest existing recap without calling LLM, emits refresh on regenerate', async () => {
    mocks.storyRecap.mockResolvedValue({ ok: true, recap: { text: 'Fresh recap text' } })
    const wrapper = mount(PlayStoryRecapModal, {
      props: {
        open: false,
        gameKey: 'g1',
        log: [{ round: 3, story_recaps: [{ id: 'r1', text: 'Existing recap summary', from_round: 1, to_round: 3 }] }],
      },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub } },
    })
    await wrapper.setProps({ open: true })
    await flushPromises()
    expect(mocks.storyRecap).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Existing recap summary')

    const regenBtn = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('regenerate')))!
    await regenBtn.trigger('click')
    await flushPromises()
    expect(mocks.storyRecap).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  it('PlayKpDialog resets appealsUsed when roundNumber advances and blocks writes when readonly', async () => {
    mocks.negotiateGm.mockResolvedValue({
      reply: 'Fair enough.',
      stance: 'open',
      turn_number: 1,
      appeals_used: 2,
      max_appeals: 2,
    })
    const tabsStub = {
      template: '<div><button v-for="item in items" :key="item.id" type="button" @click="$emit(\'update:modelValue\', item.id)">{{ item.label }}</button></div>',
      props: ['modelValue', 'items'],
      emits: ['update:modelValue'],
    }
    const wrapper = mount(PlayKpDialog, {
      props: { open: true, gameKey: 'g1', roundNumber: 3, readonly: false },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub, DfTabs: tabsStub } },
    })
    const negTab = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('kpTabNegotiate')))!
    await negTab.trigger('click')
    await wrapper.get('#kp-negotiate-input').setValue('Can I use Athletics?')
    const sendBtn = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('kpNegotiateSend')))!
    await sendBtn.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('2')

    await wrapper.setProps({ roundNumber: 4 })
    await flushPromises()
    expect(wrapper.text()).toContain(i18n.global.t('kpNegotiateAppealQuota', { used: 0, max: 2 }))

    await wrapper.setProps({ readonly: true })
    await wrapper.get('#kp-negotiate-input').setValue('Blocked in preview')
    const sendBtnAfter = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('kpNegotiateSend')))!
    expect((sendBtnAfter.element as HTMLButtonElement).disabled).toBe(true)
  })

  it('PlayPreferencesModal skips GM API for non-GM and supports push_supported + apply defaults for GM', async () => {
    const playerWrapper = mount(PlayPreferencesModal, {
      props: { open: false, gameKey: 'g1', isGm: false },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub } },
    })
    await playerWrapper.setProps({ open: true })
    await flushPromises()
    expect(mocks.preferencesGet).not.toHaveBeenCalled()
    expect(playerWrapper.findAll('button').some(b => b.text().includes(i18n.global.t('saveAction')))).toBe(false)

    mocks.preferencesGet.mockResolvedValue({
      ok: true,
      preferences: { push_enabled: true, push_quick_confirm: true, quick_actions_enabled: true, luck_timeout_seconds: 90 },
      push_supported: true,
      can_save_defaults: true,
    })
    mocks.contextTrace.mockResolvedValue({ trace: null })
    mocks.preferencesApplyDefaults.mockResolvedValue({ ok: true })
    const gmWrapper = mount(PlayPreferencesModal, {
      props: { open: false, gameKey: 'g1', isGm: true },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub } },
    })
    await gmWrapper.setProps({ open: true })
    await flushPromises()
    expect(mocks.preferencesGet).toHaveBeenCalledWith('g1')
    expect(gmWrapper.text()).toContain(i18n.global.t('pushRoll'))
    expect(gmWrapper.find('[data-testid="play-prefs-apply-defaults"]').exists()).toBe(true)
    await gmWrapper.get('[data-testid="play-prefs-apply-defaults"]').trigger('click')
    await flushPromises()
    expect(mocks.preferencesApplyDefaults).toHaveBeenCalledWith('g1')
  })

  it('PlayFreeRollModal emits refresh on cancelPending and respects readonly', async () => {
    mocks.rollRequests.mockResolvedValue({
      requests: [{ id: 'mr1', status: 'pending', check: { skill: 'Perception' }, target_uids: ['u1'], results: {} }],
    })
    mocks.cancelRoll.mockResolvedValue({ ok: true })
    const wrapper = mount(PlayFreeRollModal, {
      props: { open: false, gameKey: 'g1', activeUserId: 'u1', isGm: true, readonly: false },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub } },
    })
    await wrapper.setProps({ open: true })
    await flushPromises()
    expect(wrapper.text()).toContain('Perception')

    const cancelBtn = wrapper.find(`button[aria-label="${i18n.global.t('cancel')}"]`)
    await cancelBtn.trigger('click')
    await flushPromises()
    expect(mocks.cancelRoll).toHaveBeenCalled()
    expect(wrapper.emitted('refresh')).toHaveLength(1)

    await wrapper.setProps({ readonly: true })
    const rollFooterBtn = wrapper.findAll('button').find(b => b.text().includes(i18n.global.t('rollAction')))!
    expect((rollFooterBtn.element as HTMLButtonElement).disabled).toBe(true)
  })
})
