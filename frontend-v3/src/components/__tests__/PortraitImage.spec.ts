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

  it('renders distinct male/female/neutral default portrait images, infers gender from context pronouns, and falls back to initials on error', async () => {
    const female = mount(PortraitImage, {
      props: { name: '莉莉小姐', fallbackMode: 'silhouette', size: 40 },
    })
    const femaleImg = female.find('[data-testid="portrait-silhouette-female"]')
    expect(femaleImg.exists()).toBe(true)
    expect(femaleImg.attributes('src')).toBe('/shared-assets/avatars/v3/default/female.webp')

    const male = mount(PortraitImage, {
      props: { name: '老佩里', contextText: '老佩里？他这人古怪得很。', fallbackMode: 'silhouette', size: 40 },
    })
    const maleImg = male.find('[data-testid="portrait-silhouette-male"]')
    expect(maleImg.exists()).toBe(true)
    expect(maleImg.attributes('src')).toBe('/shared-assets/avatars/v3/default/male.webp')

    const neutral = mount(PortraitImage, {
      props: { name: '站务员', fallbackMode: 'silhouette', size: 40 },
    })
    const neutralImg = neutral.find('[data-testid="portrait-silhouette-neutral"]')
    expect(neutralImg.exists()).toBe(true)
    expect(neutralImg.attributes('src')).toBe('/shared-assets/avatars/v3/default/neutral.webp')

    await neutralImg.trigger('error')
    expect(neutral.find('[data-testid="portrait-silhouette-neutral"]').exists()).toBe(false)
    expect(neutral.get('[data-testid="portrait-initials"]').text()).toBe('站')
  })
})
