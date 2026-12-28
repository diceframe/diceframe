import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { i18n } from '@/lib/i18n'
import type { GameDetail } from '@/api/types'
import { playDeepApi } from '@/features/rulesets/api'
import * as browserLib from '@/lib/browser'
import PlayLifecycleBanner from '../PlayLifecycleBanner.vue'

describe('PlayLifecycleBanner', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    i18n.global.locale.value = 'zh-CN'
    vi.restoreAllMocks()
  })

  it('stays hidden during playing, shows frozen banner during preparing, and exports json when ended', async () => {
    const playing = mount(PlayLifecycleBanner, {
      props: { gameKey: 'g1', game: { game_key: 'g1', run_lifecycle: { status: 'playing' } } as unknown as GameDetail },
      global: { plugins: [i18n] },
    })
    expect(playing.find('[data-testid="play-lifecycle-banner"]').exists()).toBe(false)

    const preparing = mount(PlayLifecycleBanner, {
      props: { gameKey: 'g1', game: { game_key: 'g1', run_lifecycle: { status: 'preparing' } } as unknown as GameDetail },
      global: { plugins: [i18n] },
    })
    expect(preparing.find('[data-testid="play-lifecycle-banner"]').text()).toContain(i18n.global.t('runLifecyclePreparingTitle'))
    expect(preparing.find('[data-testid="lifecycle-export-btn"]').exists()).toBe(false)

    const exportBlob = new Response('{"ok":true}', { headers: { 'Content-Type': 'application/json' } })
    vi.spyOn(playDeepApi, 'runStoryExport').mockResolvedValue(exportBlob)
    const downloadSpy = vi.spyOn(browserLib, 'downloadResponse').mockResolvedValue('g1-run-recap.json')

    const ended = mount(PlayLifecycleBanner, {
      props: { gameKey: 'g1', game: { game_key: 'g1', run_lifecycle: { status: 'ended' } } as unknown as GameDetail },
      global: { plugins: [i18n] },
    })
    expect(ended.find('[data-testid="play-lifecycle-banner"]').text()).toContain(i18n.global.t('runLifecycleEndedTitle'))
    await ended.find('[data-testid="lifecycle-open-finale-btn"]').trigger('click')
    expect(ended.emitted('open-finale')).toBeTruthy()
    await ended.find('[data-testid="lifecycle-export-btn"]').trigger('click')
    await flushPromises()
    expect(downloadSpy).toHaveBeenCalledWith(exportBlob, 'g1-run-recap.json')
  })
})
