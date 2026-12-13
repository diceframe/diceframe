import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { i18n } from '../src/i18n'
import GmToolbar from '../src/components/play/GmToolbar.vue'

describe('GM tools grouped by task', () => {
  const create = (isGm = true) => mount(GmToolbar, {
    props: { detail: { game_key: 'web|room|bot', round_number: 2, state: 'active_action' }, players: [], isGm },
    global: { plugins: [i18n] }, slots: { party: '<p>seat control</p>', settings: '<p>manual roll service</p>' },
  })
  it('keeps flow and scene tools together and puts commands and party tools in their own tabs', async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = create()
    const tab = (text: string) => wrapper.findAll('[role="tab"]').find(item => item.text().includes(text))!
    expect(wrapper.get('.gm-flow-group').isVisible()).toBe(true)
    expect(wrapper.get('.gm-command-group').isVisible()).toBe(false)
    const advance = wrapper.get('[data-section="advance"]')
    const image = advance.findAll('button').find(item => item.text().includes('冒险封面'))!
    await image.trigger('click')
    expect(wrapper.emitted('scene-image')).toHaveLength(1)
    await tab('设置').trigger('click')
    await wrapper.get('.gm-command-group input').setValue('hello GM')
    await tab('队伍').trigger('click')
    expect(wrapper.get('[data-section="party"]').text()).toContain('seat control')
    await tab('设置').trigger('click')
    expect(wrapper.get<HTMLInputElement>('.gm-command-group input').element.value).toBe('hello GM')
    await wrapper.get('.gm-command-group button').trigger('click')
    expect(wrapper.emitted('command')).toEqual([['hello GM']])
    expect(wrapper.get('[data-section="settings"]').text()).toContain('manual roll service')
  })
  it('never renders a GM workspace or its slots for a player', () => {
    const wrapper = create(false)
    expect(wrapper.find('[role="tablist"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('seat control')
  })

  it('keeps secondary settings and media accordions collapsed by default to avoid wall-of-controls overload', () => {
    const wrapper = create()
    const details = wrapper.findAll('details')
    expect(details.length).toBeGreaterThan(0)
    expect(details.every(detail => !(detail.element as HTMLDetailsElement).open)).toBe(true)
  })

  it('can focus a workbench group from a real pending item without remounting the tools', async () => {
    const wrapper = create()
    const command = wrapper.get('.gm-command-group input')
    await wrapper.findAll('[role="tab"]').find(item => item.text().includes('设置'))!.trigger('click')
    await command.setValue('keep this draft')
    ;(wrapper.vm as unknown as { openSection: (section: 'settings') => void }).openSection('settings')
    await wrapper.vm.$nextTick()
    expect(wrapper.get('[data-section="settings"]').isVisible()).toBe(true)
    await wrapper.findAll('[role="tab"]').find(item => item.text().includes('队伍'))!.trigger('click')
    await wrapper.findAll('[role="tab"]').find(item => item.text().includes('设置'))!.trigger('click')
    expect((wrapper.get('.gm-command-group input').element as HTMLInputElement).value).toBe('keep this draft')
  })
})