import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { i18n } from '@/i18n'
import HeaderLocalePicker from '@/components/navigation/HeaderLocalePicker.vue'
import HeaderTableSwitcher from '@/components/navigation/HeaderTableSwitcher.vue'
import ContentPageHeader from '@/components/content/ContentPageHeader.vue'
import CheckRevealCard from '@/components/play/CheckRevealCard.vue'
import PlayComposerTools from '@/features/play/surface/PlayComposerTools.vue'
import KpQuestionDialog from '@/components/play/KpQuestionDialog.vue'
import TableTalkFeed from '@/components/play/TableTalkFeed.vue'
import { rememberCurrentGame } from '@/stores/gameContext'
import type { GameDetail } from '@/api/types'

const apiMock = vi.fn()

vi.mock('@/api/client', () => ({
  api: (...args: unknown[]) => apiMock(...args),
}))

function baseDetail(overrides: Partial<GameDetail> = {}): GameDetail {
  return {
    game_key: 'web|room-1|bot',
    world_name: '迷雾镇',
    group_name: 'Room 1',
    state: 'waiting_action',
    round_number: 1,
    player_count: 1,
    scene: 'Rainy street',
    gm_title: 'GM',
    ...overrides,
  }
}

describe('PR-2 shell and play UX polish', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    i18n.global.locale.value = 'zh-CN'
  })

  it('renders HeaderLocalePicker with short code instead of truncated label', async () => {
    const wrapper = mount(HeaderLocalePicker, { global: { plugins: [i18n] } })
    expect(wrapper.get('[data-testid="header-locale-picker"]').text()).toContain('中')
    i18n.global.locale.value = 'en'
    await flushPromises()
    expect(wrapper.get('[data-testid="header-locale-picker"]').text()).toContain('EN')
    i18n.global.locale.value = 'ja'
    await flushPromises()
    expect(wrapper.get('[data-testid="header-locale-picker"]').text()).toContain('日')
  })

  it('shows real world name in HeaderTableSwitcher instead of sliced game key', async () => {
    rememberCurrentGame('web|ai_world_12345|bot', '幽暗森林')
    apiMock.mockResolvedValueOnce({
      games: [
        { game_key: 'web|ai_world_12345|bot', world_name: '幽暗森林', state: 'waiting_action', round_number: 2, player_count: 1, scene: '', group_name: '' },
      ],
    })
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'overview', component: { template: '<div />' } },
        { path: '/play', name: 'play', component: { template: '<div />' } },
      ],
    })
    await router.push('/play?game=web%7Cai_world_12345%7Cbot')
    await router.isReady()

    const wrapper = mount(HeaderTableSwitcher, {
      global: { plugins: [i18n, router] },
    })
    await flushPromises()
    const btn = wrapper.get('[data-testid="header-table-switcher"]')
    expect(btn.text()).toContain('幽暗森林')
    expect(btn.text()).not.toContain('web|ai_w')
  })

  it('updates ContentPageHeader kicker reactively when switching locale to/from en', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = mount(ContentPageHeader, {
      props: { kicker: 'LORE', title: '世界资料', compact: true },
      global: { plugins: [i18n] },
    })
    expect(wrapper.find('.content-page-heading-kicker').exists()).toBe(true)

    i18n.global.locale.value = 'en'
    await flushPromises()
    expect(wrapper.find('.content-page-heading-kicker').exists()).toBe(false)

    i18n.global.locale.value = 'zh-CN'
    await flushPromises()
    expect(wrapper.find('.content-page-heading-kicker').exists()).toBe(true)
  })

  it('displays final total in CheckRevealCard die badge, NAT 20 badge, and moves tray toggle into footer', () => {
    const wrapper = mount(CheckRevealCard, {
      props: {
        check: {
          character: '冒险者',
          skill: '智力',
          dice: 'd20',
          roll: 20,
          modifier: 3,
          total: 23,
          dc: 15,
          is_critical: true,
          label: '智力检定',
        },
      },
      global: { plugins: [i18n] },
    })

    expect(wrapper.get('.check-die > span').text()).toBe('23')
    expect(wrapper.get('.check-die-nat').text()).toContain('NAT 20')
    expect(wrapper.find('.check-reveal-footer .tray-toggle').exists()).toBe(true)
    expect(wrapper.get('.check-math').text()).toContain('d20=20 + 3 = 23 / DC 15')
  })

  it('adapts Ask GM/DM/KP labels dynamically from ruleset gm_title', () => {
    const cocTools = mount(PlayComposerTools, {
      props: {
        visible: true,
        menuLabel: '工具',
        canFreeRoll: false,
        freeRollLabel: '自由掷骰',
        canAskKp: true,
        detail: baseDetail({ gm_title: 'KP' }),
        gameKey: 'web|coc|bot',
        selfUid: 'u1',
        actorId: 'a1',
        isGm: false,
        hasSequentialActionCapability: false,
        availableActions: [],
        hasCampaignGuidance: false,
        campaignLabel: '战役',
        hasAuthoritativeCombat: false,
        combatLabel: '战斗',
      },
      global: { plugins: [i18n], stubs: { CombatActionsTool: true, SequentialActionComposer: true } },
    })
    expect(cocTools.get('.kp-question-tool-trigger').text()).toContain('问 KP')

    const dndTools = mount(PlayComposerTools, {
      props: {
        ...cocTools.props(),
        detail: baseDetail({ gm_title: 'DM' }),
      },
      global: { plugins: [i18n], stubs: { CombatActionsTool: true, SequentialActionComposer: true } },
    })
    expect(dndTools.get('.kp-question-tool-trigger').text()).toContain('问 DM')

    const fallbackDialog = mount(KpQuestionDialog, {
      props: { gameKey: 'web|generic|bot', gmTitle: '' },
      global: { plugins: [i18n], stubs: { Teleport: true } },
    })
    expect(fallbackDialog.text()).toContain('向 GM 询问')

    const dmFeed = mount(TableTalkFeed, {
      props: {
        gmTitle: 'DM',
        exchanges: [{
          id: '1',
          actor_uid: 'u1',
          actor_name: '战士',
          question: '这里多高？',
          answer: '大约 30 尺。',
          visibility: 'party',
          round: 1,
          created_at: '2026-01-01T00:00:00Z',
        }],
      },
      global: { plugins: [i18n] },
    })
    expect(dmFeed.get('.table-talk-answer strong').text()).toBe('DM')
  })
})
