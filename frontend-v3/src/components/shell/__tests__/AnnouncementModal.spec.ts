import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, describe, expect, it } from 'vitest'
import AnnouncementModal from '../AnnouncementModal.vue'
import { i18n } from '@/lib/i18n'

describe('AnnouncementModal', () => {
  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('builds an outline from markdown headings and anchors rendered sections', async () => {
    const markdown = [
      'Intro',
      '',
      '## 荣誉殿堂',
      '',
      '正文内容',
      '',
      '### 领取方式',
      '',
      '说明',
      '',
      '## 使用指引',
      '',
      '更多说明',
    ].join('\n')
    const wrapper = mount(AnnouncementModal, {
      props: { open: true, markdown },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await nextTick()
    await nextTick()

    const outline = document.body.querySelector('[data-testid="announcement-outline"]')
    expect(outline).not.toBeNull()
    const labels = Array.from(outline!.querySelectorAll('button')).map(button => button.textContent?.trim())
    expect(labels).toEqual(['荣誉殿堂', '领取方式', '使用指引'])

    const headings = Array.from(document.body.querySelectorAll('.df-prose h2, .df-prose h3'))
    expect(headings.map(heading => heading.id)).toEqual([
      'announcement-section-0',
      'announcement-section-1',
      'announcement-section-2',
    ])

    wrapper.unmount()
  })

  it('shows empty state without an outline when markdown is empty', async () => {
    const wrapper = mount(AnnouncementModal, {
      props: { open: true, markdown: '' },
      global: { plugins: [i18n] },
      attachTo: document.body,
    })
    await nextTick()
    await nextTick()

    expect(document.body.querySelector('[data-testid="announcement-outline"]')).toBeNull()
    expect(document.body.textContent).toContain(i18n.global.t('none'))
    wrapper.unmount()
  })
})
