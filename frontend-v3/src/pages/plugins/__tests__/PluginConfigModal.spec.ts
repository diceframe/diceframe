/* eslint-disable vue/one-component-per-file */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/client'
import { i18n } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import type { PluginConfigModalState } from '../pluginConfigSchema'

const updateConfig = vi.hoisted(() => vi.fn())

vi.mock('@/api/endpoints', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/endpoints')>()
  return {
    ...actual,
    pluginsApi: {
      ...actual.pluginsApi,
      updateConfig,
    },
  }
})

import PluginConfigModal from '../PluginConfigModal.vue'

const ModalStub = defineComponent({
  name: 'DfModal',
  props: {
    open: { type: Boolean, default: false },
    title: { type: String, default: '' },
    width: { type: String, default: '' },
    tier: { type: String, default: 'modal' },
  },
  emits: ['close', 'update:open'],
  template: `
    <div v-if="open" data-testid="plugin-modal" :data-title="title">
      <strong v-if="title">{{ title }}</strong>
      <slot />
      <slot name="footer" />
    </div>
  `,
})

const SwitchStub = defineComponent({
  name: 'DfSwitch',
  props: { modelValue: { type: Boolean, default: false }, label: { type: String, default: '' } },
  emits: ['update:modelValue'],
  template: `
    <button
      type="button"
      role="switch"
      data-testid="plugin-config-switch"
      :aria-checked="modelValue ? 'true' : 'false'"
      @click="$emit('update:modelValue', !modelValue)"
    >{{ label }}</button>
  `,
})

const SCHEMA = {
  type: 'object',
  properties: {
    enabled: {
      type: 'boolean',
      title: 'Enable mechanics demo',
      description: 'Run the demo hooks.',
      default: false,
      ui: { control: 'switch' },
    },
  },
}

function modalState(overrides: Partial<PluginConfigModalState> = {}): PluginConfigModalState {
  return {
    id: 'mechanics-demo',
    name: 'Mechanics Demo',
    hasEntrypoint: false,
    hasDocs: false,
    schema: SCHEMA,
    values: { enabled: false },
    secretMeta: {},
    rawJson: JSON.stringify({ enabled: false }, null, 2),
    permissions: ['mechanics.execute'],
    permissionDetails: [{ id: 'mechanics.execute', description: 'Run sandboxed mechanics' }],
    aiProviders: [],
    riskLevel: 'sandbox',
    initiallyEnabled: false,
    ...overrides,
  }
}

function mountModal(state: PluginConfigModalState) {
  const pinia = createPinia()
  setActivePinia(pinia)
  return mount(PluginConfigModal, {
    props: { config: state },
    global: {
      plugins: [pinia, i18n],
      stubs: { DfModal: ModalStub, DfSwitch: SwitchStub },
    },
  })
}

async function setEnabledAndSave(wrapper: ReturnType<typeof mountModal>) {
  await wrapper.find('[data-testid="plugin-config-switch"]').trigger('click')
  await nextTick()
  const saveButton = wrapper.findAll('button').find(button => button.text() === i18n.global.t('saveAction'))
  expect(saveButton, 'save button should render').toBeTruthy()
  await saveButton!.trigger('click')
  await flushPromises()
}

