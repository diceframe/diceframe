import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import PlayComposerToolsMenu from '../PlayComposerToolsMenu.vue'

describe('PlayComposerToolsMenu', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
  })

  it('gives the icon-only custom trigger button an accessible name', () => {
    const wrapper = mount(PlayComposerToolsMenu, {
      props: { isGm: true },
      global: { plugins: [i18n] },
    })
    const trigger = wrapper.find('button')
    expect(trigger.exists()).toBe(true)
    expect(trigger.text()).toBe('')
    expect(trigger.attributes('aria-label')).toBe(i18n.global.t('moreActions'))
  })
})
