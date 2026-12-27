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

  it('exposes workbench entry to non-GM players and payment proposal entry only to GM', () => {
    const playerWrapper = mount(PlayComposerToolsMenu, {
      props: { isGm: false },
      global: {
        plugins: [i18n],
        stubs: {
          DfMoreMenu: {
            props: ['items'],
            template: '<div><button v-for="i in items" :key="i.id" :data-item="i.id" @click="i.onSelect">{{ i.label }}</button></div>',
          },
        },
      },
    })
    expect(playerWrapper.find('[data-item="workbench"]').exists()).toBe(true)
    expect(playerWrapper.find('[data-item="payment"]').exists()).toBe(false)

    const gmWrapper = mount(PlayComposerToolsMenu, {
      props: { isGm: true },
      global: {
        plugins: [i18n],
        stubs: {
          DfMoreMenu: {
            props: ['items'],
            template: '<div><button v-for="i in items" :key="i.id" :data-item="i.id" @click="i.onSelect">{{ i.label }}</button></div>',
          },
        },
      },
    })
    expect(gmWrapper.find('[data-item="workbench"]').exists()).toBe(true)
    expect(gmWrapper.find('[data-item="payment"]').exists()).toBe(true)
  })
})
