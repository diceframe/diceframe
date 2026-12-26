import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '@/i18n'
import { usePeerSessionStore } from '@/peer/store/peerSession'

const mocks = vi.hoisted(() => ({
  detail: vi.fn(async () => ({ gm_uid: 'gm-1', world_name: 'Test Table', max_players: 4 })),
  characters: vi.fn(async () => ({ players: [{ user_id: 'gm-1', character_name: 'GM' }] })),
  claimGm: vi.fn(async () => ({ ok: true })),
  setMode: vi.fn(async () => ({ ok: true })),
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
  toastInfo: vi.fn(),
  toastConfirm: vi.fn(async () => true),
}))

vi.mock('@/api/endpoints', () => ({
  gamesApi: {
    detail: mocks.detail,
    characters: mocks.characters,
    claimGm: mocks.claimGm,
    setMode: mocks.setMode,
  },
}))

vi.mock('@/api/client', () => ({
  api: vi.fn(async () => ({ ok: true })),
  apiBlob: vi.fn(),
  errorMessage: (err: unknown) => (err instanceof Error ? err.message : String(err)),
}))

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({
    success: mocks.toastSuccess,
    error: mocks.toastError,
    info: mocks.toastInfo,
    confirm: mocks.toastConfirm,
  }),
}))

import DirectConnectPanel from '../DirectConnectPanel.vue'

