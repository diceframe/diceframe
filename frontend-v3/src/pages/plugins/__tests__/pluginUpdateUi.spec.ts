import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import PluginInstalledRow from '../PluginInstalledRow.vue'
import PluginMarketCard from '../PluginMarketCard.vue'
import { i18n, useAppLocale } from '@/lib/i18n'

describe('Plugin update UI indicators', () => {
  it('shows version arrow badge and highlighted update button on installed row when an update exists', () => {
    useAppLocale().locale.value = 'zh-CN'
    const wrapper = mount(PluginInstalledRow, {
      props: {
        plugin: { id: 'qq-napcat', name: 'OneBot', version: '1.4.0', has_entrypoint: true, running: false },
        busy: false,
        taskRunning: false,
        typeLabel: '聊天通道',
        updateInfo: {
          isInstalled: true,
          hasUpdate: true,
          installedVersion: '1.4.0',
          latestVersion: '1.5.0',
          blockedReason: '',
          needsCoreUpdate: false,
          minAppVersion: '5.0.7',
          verificationError: '',
        },
      },
      global: { plugins: [i18n] },
    })

    expect(wrapper.text()).toContain('v1.4.0 → v1.5.0')
    expect(wrapper.text()).toContain('更新')
    const updateBtn = wrapper.find('button[title="更新插件 OneBot"]')
    expect(updateBtn.exists()).toBe(true)
    expect(updateBtn.attributes('disabled')).toBeUndefined()
  })

  it('enables update action on marketplace card when an installed plugin has a newer version', async () => {
    useAppLocale().locale.value = 'zh-CN'
    const wrapper = mount(PluginMarketCard, {
      props: {
        item: { id: 'qq-napcat', name: 'OneBot', version: '1.5.0', installed: true, installed_version: '1.4.0' },
        busy: false,
        taskRunning: false,
        updateInfo: {
          isInstalled: true,
          hasUpdate: true,
          installedVersion: '1.4.0',
          latestVersion: '1.5.0',
          blockedReason: '',
          needsCoreUpdate: false,
          minAppVersion: '5.0.7',
          verificationError: '',
        },
      },
      global: { plugins: [i18n] },
    })

    expect(wrapper.text()).toContain('v1.4.0 → v1.5.0')
    const primaryBtn = wrapper.findAll('button').find(btn => btn.text().includes('更新'))
    expect(primaryBtn).toBeDefined()
    expect(primaryBtn!.attributes('disabled')).toBeUndefined()
    await primaryBtn!.trigger('click')
    expect(wrapper.emitted('install')).toHaveLength(1)
  })
})
