import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import PlayComposer from '../PlayComposer.vue'

function mountComposer(handler: (text: string) => Promise<{ ok: boolean; message?: string }>) {
  const pinia = createPinia()
  setActivePinia(pinia)
  return mount(PlayComposer, {
    props: {
      gameKey: 'g-1',
      runId: 'run-1',
      actorId: 'u-1',
      roundNumber: 2,
      quickActions: [],
      gmTitle: 'GM',
      combatActive: true,
      combatStateVersion: 7,
      combatSubmitHandler: handler,
      submitHandler: vi.fn(async () => ({ ok: true })),
    },
    global: { plugins: [pinia, i18n] },
  })
}

describe('PlayComposer combat submission', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
    localStorage.clear()
    sessionStorage.clear()
    setActivePinia(createPinia())
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('offers to refresh when the server is already processing the round', async () => {
    const wrapper = mountComposer(vi.fn())
    await wrapper.setProps({
      combatActive: false,
      submitHandler: async () => ({ ok: false, code: 'ROUND_PROCESSING', message: 'Round is processing' }),
    })

    await wrapper.get('textarea').setValue('Ask about the road')
    const send = wrapper.findAll('button').find(button => button.text().includes(i18n.global.t('actAction')))
    await send!.trigger('click')
    await flushPromises()

    await wrapper.get('[data-testid="action-recovery-refresh"]').trigger('click')
    expect(wrapper.emitted('refresh')).toBeTruthy()
    expect(wrapper.get('textarea').element.value).toBe('Ask about the road')
    wrapper.unmount()
  })

  it('keeps the draft while busy or after failure and clears it only after success', async () => {
    let resolveFirst!: (value: { ok: boolean; message?: string }) => void
    const handler = vi.fn()
      .mockImplementationOnce(() => new Promise<{ ok: boolean; message?: string }>((resolve) => { resolveFirst = resolve }))
      .mockResolvedValueOnce({ ok: true })
    const wrapper = mountComposer(handler)

    const textarea = wrapper.find('textarea')
    await textarea.setValue('Raise shield')
    const send = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('send')))
    expect(send).toBeTruthy()

    await send!.trigger('click')
    await nextTick()
    expect(handler).toHaveBeenCalledWith('Raise shield')
    expect(textarea.attributes('disabled')).toBeDefined()
    expect(textarea.element.value).toBe('Raise shield')

    resolveFirst({ ok: false, message: 'invalid target' })
    await flushPromises()
    expect(textarea.attributes('disabled')).toBeUndefined()
    expect(textarea.element.value).toBe('Raise shield')
    expect(localStorage.getItem('df_v3_action_draft_g-1')).toBe('Raise shield')

    await send!.trigger('click')
    await flushPromises()
    expect(handler).toHaveBeenCalledTimes(2)
    expect(textarea.element.value).toBe('')
    expect(localStorage.getItem('df_v3_action_draft_g-1')).toBeNull()
    wrapper.unmount()
  })
})
