import { computed, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import { i18n } from '@/lib/i18n'
import type { GameDetail, LogEntry, PlayerSeat } from '@/api/types'
import { resolvePlayIdentity } from '../playViewerIdentity'
import { buildFullDossierModel } from '../fullDossierModel'
import { usePlayGameLoader } from '../usePlayGameLoader'

const mocks = vi.hoisted(() => ({
  updateCharacter: vi.fn(),
  updateCharacterProfile: vi.fn(),
  sheetProposals: vi.fn(),
  gmAdjustCharacter: vi.fn(),
  tableSpeech: vi.fn(),
  tableTalk: vi.fn(),
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
}))

vi.mock('@/api/endpoints', () => ({
  gamesApi: {
    updateCharacter: mocks.updateCharacter,
    updateCharacterProfile: mocks.updateCharacterProfile,
    sheetProposals: mocks.sheetProposals,
    gmAdjustCharacter: mocks.gmAdjustCharacter,
    tableSpeech: mocks.tableSpeech,
    tableTalk: mocks.tableTalk,
  },
  catalogApi: { rules: vi.fn(async () => ({ rules: [] })) },
  systemApi: { honorsState: vi.fn(async () => ({ unlocked: [], equipped_badge_id: '' })) },
}))

vi.mock('@/stores/useToastStore', () => ({
  useToastStore: () => ({
    error: mocks.toastError,
    success: mocks.toastSuccess,
    info: vi.fn(),
    warning: vi.fn(),
    confirm: vi.fn(async () => true),
  }),
}))

import PlaySidebarCharacterTab from '../PlaySidebarCharacterTab.vue'
import PlaySidebarPartyTab from '../PlaySidebarPartyTab.vue'
import PlayCharacterModal from '../PlayCharacterModal.vue'
import CharacterFullDossierModal from '../CharacterFullDossierModal.vue'
import PlayChronicleRoundEntry from '../PlayChronicleRoundEntry.vue'
import CheckRevealCard from '@/features/play/dice/CheckRevealCard.vue'
import PlayPendingBanner from '../PlayPendingBanner.vue'
import PlayTableTalkSection from '../PlayTableTalkSection.vue'
import GmAuthoritativeAdjustPanel from '../GmAuthoritativeAdjustPanel.vue'
import { usePlayActions } from '../usePlayActions'

const modalStub = {
  template: '<div v-if="open" data-testid="modal-stub"><slot /><slot name="footer" /></div>',
  props: ['open', 'title', 'width', 'size'],
  emits: ['close', 'update:open'],
}

describe('Play identity, chronicle, sidebar, character editing, and actions', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    Object.values(mocks).forEach(fn => fn.mockReset())
    mocks.tableSpeech.mockResolvedValue({ utterances: [] })
    mocks.tableTalk.mockResolvedValue({ exchanges: [] })
  })

  it('resolvePlayIdentity keeps local GM authority when viewing a teammate and locks non-GM actorId', () => {
    const gmIdentity = resolvePlayIdentity({
      game: { game_key: 'g1', gm_uid: 'gm1', viewer: { kind: 'gm', uid: 'gm1' } } as GameDetail,
      isPreview: false,
      routeUser: '',
      routeShare: '',
      hasAccessToken: false,
      contextUserId: '',
      viewingUserId: 'ally2',
    })
    expect(gmIdentity.isGm).toBe(true)
    expect(gmIdentity.authenticatedActorId).toBe('gm1')
    expect(gmIdentity.effectiveActorId).toBe('ally2')

    const playerIdentity = resolvePlayIdentity({
      game: { game_key: 'g1', gm_uid: 'gm1', viewer: { kind: 'seat', uid: 'p1' } } as GameDetail,
      isPreview: false,
      routeUser: 'p1',
      routeShare: '1',
      hasAccessToken: false,
      contextUserId: 'p1',
      viewingUserId: 'p2',
    })
    expect(playerIdentity.isGm).toBe(false)
    expect(playerIdentity.authenticatedActorId).toBe('p1')
    expect(playerIdentity.effectiveActorId).toBe('p1')

    const previewIdentity = resolvePlayIdentity({
      game: { game_key: 'g1', gm_uid: 'gm1', viewer: { kind: 'gm', uid: 'gm1' } } as GameDetail,
      isPreview: true,
      routeUser: 'p1',
      routeShare: '1',
      hasAccessToken: true,
      contextUserId: 'p1',
      viewingUserId: 'p1',
    })
    expect(previewIdentity.isGm).toBe(false)
  })

  it('PlaySidebarCharacterTab parses dict quests/relations and decision round_number/description', () => {
    const game = {
      game_key: 'g1',
      plot_tracker: {
        quests: { q1: { quest_id: 'q1', title: 'Find the Key', status: 'active' } },
        relations: { r1: { npc_name: 'Captain Vale', tier: 'friendly' } },
        decisions: [{ round_number: 4, description: 'Spared the informant' }],
      },
    } as unknown as GameDetail
    const players: PlayerSeat[] = [
      { user_id: 'p1', character_name: 'Alice', character_sheet: {} },
      { user_id: 'p2', character_name: 'Bob', character_sheet: {} },
    ]
    const wrapper = mount(PlaySidebarCharacterTab, {
      props: {
        game,
        players,
        privateMessages: [],
        activeUserId: 'p1',
        viewingUserId: 'p2',
        isGm: false,
        selectedSeatIndex: 1,
        openAccordion: { quests: true },
        quickPinText: '',
        skillsExpanded: false,
        inventoryExpanded: false,
      },
      global: { plugins: [createPinia(), i18n], stubs: { HonorBadgePin: true } },
    })
    expect(wrapper.text()).toContain('Find the Key')
    expect(wrapper.text()).toContain('Captain Vale')
    expect(wrapper.text()).toContain('friendly')
    expect(wrapper.text()).toContain('R4')
    expect(wrapper.text()).toContain('Spared the informant')
    // Non-GM viewing teammate Bob must NOT see edit button on CharacterDossierCard
    expect(wrapper.find(`button[title="${i18n.global.t('editCharacterSheet')}"]`).exists()).toBe(false)
  })

  it('PlaySidebarPartyTab shows away, acted, and waiting badges from multiplayer state', () => {
    const game = {
      game_key: 'g1',
      gm_uid: 'p1',
      multiplayer: {
        away_players: [{ user_id: 'p3', character_name: 'Cara' }],
        submitted_actions: [{ user_id: 'p1', character_name: 'Alice', text: 'Inspect door' }],
        waiting_players: [{ user_id: 'p2', character_name: 'Bob' }],
      },
    } as unknown as GameDetail
    const players: PlayerSeat[] = [
      { user_id: 'p1', character_name: 'Alice' },
      { user_id: 'p2', character_name: 'Bob' },
      { user_id: 'p3', character_name: 'Cara' },
    ]
    const wrapper = mount(PlaySidebarPartyTab, {
      props: {
        game,
        players,
        privateMessages: [],
        gameKey: 'g1',
        partySplitOpposite: false,
        activeUserId: 'p1',
        isGm: true,
      },
      global: { plugins: [createPinia(), i18n], stubs: { TableClocksAndClues: true } },
    })
    expect(wrapper.text()).toContain(i18n.global.t('away'))
    expect(wrapper.find('[data-testid="party-member-acted"]').text()).toBe(i18n.global.t('acted'))
    expect(wrapper.find('[data-testid="party-member-waiting"]').text()).toBe(i18n.global.t('waitingAction'))
  })

  it('PlayCharacterModal preserves skill id/improvable for GM, restricts non-GM payload, and filters proposals', async () => {
    mocks.updateCharacter.mockResolvedValue({ ok: true })
    mocks.sheetProposals.mockResolvedValue({
      proposals: [
        { id: 'pr1', user_id: 'p1', status: 'pending', summary: 'Pending for p1' },
        { id: 'pr2', user_id: 'p1', status: 'approved', summary: 'Already approved' },
        { id: 'pr3', user_id: 'p2', status: 'pending', summary: 'Other player' },
      ],
    })
    const player: PlayerSeat = {
      user_id: 'p1',
      character_name: 'Alice',
      character_sheet: {
        race: 'Human',
        class: 'Investigator',
        level: 2,
        hp: 12,
        max_hp: 14,
        background: 'Former journalist',
        attributes: { str: 50 },
        skills: [{ id: 'sk_spot', name: 'Spot Hidden', value: 60, improvable: true }],
      },
    }

    // Non-GM save: must NOT submit class/level/hp/max_hp/attributes/skills
    const playerModal = mount(PlayCharacterModal, {
      props: { open: false, gameKey: 'g1', player, isGm: false },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub, VoicePicker: true } },
    })
    await playerModal.setProps({ open: true })
    await flushPromises()
    expect(playerModal.text()).toContain('Pending for p1')
    expect(playerModal.text()).not.toContain('Already approved')
    expect(playerModal.text()).not.toContain('Other player')

    const saveBtn = playerModal.findAll('button').find(b => b.text().includes(i18n.global.t('saveAction')))!
    await saveBtn.trigger('click')
    await flushPromises()
    const nonGmPayload = mocks.updateCharacter.mock.calls[0]![2] as Record<string, unknown>
    expect(nonGmPayload).not.toHaveProperty('class')
    expect(nonGmPayload).not.toHaveProperty('skills')
    expect(nonGmPayload).not.toHaveProperty('hp')
    expect(nonGmPayload).toHaveProperty('character_name', 'Alice')

    // GM save: preserves id and improvable on skills
    mocks.updateCharacter.mockClear()
    const gmModal = mount(PlayCharacterModal, {
      props: { open: false, gameKey: 'g1', player, isGm: true },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub, VoicePicker: true } },
    })
    await gmModal.setProps({ open: true })
    await flushPromises()
    await gmModal.findAll('button').find(b => b.text().includes(i18n.global.t('saveAction')))!.trigger('click')
    await flushPromises()
    const gmPayload = mocks.updateCharacter.mock.calls[0]![2] as { skills?: Array<Record<string, unknown>> }
    expect(gmPayload.skills?.[0]).toMatchObject({ id: 'sk_spot', name: 'Spot Hidden', value: 60, improvable: true })
  })

  it('fullDossierModel reads sheet.profile fallback and CharacterFullDossierModal hides rest tab for non-GM teammate', () => {
    const classicPlayer: PlayerSeat = {
      user_id: 'p2',
      character_name: 'Bob',
      character_sheet: {
        profile: { pronouns: 'he/him', appearance: 'Tall coat', personality: 'Calm', ideals: 'Justice' },
      },
    }
    const model = buildFullDossierModel(classicPlayer, { game_key: 'g1' } as GameDetail, k => k)
    expect(model.profile.pronouns).toBe('he/him')
    expect(model.profile.appearance).toBe('Tall coat')
    expect(model.profile.ideals).toBe('Justice')

    const authTeammate: PlayerSeat = {
      user_id: 'p2',
      character_name: 'Bob',
      character_sheet: { ruleset_character: { resources: { hp: 10, max_hp: 10 } } },
    }
    const wrapper = mount(CharacterFullDossierModal, {
      props: {
        open: true,
        gameKey: 'g1',
        game: { game_key: 'g1' } as GameDetail,
        player: authTeammate,
        activeUserId: 'p1',
        isGm: false,
      },
      global: { plugins: [createPinia(), i18n], stubs: { DfModal: modalStub, RestAndAdvancementPanel: true, HonorBadgePin: true } },
    })
    expect(wrapper.text()).not.toContain(i18n.global.t('dossierTabRest'))
    expect(wrapper.text()).not.toContain(i18n.global.t('editCharacterSheet'))
  })

  it('PlayChronicleRoundEntry gates pin/fact/swipe to GM, caps header reroll at 5, and renders story_recaps', () => {
    const entry: LogEntry = {
      round: 2,
      gm_response: 'Mist gathers.',
      swipes: ['A', 'B', 'C', 'D', 'E'],
      current_swipe: 1,
      story_recaps: [{ id: 'rc1', text: 'Previously in Mistvale', from_round: 1, to_round: 2 }],
    }
    const baseProps = {
      entry,
      round: 2,
      isLast: true,
      gmTitle: 'GM',
      guidedPresets: [],
      isFreshTyping: false,
      freshRevealRound: null,
      activeGmBody: (e: LogEntry) => String(e.gm_response || ''),
      isCheckAnimated: () => false,
      flushFreshRound: () => {},
      openClickedImage: () => false,
      guidedRound: null,
      guidanceText: '',
      tempOffset: 0,
      editingRound: null,
      editingText: '',
    }
    const playerEntry = mount(PlayChronicleRoundEntry, {
      props: { ...baseProps, isGm: false },
      global: { plugins: [createPinia(), i18n], stubs: { HonorBadgePin: true } },
    })
    expect(playerEntry.find(`button[title="${i18n.global.t('pinToMemory')}"]`).exists()).toBe(false)
    expect(playerEntry.find(`button[title="${i18n.global.t('recordFact')}"]`).exists()).toBe(false)
    expect(playerEntry.find(`button[aria-label="${i18n.global.t('chronicleBranchPrevious')}"]`).exists()).toBe(false)
    expect(playerEntry.get('[data-testid="round-story-recaps"]').text()).toContain('Previously in Mistvale')

    const gmEntry = mount(PlayChronicleRoundEntry, {
      props: { ...baseProps, isGm: true },
      global: { plugins: [createPinia(), i18n], stubs: { HonorBadgePin: true } },
    })
    expect(gmEntry.find(`button[title="${i18n.global.t('pinToMemory')}"]`).exists()).toBe(true)
    expect(gmEntry.find(`button[aria-label="${i18n.global.t('chronicleBranchPrevious')}"]`).exists()).toBe(true)
    // Already at 5 swipes -> header reroll hidden
    expect(gmEntry.find(`button[title="${i18n.global.t('reroll')}"]`).exists()).toBe(false)
  })

  it('CheckRevealCard & PlayPendingBanner enforce pushPerms, non-empty drafts, and readonly gating', () => {
    // GM inspecting another player's pending push check must NOT see request/decline buttons
    const gmCard = mount(CheckRevealCard, {
      props: {
        gameKey: 'g1',
        actorId: 'gm1',
        isGm: true,
        check: { check_id: 'c1', actor_uid: 'p2', roll: 88, threshold: 50, push: { status: 'pending' } },
      },
      global: { plugins: [createPinia(), i18n], stubs: { HonorBadgePin: true } },
    })
    expect(gmCard.findAll('button').some(b => b.text().includes(i18n.global.t('pushRequestBtn')))).toBe(false)

    // Owner on pending check sees Request button disabled while draft is empty
    const ownerCard = mount(CheckRevealCard, {
      props: {
        gameKey: 'g1',
        actorId: 'p2',
        isGm: false,
        check: { check_id: 'c1', actor_uid: 'p2', roll: 88, threshold: 50, push: { status: 'pending' } },
      },
      global: { plugins: [createPinia(), i18n], stubs: { HonorBadgePin: true } },
    })
    const reqBtn = ownerCard.findAll('button').find(b => b.text().includes(i18n.global.t('pushRequestBtn')))!
    expect((reqBtn.element as HTMLButtonElement).disabled).toBe(true)

    // Readonly PlayPendingBanner hides actionable luck/push buttons
    const readonlyBanner = mount(PlayPendingBanner, {
      props: {
        gameKey: 'g1',
        actorId: 'p2',
        isGm: false,
        readonly: true,
        game: {
          game_key: 'g1',
          pending_luck_decisions: [{ check_id: 'c2', actor_uid: 'p2', skill: 'Spot' }],
          pending_push_decisions: [{ check_id: 'c1', actor_uid: 'p2', skill: 'Spot', push: { status: 'pending' } }],
        } as never,
      },
      global: { plugins: [createPinia(), i18n], stubs: { HonorBadgePin: true } },
    })
    expect(readonlyBanner.findAll('button').some(b => b.text().includes(i18n.global.t('spendLuck')))).toBe(false)
    expect(readonlyBanner.findAll('button').some(b => b.text().includes(i18n.global.t('pushRequestBtn')))).toBe(false)
  })

  it('usePlayActions runGmAction surfaces ok:false and swipe narration:null errors', async () => {
    const loadGame = vi.fn(async () => {})
    const actions = usePlayActions({
      gameKey: ref('g1'),
      activeRoundNumber: computed(() => 2),
      players: ref([]),
      activeUserId: ref('gm1'),
      viewerQuery: computed(() => ({})),
      submitting: ref(false),
      optimisticAction: ref(null),
      isGm: computed(() => true),
      rulesetBusy: computed(() => false),
      clearLiveNarration: vi.fn(),
      loadGame,
      submitRulesetIntent: vi.fn(async () => {}),
    })

    await actions.runGmAction(async () => ({ ok: false, error: 'Cannot reroll now' }), 'saved')
    expect(mocks.toastError).toHaveBeenCalledWith('Cannot reroll now')
    expect(mocks.toastSuccess).not.toHaveBeenCalled()
    expect(loadGame).not.toHaveBeenCalled()

    mocks.toastError.mockClear()
    await actions.runGmAction(async () => ({ ok: true, narration: null }))
    expect(mocks.toastError).toHaveBeenCalled()
    expect(loadGame).not.toHaveBeenCalled()
  })

  it('usePlayGameLoader loads older log pages beyond 50 rounds and preserves them on refresh', async () => {
    const gameLog = ref<LogEntry[]>([])
    const logTotal = ref(0)
    const logPage = ref(1)
    const loadingOlderLog = ref(false)
    const logApi = vi.fn(async (_gk: string, page?: number) => {
      if (page === 2) {
        return { log: [{ round: 1, gm_response: 'R1' }, { round: 2, gm_response: 'R2' }], total: 4 }
      }
      return { log: [{ round: 3, gm_response: 'R3' }, { round: 4, gm_response: 'R4' }], total: 4 }
    })

    const viewingSeat = ref('')
    const loader = usePlayGameLoader({
      gameKey: computed(() => 'g1'), viewerQuery: computed(() => ({})), routeQuery: computed(() => ({})),
      game: ref(null), rulesList: ref([]), players: ref([]), activeUserId: viewingSeat, contextUserId: ref('p1'), npcs: ref([]), ruleAttrs: ref([]),
      gameLog, logTotal, logPage, loadingOlderLog,
      checkReveals: ref({}), logDiceRevealMode: ref(''), privateMessages: ref([]), sceneBackdropUrl: ref(''),
      roundImages: ref({}), adventureChoice: ref(null), loading: ref(false), loadError: ref(''),
      submitting: ref(false), optimisticAction: ref(null), isPreview: ref(false), delegate: ref(false),
      activeTab: ref('character'), sidebarOpen: ref(true), mobileDrawerOpen: ref(false),
      tableTalkVersion: ref(0), unreadTableTalk: ref(0), roomPasswordMode: ref('verify'), roomPasswordOpen: ref(false),
      clearLiveNarration: vi.fn(), loadGameplay: async () => {}, notifyError: vi.fn(),
      api: {
        detail: async () => ({ game_key: 'g1', gm_uid: 'p1', viewer: { kind: 'gm', uid: 'p1' }, round_number: 5, state: 'active_action' } as GameDetail),
        characters: async () => ({
          players: [{ user_id: 'p1', character_name: 'Alice' }, { user_id: 'p2', character_name: 'Bob' }],
          npcs: [],
        }),
        log: logApi,
        privateLog: async () => ({ messages: [] }),
        playerContext: async () => ({ preview: false, user_id: 'p1' }),
        rules: async () => ({ rules: [] }),
        claimGm: async () => ({ ok: true }),
        adventure: async () => ({}),
      },
    })

    await loader.loadGame()
    expect(gameLog.value.map(e => e.round)).toEqual([3, 4])
    expect(logTotal.value).toBe(4)

    await loader.loadOlderLog()
    expect(logApi).toHaveBeenCalledWith('g1', 2, 50)
    expect(gameLog.value.map(e => e.round)).toEqual([1, 2, 3, 4])

    // Subsequent log refresh preserves already-loaded older pages even when a new round shifts page 1
    logApi.mockImplementationOnce(async () => ({
      log: [{ round: 4, gm_response: 'r4' }, { round: 5, gm_response: 'r5' }],
      total: 5,
    }))
    await loader.loadGame(['log'])
    expect(gameLog.value.map(e => e.round)).toEqual([1, 2, 3, 4, 5])

    // Selecting a teammate seat is preserved across subsequent players refreshes
    expect(viewingSeat.value).toBe('p1')
    viewingSeat.value = 'p2'
    await loader.loadGame(['players'])
    expect(viewingSeat.value).toBe('p2')
  })

  it('PlayTableTalkSection distinguishes GM sender and GmAuthoritativeAdjustPanel guards bumpHp & syncs coins_gp', async () => {
    const talkWrapper = mount(PlayTableTalkSection, {
      props: {
        gameKey: 'g1', players: [{ user_id: 'p1', character_name: 'Alice' }], gmTitle: 'KP', isGm: true, activeUserId: 'gm1',
        privateMessages: [{ source: 'gm', user_id: 'p1', character_name: 'Alice', text: 'You notice a hidden latch.' }],
      },
      global: { plugins: [createPinia(), i18n], stubs: { HonorBadgePin: true } },
    })
    await talkWrapper.findAll('button').find(b => b.text().includes(i18n.global.t('privateNotesTitle')))!.trigger('click')
    expect(talkWrapper.text()).toContain('KP → Alice')

    const makeSheet = (coins: number, str: number) => ({
      user_id: 'p1', character_name: 'Alice',
      character_sheet: { ruleset_character: { resources: { hp: 10, max_hp: 20, temp_hp: 0 }, equipment: { coins_gp: coins }, abilities: { str, dex: 12, con: 10, int: 10, wis: 10, cha: 10 } } },
    }) as PlayerSeat
    const adjWrapper = mount(GmAuthoritativeAdjustPanel, {
      props: { gameKey: 'g1', player: makeSheet(15, 14) },
      global: { plugins: [createPinia(), i18n], stubs: { HonorBadgePin: true } },
    })
    await adjWrapper.get('#gm-adjust-hp').setValue('')
    await adjWrapper.findAll('button').find(b => b.text() === '+5')!.trigger('click')
    expect((adjWrapper.get('#gm-adjust-hp').element as HTMLInputElement).value).toBe('5')

    await adjWrapper.setProps({ player: makeSheet(99, 18) })
    await flushPromises()
    expect((adjWrapper.get('#gm-adjust-gold').element as HTMLInputElement).value).toBe('99')
    expect((adjWrapper.get('#gm-adjust-ability-str').element as HTMLInputElement).value).toBe('18')
  })
})