describe('DirectConnectPanel resilience flows', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'zh-CN'
    vi.clearAllMocks()
    mocks.toastConfirm.mockResolvedValue(true)
  })

  it('allows rotating relays on a reopened modal even when privacyAccepted starts false, and confirms if guests are connected', async () => {
    const store = usePeerSessionStore()
    store.isHost = true
    store.gameKey = 'g-1'
    store.mode = 'hubless'
    store.state = 'waiting'
    store.activeRelays = ['wss://old-1.example/', 'wss://old-2.example/']
    store.relaySelectionMode = 'auto'
    store.hublessInvites = [{
      peerId: 'p_1234567890',
      seatProof: 'proof',
      inviteCode: 'DFD1-test',
      actorName: 'Player 1',
      expiresAt: new Date(Date.now() + 60_000).toISOString(),
    }]
    store.peerStates = { p_1234567890: 'connected' }

    const startSpy = vi.spyOn(store, 'startHublessHost').mockResolvedValue([])
    const wrapper = mount(DirectConnectPanel, {
      props: { gameKey: 'g-1', gameTitle: 'Test Table' },
      global: { plugins: [i18n] },
    })
    await flushPromises()

    // First click cancelled by host in confirm dialog -> must NOT disconnect connected peer
    mocks.toastConfirm.mockResolvedValueOnce(false)
    await wrapper.get('[data-testid="direct-connect-rotate-relays"]').trigger('click')
    await flushPromises()
    expect(mocks.toastConfirm).toHaveBeenCalledTimes(1)
    expect(startSpy).not.toHaveBeenCalled()

    // Second click confirmed -> rotates passing old relays in excludeRelays even though privacyAccepted started false
    mocks.toastConfirm.mockResolvedValueOnce(true)
    await wrapper.get('[data-testid="direct-connect-rotate-relays"]').trigger('click')
    await flushPromises()
    expect(startSpy).toHaveBeenCalledTimes(1)
    expect(startSpy.mock.calls[0]![0].excludeRelays).toEqual(['wss://old-1.example/', 'wss://old-2.example/'])
    expect(startSpy.mock.calls[0]![0].stunUrls).toHaveLength(4)
    wrapper.unmount()
  })

  it('reuses custom network settings when regenerating after the panel remounts', async () => {
    const store = usePeerSessionStore()
    const settings = {
      relayUrls: ['wss://own.example/'],
      stunUrls: ['stun:own.example:3478'],
      iceServers: [{ urls: 'turn:own.example:3478', username: 'test', credential: 'test-secret' }],
      experimentalScale: true,
    }
    await store.startHublessHost({
      gameKey: 'g-1',
      targets: [{ actorName: 'Player' }],
      ...settings,
      roomFactory: async () => ({
        makeAction: () => ({
          send: vi.fn(), onMessage: () => () => undefined, onReceive: () => () => undefined,
          onReceiveProgress: () => () => undefined,
        }),
        onPeerJoin: () => () => undefined,
        onPeerLeave: () => () => undefined,
        leave: vi.fn(),
      }),
      localApi: async () => ({}),
    })
    const start = vi.spyOn(store, 'startHublessHost').mockResolvedValue([])
    const wrapper = mount(DirectConnectPanel, { props: { gameKey: 'g-1' }, global: { plugins: [i18n] } })
    try {
      await flushPromises()
      await wrapper.get('[data-testid="direct-connect-rotate-relays"]').trigger('click')
      await flushPromises()
      expect(start).toHaveBeenLastCalledWith(expect.objectContaining(settings))
      await wrapper.get('[data-testid="direct-connect-custom-relays"]').setValue('wss://new.example/')
      await wrapper.get('[data-testid="direct-connect-rotate-relays"]').trigger('click')
      await flushPromises()
      expect(start).toHaveBeenLastCalledWith(expect.objectContaining({ ...settings, relayUrls: ['wss://new.example/'] }))
      expect(JSON.stringify(store.peekPersistedSession())).not.toContain('test-secret')
    } finally {
      wrapper.unmount()
      store.reset()
    }
  })

  it('keeps manual fallback free of public STUN unless the host opts in', async () => {
    const store = usePeerSessionStore()
    store.mode = 'hubless'
    store.state = 'error'
    store.stateDetail = 'relay-failed'
    const manual = vi.spyOn(store, 'createManualHostOffer')
      .mockResolvedValue({ peerId: 'p', offerCode: 'code', expiresAt: new Date().toISOString() })
    const wrapper = mount(DirectConnectPanel, { props: { gameKey: 'g-1' }, global: { plugins: [i18n] } })
    try {
      await flushPromises()
      await wrapper.get('[data-testid="direct-connect-fallback-manual-btn"]').trigger('click')
      await wrapper.get('[data-testid="direct-connect-manual-offer-btn"]').trigger('click')
      await flushPromises()
      expect(manual).toHaveBeenLastCalledWith(expect.objectContaining({ stunUrls: [], iceServers: undefined }))

      await wrapper.get('[data-testid="direct-connect-manual-use-ice"]').trigger('click')
      await wrapper.get('[data-testid="direct-connect-manual-offer-btn"]').trigger('click')
      await flushPromises()
      expect(manual.mock.calls[1]?.[0].stunUrls).toHaveLength(4)
    } finally {
      wrapper.unmount()
      store.reset()
    }
  })

  it('surfaces async relay-failed errors and opens manual pairing on 1-click fallback', async () => {
    const store = usePeerSessionStore()
    store.mode = 'hubless'
    store.gameKey = 'g-1'
    store.state = 'error'
    store.stateDetail = 'relay-failed'
    store.lastRelays = ['wss://failed-1.example/']

    const wrapper = mount(DirectConnectPanel, {
      props: { gameKey: 'g-1', gameTitle: 'Test Table' },
      global: { plugins: [i18n] },
    })
    await flushPromises()

    const errBox = wrapper.get('[data-testid="direct-connect-error"]')
    expect(errBox.text()).toContain(i18n.global.t('directConnectAllRelaysUnreachable'))

    const manualDetails = wrapper.get('[data-testid="direct-connect-manual-section"]')
    expect((manualDetails.element as HTMLDetailsElement).open).toBe(false)

    await wrapper.get('[data-testid="direct-connect-fallback-manual-btn"]').trigger('click')
    await flushPromises()
    expect((manualDetails.element as HTMLDetailsElement).open).toBe(true)
    wrapper.unmount()
  })

  it('shows a localized HTTPS hint instead of raw generateKey TypeError on insecure origins', async () => {
    const store = usePeerSessionStore()
    store.mode = 'hubless'
    store.gameKey = 'g-1'
    store.state = 'error'
    store.stateDetail = 'hubless_insecure_context'

    const wrapper = mount(DirectConnectPanel, {
      props: { gameKey: 'g-1', gameTitle: 'Test Table' },
      global: { plugins: [i18n] },
    })
    try {
      await flushPromises()
      const errBox = wrapper.get('[data-testid="direct-connect-error"]')
      expect(errBox.text()).toContain(i18n.global.t('directConnectRequiresHttps'))
    } finally {
      wrapper.unmount()
      store.reset()
    }
  })

  it('shows a friendly message for stale answer / raw WebRTC negotiation failures instead of browser internals', async () => {
    const store = usePeerSessionStore()
    store.mode = 'hubless'
    store.gameKey = 'g-1'
    store.state = 'error'
    store.stateDetail = 'webrtc_answer_stale'

    const wrapper = mount(DirectConnectPanel, {
      props: { gameKey: 'g-1', gameTitle: 'Test Table' },
      global: { plugins: [i18n] },
    })
    try {
      await flushPromises()
      expect(wrapper.get('[data-testid="direct-connect-error"]').text()).toContain(i18n.global.t('directConnectAnswerOutdated'))
      store.stateDetail = "Failed to execute 'setRemoteDescription' on 'RTCPeerConnection': Failed to set remote answer sdp: Called in wrong state: stable"
      await flushPromises()
      const errText = wrapper.get('[data-testid="direct-connect-error"]').text()
      expect(errText).toContain(i18n.global.t('directConnectNegotiationFailed'))
      expect(errText).not.toContain('RTCPeerConnection')
      expect(errText).not.toContain('Called in wrong state')
    } finally {
      wrapper.unmount()
      store.reset()
    }
  })

  it('cancels pending host relay preparation when gameKey changes', async () => {
    const store = usePeerSessionStore()
    const cancelSpy = vi.spyOn(store, 'cancelHublessHostPreparation')
    const wrapper = mount(DirectConnectPanel, {
      props: { gameKey: 'g-1', gameTitle: 'Table 1' },
      global: { plugins: [i18n] },
    })
    try {
      await flushPromises()
      await wrapper.setProps({ gameKey: 'g-2' })
      await flushPromises()
      expect(cancelSpy).toHaveBeenCalledTimes(1)
    } finally {
      wrapper.unmount()
    }
  })
})
