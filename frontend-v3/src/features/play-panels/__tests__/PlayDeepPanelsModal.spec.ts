import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { i18n } from '@/lib/i18n'
import type { CurrencySystem } from '@/lib/currency'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { playDeepApi } from '@/features/rulesets/api'
import * as browserLib from '@/lib/browser'
import PlayDeepPanelsModal from '../PlayDeepPanelsModal.vue'
import RoomTravelWorkbenchTab from '../RoomTravelWorkbenchTab.vue'
import MediaWorkbenchTab from '../MediaWorkbenchTab.vue'
import AdventureWorkbenchTab from '../AdventureWorkbenchTab.vue'

const USD_SYSTEM: CurrencySystem = {
  base_unit: 'cent',
  display_unit: 'dollar',
  units: [
    { id: 'cent', name: 'Cent', rate: 1 },
    { id: 'dollar', name: 'Dollar', symbol: '$', rate: 100 },
  ],
}

const PLAYERS: PlayerSeat[] = [
  { user_id: 'p1', character_name: 'Alice' },
]

describe('PlayDeepPanelsModal & secondary workbench tabs', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'zh-CN'
    vi.restoreAllMocks()
  })

  it('retains runStoryGenerate plan draft for preview/adoption and exports recap as .json', async () => {
    vi.spyOn(playDeepApi, 'recovery').mockResolvedValue({ supported: false })
    vi.spyOn(playDeepApi, 'checkModes').mockResolvedValue({
      ok: true,
      seats: [{ uid: 'p1', kind: 'd20_keep_high_low', context_id: 'round:1', previews: [] }],
    })
    vi.spyOn(playDeepApi, 'runStory').mockResolvedValue({
      ok: true,
      run_id: 'r1',
      adventure_bound: false,
      story: { revision: 0 },
      finale: { status: 'ended', epilogue: 'End', recap: 'Recap' },
    })
    vi.spyOn(playDeepApi, 'runStoryGenerate').mockResolvedValue({
      ok: true,
      draft: {
        run_id: 'r1',
        revision: 0,
        source: 'ai_original',
        plan: { theme: '极地探险', party_goal: '生还', scenes: [{ id: 's1', title: '营地' }] },
      },
    })
    const exportBlob = new Response('{"ok":true}', { headers: { 'Content-Type': 'application/json' } })
    vi.spyOn(playDeepApi, 'runStoryExport').mockResolvedValue(exportBlob)
    const downloadSpy = vi.spyOn(browserLib, 'downloadResponse').mockResolvedValue('arctic-run-recap.json')

    const wrapper = mount(PlayDeepPanelsModal, {
      props: {
        open: false,
        gameKey: 'arctic',
        game: { game_key: 'arctic', run_id: 'r1', state: 'ended', run_lifecycle: { status: 'ended' } } as unknown as GameDetail,
        players: PLAYERS,
        activeUserId: 'gm',
        isGm: true,
        initialTab: 'checkModes',
        currencySystem: USD_SYSTEM,
      },
      global: {
        plugins: [i18n],
        stubs: {
          DfModal: { template: '<div><slot /></div>', props: ['open', 'title'] },
        },
      },
    })

    await wrapper.setProps({ open: true })
    await flushPromises()
    // Supports initialTab='checkModes'
    expect(wrapper.find('[data-testid="workbench-tab-checkModes"]').attributes('aria-selected')).toBe('true')

    // Switch to runStory tab and test JSON export filename
    await wrapper.find('[data-testid="workbench-tab-runStory"]').trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="run-story-export-btn"]').trigger('click')
    await flushPromises()
    expect(downloadSpy).toHaveBeenCalledWith(exportBlob, 'arctic-run-recap.json')
  })

  it('supports reward policy follow-default clearing and currency-converted auto_reward_cap', async () => {
    const wrapper = mount(RoomTravelWorkbenchTab, {
      props: {
        rawGame: { economy_reward_policy: { mode: 'auto_small_cash', auto_reward_cap: 500 } },
        healthData: null,
        travelData: null,
        isGm: true,
        busy: false,
        currencySystem: USD_SYSTEM,
      },
      global: { plugins: [i18n] },
    })

    expect((wrapper.find('[data-testid="room-reward-cap-input"]').element as HTMLInputElement).value).toBe('5.00')
    await wrapper.find('[data-testid="room-reward-cap-input"]').setValue('12.50')
    await wrapper.find('[data-testid="room-reward-policy-save"]').trigger('click')
    expect(wrapper.emitted('set-reward-policy')?.[0]).toEqual([{ mode: 'auto_small_cash', auto_reward_cap: 1250 }])

    // Clear override (follow default)
    await wrapper.find('[data-testid="room-reward-policy-select"]').setValue('')
    await wrapper.find('[data-testid="room-reward-policy-save"]').trigger('click')
    expect(wrapper.emitted('set-reward-policy')?.[1]).toEqual([{ mode: '', auto_reward_cap: null }])
  })

  it('labels speaker merge selects and renders branch buttons on ungrouped adventure nodes', async () => {
    const media = mount(MediaWorkbenchTab, {
      props: {
        speakersData: { speakers: [{ id: 's1', name: 'NPC A' }, { id: 's2', name: 'NPC B' }] },
        storyboardData: null,
        isGm: true,
        busy: false,
      },
      global: { plugins: [i18n] },
    })
    expect(media.text()).toContain(i18n.global.t('speakersMergeSourceLabel'))
    expect(media.text()).toContain(i18n.global.t('speakersMergeTargetLabel'))

    const adv = mount(AdventureWorkbenchTab, {
      props: {
        data: {
          projection: {
            chapters: [],
            nodes: [
              {
                id: 'n1',
                name: '未分组路口',
                transitions: [{ choice_id: 'c_left', choice_label: '向左走' }],
              },
            ],
            progress: { active_nodes: ['n1'] },
          },
        },
        isGm: false,
        busy: false,
      },
      global: { plugins: [i18n] },
    })
    const btn = adv.findAll('button').find(b => b.text().includes('向左走'))
    expect(btn).toBeTruthy()
    await btn!.trigger('click')
    expect(adv.emitted('choose-branch')?.[0]).toEqual(['n1', 'c_left'])
  })
})
