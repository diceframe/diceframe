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
})
