import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import ModuleInstalledGrid from '../ModuleInstalledGrid.vue'
import type { ModuleMarketItem, ModuleSummary } from '../api'

vi.mock('@/lib/i18n', () => ({
  useAppLocale: () => ({
    t: (key: string) => key,
  }),
}))

const baseInstalled: ModuleSummary = {
  id: 'coc-pack',
  name: 'CoC Starter Pack',
  version: '1.0.0',
  description: 'A starter pack',
  enabled: true,
}

const marketUpdate: ModuleMarketItem = {
  id: 'coc-pack',
  name: 'CoC Starter Pack',
  version: '1.2.0',
  latest_version: '1.2.0',
  installed: true,
  installed_version: '1.0.0',
  update_available: true,
  description: 'A starter pack',
}

describe('ModuleInstalledGrid', () => {
  it('shows version upgrade badge and emits update when a newer version is available', async () => {
    const wrapper = mount(ModuleInstalledGrid, {
      props: {
        items: [baseInstalled],
        coverUrls: {},
        updatesById: { 'coc-pack': marketUpdate },
        busyIds: [],
        loading: false,
      },
      global: {
        stubs: {
          RouterLink: { template: '<div class="router-link-stub"><slot /></div>' },
        },
      },
    })

    expect(wrapper.get('[data-testid="module-installed-update-badge"]').text()).toContain('v1.0.0 → v1.2.0')
    const btn = wrapper.get('[data-testid="module-installed-update-btn"]')
    expect(btn.text()).toContain('update')
    await btn.trigger('click')
    expect(wrapper.emitted('update')?.[0]).toEqual([marketUpdate])
  })

  it('resolves only own entries in the update map', () => {
    const wrapper = mount(ModuleInstalledGrid, {
      props: {
        items: [{ ...baseInstalled, id: 'constructor' }],
        coverUrls: {},
        updatesById: {},
        loading: false,
      },
      global: { stubs: { RouterLink: { template: '<div><slot /></div>' } } },
    })
    expect(wrapper.find('[data-testid="module-installed-update-btn"]').exists()).toBe(false)
  })

  it('hides update badge and button when module is up to date', () => {
    const wrapper = mount(ModuleInstalledGrid, {
      props: {
        items: [baseInstalled],
        coverUrls: {},
        updatesById: {},
        busyIds: [],
        loading: false,
      },
      global: {
        stubs: {
          RouterLink: { template: '<div class="router-link-stub"><slot /></div>' },
        },
      },
    })

    expect(wrapper.find('[data-testid="module-installed-update-badge"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="module-installed-update-btn"]').exists()).toBe(false)
  })
})
