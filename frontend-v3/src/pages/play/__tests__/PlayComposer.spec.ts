import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, errorMessage } from '@/api/client'
import { readActionRecovery } from '@/features/play/recovery/useActionRecovery'
import { i18n } from '@/lib/i18n'
import PlayComposer from '../PlayComposer.vue'

function mountComposer(handler: (text: string) => Promise<{ ok: boolean; message?: string; code?: string }>) {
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

  it('clears the draft after success even when the round advanced during submission', async () => {
    let resolveSubmit!: (value: { ok: boolean }) => void
    const handler = vi.fn()
      .mockImplementationOnce(() => new Promise<{ ok: boolean }>((resolve) => { resolveSubmit = resolve }))
    const wrapper = mountComposer(handler)
    const textarea = wrapper.find('textarea')
    await textarea.setValue('Open the gate')
    const send = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('send')))
    await send!.trigger('click')
    await nextTick()

    await wrapper.setProps({ roundNumber: 3 })
    await flushPromises()
    resolveSubmit({ ok: true })
    await flushPromises()

    expect(textarea.element.value).toBe('')
    expect(localStorage.getItem('df_v3_action_draft_g-1:run-1:u-1')).toBeNull()
    wrapper.unmount()
  })

  it('clears the draft after success when the submitted text had surrounding whitespace', async () => {
    const handler = vi.fn(async () => ({ ok: true }))
    const wrapper = mountComposer(handler)
    const textarea = wrapper.find('textarea')
    await textarea.setValue('  Look around\n')
    const send = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('send')))
    await send!.trigger('click')
    await flushPromises()

    expect(handler).toHaveBeenCalledWith('Look around')
    expect(textarea.element.value).toBe('')
    wrapper.unmount()
  })

  it('clears the composer on submit and restores the draft when submission fails', async () => {
    let resolveFirst!: (value: { ok: boolean; message?: string; code?: string }) => void
    const handler = vi.fn()
      .mockImplementationOnce(() => new Promise<{ ok: boolean; message?: string; code?: string }>((resolve) => { resolveFirst = resolve }))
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
    expect(textarea.element.value).toBe('')

    resolveFirst({ ok: false, message: 'invalid target' })
    await flushPromises()
    expect(textarea.attributes('disabled')).toBeUndefined()
    expect(textarea.element.value).toBe('Raise shield')
    expect(localStorage.getItem('df_v3_action_draft_g-1:run-1:u-1')).toBe('Raise shield')

    await send!.trigger('click')
    await flushPromises()
    expect(handler).toHaveBeenCalledTimes(2)
    expect(textarea.element.value).toBe('')
    expect(localStorage.getItem('df_v3_action_draft_g-1:run-1:u-1')).toBeNull()
    wrapper.unmount()
  })

  it('restores the draft when the submit handler rejects', async () => {
    const handler = vi.fn()
      .mockRejectedValueOnce(new Error('network down'))
      .mockResolvedValueOnce({ ok: true })
    const wrapper = mountComposer(handler)
    const textarea = wrapper.find('textarea')
    await textarea.setValue('Raise shield')
    const send = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('send')))
    await send!.trigger('click')
    await flushPromises()

    expect(textarea.attributes('disabled')).toBeUndefined()
    expect(textarea.element.value).toBe('Raise shield')
    expect(localStorage.getItem('df_v3_action_draft_g-1:run-1:u-1')).toBe('Raise shield')

    await send!.trigger('click')
    await flushPromises()
    expect(textarea.element.value).toBe('')
    wrapper.unmount()
  })

  it('replaces the composer text when clicking another quick action', async () => {
    const wrapper = mountComposer(vi.fn(async () => ({ ok: true })))
    await wrapper.setProps({ combatActive: false, quickActions: ['Look around', 'Talk to stranger'] })
    const textarea = wrapper.find('textarea')
    const chip = (label: string) => wrapper.findAll('button').find(btn => btn.text().includes(label))

    await chip('Look around')!.trigger('click')
    expect(textarea.element.value).toBe('Look around')
    await chip('Talk to stranger')!.trigger('click')
    expect(textarea.element.value).toBe('Talk to stranger')
    wrapper.unmount()
  })

  it('isolates unsent drafts per actor when the seat changes in the same game', async () => {
    const wrapper = mountComposer(vi.fn(async () => ({ ok: true })))
    const textarea = wrapper.find('textarea')
    await textarea.setValue('alice-action')
    expect(localStorage.getItem('df_v3_action_draft_g-1:run-1:u-1')).toBe('alice-action')
    await wrapper.setProps({ actorId: 'u-2' })
    await flushPromises()
    expect(textarea.element.value).toBe('')
    await textarea.setValue('bob-action')
    await wrapper.setProps({ actorId: 'u-1' })
    await flushPromises()
    expect(textarea.element.value).toBe('alice-action')
    expect(localStorage.getItem('df_v3_action_draft_g-1:run-1:u-2')).toBe('bob-action')
    wrapper.unmount()
  })

  it('does not let a late success from an old identity clear the new draft', async () => {
    let resolveFirst!: (value: { ok: boolean; message?: string; code?: string }) => void
    const handler = vi.fn()
      .mockImplementationOnce(() => new Promise<{ ok: boolean; message?: string; code?: string }>((resolve) => { resolveFirst = resolve }))
    const wrapper = mountComposer(handler)
    const textarea = wrapper.find('textarea')
    await textarea.setValue('old-action')
    const send = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('send')))
    await send!.trigger('click')
    await nextTick()
    localStorage.setItem('df_v3_action_draft_g-1:run-1:u-2', 'draft-b')
    await wrapper.setProps({ actorId: 'u-2' })
    await flushPromises()
    expect(textarea.element.value).toBe('draft-b')
    resolveFirst({ ok: true })
    await flushPromises()
    expect(textarea.element.value).toBe('draft-b')
    expect(localStorage.getItem('df_v3_action_draft_g-1:run-1:u-2')).toBe('draft-b')
    expect(localStorage.getItem('df_v3_action_draft_g-1:run-1:u-1')).toBeNull()
    wrapper.unmount()
  })

  it('does not show an old identity failure in the current recovery banner', async () => {
    let resolveFirst!: (value: { ok: boolean; message?: string; code?: string }) => void
    const handler = vi.fn()
      .mockImplementationOnce(() => new Promise<{ ok: boolean; message?: string; code?: string }>((resolve) => { resolveFirst = resolve }))
    const wrapper = mountComposer(handler)
    const textarea = wrapper.find('textarea')
    await textarea.setValue('old-action')
    const send = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('send')))
    await send!.trigger('click')
    await nextTick()
    localStorage.setItem('df_v3_action_draft_g-1:run-1:u-2', 'draft-b')
    await wrapper.setProps({ actorId: 'u-2' })
    await flushPromises()
    expect(textarea.element.value).toBe('draft-b')
    resolveFirst({ ok: false, code: 'ROUND_PROCESSING_FAILED', message: 'old failure' })
    await flushPromises()
    expect(textarea.element.value).toBe('draft-b')
    expect(wrapper.find('[data-testid="action-recovery"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('does not resurrect already-submitted text when remounted mid-submit', async () => {
    const handler = vi.fn(() => new Promise<{ ok: boolean }>(() => {}))
    const wrapper = mountComposer(handler)
    await wrapper.get('textarea').setValue('Open the vault')
    const send = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('send')))
    await send!.trigger('click')
    await nextTick()
    expect(wrapper.get('textarea').element.value).toBe('')
    wrapper.unmount()

    const remounted = mountComposer(vi.fn(async () => ({ ok: true })))
    await flushPromises()
    expect(remounted.get('textarea').element.value).toBe('')
    expect(readActionRecovery({ gameKey: 'g-1', runId: 'run-1', actorId: 'u-1', round: 2 })).toBeNull()
    remounted.unmount()
  })

  it('clears the stale round recovery entry when round advances before a failed submit settles', async () => {
    let resolveFirst!: (value: { ok: boolean; message?: string }) => void
    const handler = vi.fn(() => new Promise<{ ok: boolean; message?: string }>((resolve) => { resolveFirst = resolve }))
    const wrapper = mountComposer(handler)
    await wrapper.get('textarea').setValue('Advance and fail')
    const send = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('send')))
    await send!.trigger('click')
    await nextTick()

    await wrapper.setProps({ roundNumber: 3 })
    await flushPromises()
    resolveFirst({ ok: false, message: 'late failure' })
    await flushPromises()

    expect(wrapper.get('textarea').element.value).toBe('Advance and fail')
    expect(readActionRecovery({ gameKey: 'g-1', runId: 'run-1', actorId: 'u-1', round: 2 })).toBeNull()
    expect(readActionRecovery({ gameKey: 'g-1', runId: 'run-1', actorId: 'u-1', round: 3 })?.draft).toBe('Advance and fail')
    wrapper.unmount()
  })

  it('preserves ApiError code and message when the submit handler rejects', async () => {
    const err = new ApiError('Round is processing', 409, 'ROUND_PROCESSING')
    const submitHandler = vi.fn().mockRejectedValueOnce(err)
    const wrapper = mountComposer(vi.fn())
    await wrapper.setProps({ combatActive: false, submitHandler })
    await wrapper.get('textarea').setValue('Inspect rune')
    const send = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('actAction')))
    await send!.trigger('click')
    await flushPromises()

    expect(wrapper.get('textarea').element.value).toBe('Inspect rune')
    expect(wrapper.find('[data-testid="action-recovery-refresh"]').exists()).toBe(true)
    expect(wrapper.text()).toContain(errorMessage(err))
    wrapper.unmount()
  })

  it('clears selectedSkill when clicking an action card without a skill_key', async () => {
    const submitHandler = vi.fn(async () => ({ ok: true }))
    const wrapper = mountComposer(vi.fn())
    await wrapper.setProps({
      combatActive: false,
      submitHandler,
      skills: [{ name: 'athletics', value: 5 }],
      actionDeck: [
        { id: 'c1', source: 'skill', title: 'Climb Wall', composer_prefill: { text: 'Climb the wall', skill_key: 'athletics' } },
        { id: 'c2', source: 'quick', title: 'Talk', composer_prefill: { text: 'Talk to the guard' } },
      ],
    })

    const chip = (label: string) => wrapper.findAll('button').find(btn => btn.text().includes(label))
    await chip('Climb Wall')!.trigger('click')
    await chip('Talk')!.trigger('click')
    const send = wrapper.findAll('button').find(btn => btn.text().includes(i18n.global.t('actAction')))
    await send!.trigger('click')
    await flushPromises()

    expect(submitHandler).toHaveBeenCalledWith('Talk to the guard', undefined)
    wrapper.unmount()
  })
})
