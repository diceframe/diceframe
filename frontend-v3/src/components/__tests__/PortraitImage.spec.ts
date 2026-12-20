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

  it('renders clean male/female silhouettes for unassigned NPCs when fallbackMode is silhouette', () => {
    const female = mount(PortraitImage, {
      props: { name: '莉莉小姐', fallbackMode: 'silhouette', size: 40 },
    })
    expect(female.find('img').exists()).toBe(false)
    expect(female.find('[data-testid="portrait-silhouette-female"]').exists()).toBe(true)

    const male = mount(PortraitImage, {
      props: { name: '酒馆老板', gender: 'male', fallbackMode: 'silhouette', size: 40 },
    })
    expect(male.find('img').exists()).toBe(false)
    expect(male.find('[data-testid="portrait-silhouette-male"]').exists()).toBe(true)
  })
})
