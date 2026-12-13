import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { i18n } from '../src/i18n'
import PlayVerticalRail from '../src/features/play/shell/PlayVerticalRail.vue'
import PlayTopHud from '../src/features/play/shell/PlayTopHud.vue'
import ActorSummaryCard from '../src/features/play/shell/ActorSummaryCard.vue'

describe('Slice S2 Play shell components', () => {
  it('renders PlayVerticalRail with mirror toggle, GM badge and existing testids', async () => {
    const wrapper = mount(PlayVerticalRail, {
      props: {
        dockSide: 'left',
        characterOpen: true,
        partyOpen: false,
        gmOpen: false,
        sceneOpen: false,
        isGm: true,
        gmPendingCount: 3,
        characterLabel: '角色',
        partyLabel: '队伍',
        sceneLabel: '场景',
        gmLabel: '主持',
        showCollapse: true,
        anyPanelOpen: true,
        showWorkspaceNav: true,
      },
      global: { plugins: [i18n] },
    })

    expect(wrapper.find('[data-testid="play-character-toggle"]').classes()).toContain('is-active')
    expect(wrapper.find('[data-testid="play-gm-toggle"]').text()).toContain('3')

    await wrapper.find('[data-testid="play-party-toggle"]').trigger('click')
    expect(wrapper.emitted('toggleParty')).toHaveLength(1)

    await wrapper.find('[data-testid="play-rail-nav-characters"]').trigger('click')
    await wrapper.find('[data-testid="play-rail-nav-content"]').trigger('click')
    await wrapper.find('[data-testid="play-rail-nav-management"]').trigger('click')
    expect(wrapper.emitted('navigateWorkspace')).toEqual([['characters'], ['content'], ['management']])

    await wrapper.find('[data-testid="play-dock-mirror-toggle"]').trigger('click')
    expect(wrapper.emitted('toggleDockSide')).toHaveLength(1)

    await wrapper.setProps({ showWorkspaceNav: false })
    expect(wrapper.find('[data-testid="play-rail-nav-characters"]').exists()).toBe(false)
  })

  it('renders PlayTopHud with projected multi-ruleset turn strip', async () => {
    const wrapper = mount(PlayTopHud, {
      props: {
        detail: {
          game_key: 'web|coc|bot',
          world_name: '阿卡姆迷雾',
          round_number: 2,
          table_surface: {
            turn_strip: [
              { id: 'u1', name: '沈砚', kind: 'player', state: 'active', is_self: true },
              { id: 'u2', name: '林医生', kind: 'player', state: 'submitted', is_self: false },
            ],
            actor_summaries: {},
          },
        },
        players: [],
        actorId: 'u1',
        isPlayer: false,
        isGm: true,
        loading: false,
        roleLabel: 'KP',
        tableMode: '多人',
        pendingEconomyCount: 0,
        hasPendingPay: false,
        cinemaMode: false,
        cinemaLabel: '影院',
        cinemaToggleTitle: '切换影院',
      },
      global: { plugins: [i18n], stubs: { PortraitImage: true } },
    })

    expect(wrapper.find('.df-play-hud__title').text()).toBe('阿卡姆迷雾')
    expect(wrapper.find('[data-testid="header-locale-picker"]').exists()).toBe(true)
    const actors = wrapper.findAll('.df-play-hud__actor')
    expect(actors).toHaveLength(2)
    expect(actors[0].classes()).toContain('is-active')
    expect(actors[1].classes()).toContain('is-submitted')

    await wrapper.setProps({ isPlayer: true })
    expect(wrapper.find('[data-testid="header-locale-picker"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="play-theme-toggle"]').exists()).toBe(true)
    expect(wrapper.find('.theme-toggle').exists()).toBe(false)
  })

  it('renders ActorSummaryCard with 3 ruleset-agnostic recessed tiles and resource chips', () => {
    const wrapper = mount(ActorSummaryCard, {
      props: {
        player: { user_id: 'u1', character_name: '沈砚', character_sheet: {} },
        summary: {
          subtitle: '古董修复师 · 1920s',
          level: 2,
          primary_vital: { key: 'hp', label: '生命', current: 11, max: 13, tone: 'hp' },
          summary_stats: [
            { key: 'sanity', label: '理智', value: '58/65' },
            { key: 'luck', label: '幸运', value: '50' },
            { key: 'int', label: '智力', value: '70' },
          ],
          resource_chips: [{ key: 'mp', label: '魔法', current: 10, max: 12 }],
        },
        isSelf: true,
      },
      global: { stubs: { PortraitImage: true } },
    })

    expect(wrapper.findAll('.df-actor-card__tile')).toHaveLength(3)
    expect(wrapper.text()).toContain('58/65')
    expect(wrapper.text()).toContain('魔法 10/12')
  })
})
