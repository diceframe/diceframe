import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  characters: vi.fn(),
  availableActions: vi.fn(),
  updateTacticalToken: vi.fn(),
  tacticalSceneDetail: vi.fn(),
}))

vi.mock('@/api/modules/games', () => ({
  gamesApi: {
    characters: mocks.characters,
    availableActions: mocks.availableActions,
  },
}))

vi.mock('@/api/modules/catalog', () => ({
  catalogApi: {
    updateTacticalToken: mocks.updateTacticalToken,
    tacticalSceneDetail: mocks.tacticalSceneDetail,
  },
}))

import TokenBindDialog from '../TokenBindDialog.vue'
import { ApiError } from '@/api/client'
import { i18n, useAppLocale } from '@/lib/i18n'

describe('TokenBindDialog', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    useAppLocale().locale.value = 'en'
    mocks.characters.mockReset().mockResolvedValue({
      players: [{ user_id: 'u1', character_name: 'Aria' }],
      companions: [{ id: 'comp-wolf', name: 'Timber Wolf' }],
      npcs: [],
    })
    mocks.availableActions.mockReset().mockResolvedValue({})
    mocks.updateTacticalToken.mockReset()
    mocks.tacticalSceneDetail.mockReset()
  })

  it('includes companions from /characters and shows reload recovery on stale or invalid payload errors', async () => {
    mocks.updateTacticalToken.mockRejectedValueOnce(
      new ApiError('invalid payload', 422, 'tactical_scene_invalid_payload'),
    )
    mocks.tacticalSceneDetail.mockResolvedValueOnce({
      revision: 9,
      scene: {
        placeables: {
          tokens: {
            tok1: { canonical_id: 'tok1', display: { name: 'Wolf' }, position: { x: 0, y: 0 } },
          },
        },
      },
    })
    mocks.updateTacticalToken.mockResolvedValueOnce({ ok: true, revision: 10 })

    const wrapper = mount(TokenBindDialog, {
      props: {
        open: true,
        gameKey: 'g1',
        sceneId: 's1',
        token: { canonical_id: 'tok1', display: { name: 'Wolf' }, position: { x: 0, y: 0 } },
        revision: 4,
      },
      global: {
        plugins: [i18n],
        stubs: {
          DfModal: { props: ['open'], template: '<div v-if="open"><slot /><slot name="footer" /></div>' },
        },
      },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('Timber Wolf')
    const radio = wrapper.find('input[value="companion:comp-wolf"]')
    expect(radio.exists()).toBe(true)
    await radio.setValue()

    const submit = wrapper.findAll('button').find(b => b.text().includes('Bind'))!
    await submit.trigger('click')
    await flushPromises()

    const banner = wrapper.find('[data-testid="token-bind-reload-banner"]')
    expect(banner.exists()).toBe(true)

    await wrapper.find('[data-testid="token-bind-reload-btn"]').trigger('click')
    await flushPromises()
    expect(mocks.tacticalSceneDetail).toHaveBeenCalledWith('g1', 's1')
    expect(wrapper.find('[data-testid="token-bind-reload-banner"]').exists()).toBe(false)

    await submit.trigger('click')
    await flushPromises()
    expect(mocks.updateTacticalToken).toHaveBeenLastCalledWith(
      'g1', 's1', 'tok1', expect.any(Object), 9,
    )
    wrapper.unmount()
  })
})