describe('PluginConfigModal sandbox confirmation', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
    updateConfig.mockReset()
    updateConfig.mockResolvedValue({ ok: true })
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('shows the risk notice and asks before enabling a sandbox plugin, without sending on cancel', async () => {
    const wrapper = mountModal(modalState())
    expect(wrapper.find('[data-testid="plugin-sandbox-notice"]').exists()).toBe(true)
    expect(wrapper.text()).toContain(i18n.global.t('pluginSandboxRiskNotice'))

    await setEnabledAndSave(wrapper)

    expect(updateConfig).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="plugin-sandbox-confirm"]').exists()).toBe(true)
    expect(wrapper.text()).toContain(i18n.global.t('pluginSandboxConfirmTitle'))
    expect(wrapper.text()).toContain(i18n.global.t('pluginSandboxConfirmBody'))

    await wrapper.find('[data-testid="plugin-sandbox-cancel"]').trigger('click')
    await nextTick()
    expect(wrapper.find('[data-testid="plugin-sandbox-confirm"]').exists()).toBe(false)
    expect(updateConfig).not.toHaveBeenCalled()
    expect(wrapper.emitted('saved')).toBeUndefined()
  })

  it('sends confirm_sandbox: true only after the user confirms', async () => {
    const wrapper = mountModal(modalState())
    await setEnabledAndSave(wrapper)
    expect(updateConfig).not.toHaveBeenCalled()

    await wrapper.find('[data-testid="plugin-sandbox-confirm"]').trigger('click')
    await flushPromises()

    expect(updateConfig).toHaveBeenCalledTimes(1)
    expect(updateConfig).toHaveBeenCalledWith('mechanics-demo', {
      enabled: true,
      confirm_sandbox: true,
    })
    expect(wrapper.emitted('saved')).toBeTruthy()
    expect(wrapper.emitted('close')).toBeTruthy()
  })

  it('does not ask for declarative plugins and sends no confirmation flag', async () => {
    const wrapper = mountModal(modalState({ riskLevel: 'declarative' }))
    expect(wrapper.find('[data-testid="plugin-sandbox-notice"]').exists()).toBe(false)

    await setEnabledAndSave(wrapper)

    expect(wrapper.find('[data-testid="plugin-sandbox-confirm"]').exists()).toBe(false)
    expect(updateConfig).toHaveBeenCalledWith('mechanics-demo', { enabled: true })
  })

  it('does not ask again when a sandbox plugin was already enabled', async () => {
    const wrapper = mountModal(modalState({
      values: { enabled: true },
      rawJson: JSON.stringify({ enabled: true }, null, 2),
      initiallyEnabled: true,
    }))
    const saveButton = wrapper.findAll('button').find(button => button.text() === i18n.global.t('saveAction'))
    await saveButton!.trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="plugin-sandbox-confirm"]').exists()).toBe(false)
    expect(updateConfig).toHaveBeenCalledWith('mechanics-demo', { enabled: true })
  })

  it('shows the localized error when the server still rejects the enable', async () => {
    updateConfig.mockRejectedValueOnce(new ApiError(
      'explicit confirmation required',
      400,
      'mechanics_enable_confirmation_required',
    ))
    const wrapper = mountModal(modalState())
    await setEnabledAndSave(wrapper)
    await wrapper.find('[data-testid="plugin-sandbox-confirm"]').trigger('click')
    await flushPromises()

    const toast = useToastStore()
    expect(toast.items.at(-1)?.kind).toBe('error')
    expect(toast.items.at(-1)?.text).toBe(
      i18n.global.t('apiErrors.mechanics_enable_confirmation_required'),
    )
    expect(wrapper.emitted('saved')).toBeUndefined()
  })

  it('closes the sandbox confirmation and drops the pending payload when the config switches', async () => {
    const wrapper = mountModal(modalState())
    await setEnabledAndSave(wrapper)
    expect(wrapper.find('[data-testid="plugin-sandbox-confirm"]').exists()).toBe(true)

    await wrapper.setProps({
      config: modalState({ id: 'other-plugin', name: 'Other Plugin' }),
    })
    await nextTick()

    expect(wrapper.find('[data-testid="plugin-sandbox-confirm"]').exists()).toBe(false)
    expect(updateConfig).not.toHaveBeenCalled()
  })

  it('keeps the confirmation busy until the enable request settles', async () => {
    let resolveRequest: (value: { ok: boolean }) => void = () => {}
    updateConfig.mockReturnValueOnce(new Promise((resolve) => {
      resolveRequest = resolve
    }))
    const wrapper = mountModal(modalState())
    await setEnabledAndSave(wrapper)

    await wrapper.find('[data-testid="plugin-sandbox-confirm"]').trigger('click')
    await nextTick()

    expect(wrapper.find('[data-testid="plugin-sandbox-confirm"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="plugin-sandbox-cancel"]').attributes('disabled')).toBeDefined()

    resolveRequest({ ok: true })
    await flushPromises()
    expect(wrapper.find('[data-testid="plugin-sandbox-confirm"]').exists()).toBe(false)
    expect(wrapper.emitted('saved')).toBeTruthy()
  })

  it('treats a 200 response with ok: false as a rejected save', async () => {
    updateConfig.mockResolvedValueOnce({ ok: false, error: 'gate rejected' })
    const wrapper = mountModal(modalState({ riskLevel: 'declarative' }))
    await setEnabledAndSave(wrapper)

    expect(wrapper.emitted('saved')).toBeUndefined()
    expect(wrapper.emitted('close')).toBeUndefined()
    const toast = useToastStore()
    expect(toast.items.at(-1)?.kind).toBe('error')
  })

  it('hides the declarative hint for sandbox packs', () => {
    const sandbox = mountModal(modalState())
    expect(sandbox.text()).not.toContain(i18n.global.t('declarativePluginHint'))
    const declarative = mountModal(modalState({ riskLevel: 'declarative' }))
    expect(declarative.text()).toContain(i18n.global.t('declarativePluginHint'))
  })
})
