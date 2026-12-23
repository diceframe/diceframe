/* eslint-disable vue/one-component-per-file */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent, nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const contentReview = vi.hoisted(() => vi.fn())

vi.mock('@/api/endpoints', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/endpoints')>()
  return {
    ...actual,
    catalogApi: {
      ...actual.catalogApi,
      contentReview,
    },
  }
})

import ContentTextReviewModal from '../ContentTextReviewModal.vue'

const ModalStub = defineComponent({
  name: 'DfModal',
  props: { open: { type: Boolean, default: false }, title: { type: String, default: '' } },
  emits: ['update:open', 'close'],
  template: `
    <div v-if="open" data-testid="review-modal">
      <button type="button" data-testid="review-close" @click="$emit('update:open', false)">close</button>
      <slot />
    </div>
  `,
})

function mountModal(open = true) {
  const pinia = createPinia()
  setActivePinia(pinia)
  return mount(ContentTextReviewModal, {
    props: { open },
    global: { plugins: [pinia], stubs: { DfModal: ModalStub } },
  })
}

describe('ContentTextReviewModal', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
    contentReview.mockReset()
  })

  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('confirms before discarding a dirty draft and resets state when closed or reopened', async () => {
    const wrapper = mountModal()
    const textarea = wrapper.find('textarea')
    await textarea.setValue('Draft prose')
    expect((wrapper.find('input[type="text"]').element as HTMLInputElement).value).toBe('notes.md')

    await wrapper.find('[data-testid="review-close"]').trigger('click')
    await flushPromises()
    const toast = useToastStore()
    expect(toast.confirmReq?.title).toBe(i18n.global.t('unsavedChangesTitle'))
    expect(wrapper.emitted('update:open')).toBeUndefined()

    toast.settleConfirm(false)
    await flushPromises()
    expect(wrapper.emitted('update:open')).toBeUndefined()

    await wrapper.find('[data-testid="review-close"]').trigger('click')
    await flushPromises()
    toast.settleConfirm(true)
    await flushPromises()
    expect(wrapper.emitted('update:open')?.at(-1)).toEqual([false])

    await wrapper.setProps({ open: false })
    await nextTick()
    await wrapper.setProps({ open: true })
    await nextTick()
    expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toBe('')
    expect((wrapper.find('input[type="text"]').element as HTMLInputElement).value).toBe('notes.md')
    wrapper.unmount()
  })

  it('closes without prompting when the draft is clean and clears stale state on reopen', async () => {
    const wrapper = mountModal()
    await wrapper.find('[data-testid="review-close"]').trigger('click')
    await flushPromises()
    expect(useToastStore().confirmReq).toBeNull()
    expect(wrapper.emitted('update:open')?.at(-1)).toEqual([false])

    await wrapper.setProps({ open: false })
    await wrapper.setProps({ open: true })
    await wrapper.find('textarea').setValue('stale draft')
    await wrapper.setProps({ open: false })
    await nextTick()
    await wrapper.setProps({ open: true })
    await nextTick()
    expect((wrapper.find('textarea').element as HTMLTextAreaElement).value).toBe('')
    wrapper.unmount()
  })
})
