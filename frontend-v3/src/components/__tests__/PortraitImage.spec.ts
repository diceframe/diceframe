import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import PortraitImage from '../PortraitImage.vue'

describe('PortraitImage', () => {
  it('renders initials underneath and falls back cleanly when builtin image fails to load', async () => {
    const wrapper = mount(PortraitImage, {
      props: { name: '剑客林风', ruleId: 'freeform_wuxia', size: 64 },
    })

    expect(wrapper.get('[data-testid="portrait-initials"]').text()).toBe('剑')
    const img = wrapper.find('img')
    expect(img.exists()).toBe(true)

    await img.trigger('error')
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.get('[data-testid="portrait-initials"]').text()).toBe('剑')
  })

  it('computes Latin initials when name is English', () => {
    const wrapper = mount(PortraitImage, {
      props: { name: 'Aelin Dawn', size: 48 },
    })
    expect(wrapper.get('[data-testid="portrait-initials"]').text()).toBe('AE')
  })
})
