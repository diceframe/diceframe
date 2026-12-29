import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import PlayLiveStreamCard from '../PlayLiveStreamCard.vue'
import { i18n } from '@/lib/i18n'

describe('PlayLiveStreamCard image preview', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('emits open-image when narration contains a clicked image', async () => {
    const wrapper = mount(PlayLiveStreamCard, {
      props: {
        gmTitle: 'GM',
        liveNarration: 'The hall opens.\n\n![Hall](https://example.test/hall.png)',
        smoothLiveNarration: 'The hall opens.\n\n![Hall](https://example.test/hall.png)',
        isLiveProseTyping: false,
        smoothLiveSegText: '',
        isLiveSegTyping: false,
      },
      global: { plugins: [i18n] },
    })

    const img = wrapper.find('img')
    expect(img.exists()).toBe(true)
    await img.trigger('click')

    expect(wrapper.emitted('open-image')).toEqual([
      ['https://example.test/hall.png', 'Hall'],
    ])
    expect(wrapper.emitted('flush')).toBeUndefined()
  })

  it('patches dialogue segments in place when story_sync finalizes segment IDs', async () => {
    const wrapper = mount(PlayLiveStreamCard, {
      props: {
        gmTitle: 'GM',
        liveStory: {
          version: 1,
          segments: [
            { id: 'live-1', kind: 'dialogue', speaker_id: 'new:keeper', speaker_name: '守钟人', text: '请进。' },
          ],
        },
        smoothLiveNarration: '',
        isLiveProseTyping: false,
        smoothLiveSegText: '请进。',
        isLiveSegTyping: false,
      },
      global: { plugins: [i18n] },
    })

    const bubbleEl = wrapper.find('.df-chronicle-enter > .space-y-2\\.5 > div').element
    await wrapper.setProps({
      liveStory: {
        version: 1,
        segments: [
          { id: 'final-1', kind: 'dialogue', speaker_id: 'npc_keeper', speaker_name: '守钟人', text: '请进。' },
        ],
      },
    })
    expect(wrapper.find('.df-chronicle-enter > .space-y-2\\.5 > div').element).toBe(bubbleEl)
    wrapper.unmount()
  })
})
