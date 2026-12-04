import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import { SUPPORTED_LOCALES, i18n } from '../src/i18n'
import PageGuide from '../src/components/content/PageGuide.vue'
import ContentPageHeader from '../src/components/content/ContentPageHeader.vue'
import { pageGuideCopy, type PageGuideId } from '../src/features/onboarding/pageGuideCopy'

const GUIDE_IDS: PageGuideId[] = [
  'characters',
  'library',
  'creator',
  'worlds',
  'adventures',
  'modules',
  'lorebook',
  'rules',
  'memory',
  'logs',
  'plugins',
  'settings',
  'create',
]

function mountGuide(guideId: PageGuideId) {
  return mount(PageGuide, {
    props: { guideId },
    global: { plugins: [i18n] },
  })
}

describe('page guide', () => {
  beforeEach(() => {
    localStorage.clear()
    i18n.global.locale.value = 'en'
  })

  it('describes three controls for every page in every shipped locale', () => {
    for (const locale of SUPPORTED_LOCALES) {
      const copy = pageGuideCopy(locale)
      expect(copy.label.trim()).not.toBe('')
      for (const id of GUIDE_IDS) {
        const items = copy.pages[id]
        expect(items, `${locale}/${id}`).toHaveLength(3)
        for (const item of items) {
          expect(item.title.trim(), `${locale}/${id}`).not.toBe('')
          expect(item.text.trim(), `${locale}/${id}`).not.toBe('')
        }
      }
    }
  })

  it('falls back to English for an unknown locale', () => {
    expect(pageGuideCopy('xx')).toBe(pageGuideCopy('en'))
  })

  it('opens by default and remembers a collapsed page', async () => {
    const first = mountGuide('library')
    expect(first.find('[data-testid="page-guide-items"]').isVisible()).toBe(true)

    await first.find('[data-testid="page-guide-toggle"]').trigger('click')

    expect(first.find('[data-testid="page-guide-toggle"]').attributes('aria-expanded')).toBe('false')
    expect(localStorage.getItem('diceframe:page-guide:v1:library')).toBe('0')

    const second = mountGuide('library')
    expect(second.find('[data-testid="page-guide-toggle"]').attributes('aria-expanded')).toBe('false')

    // Collapsing one workspace must not collapse the others.
    expect(mountGuide('settings').find('[data-testid="page-guide-toggle"]').attributes('aria-expanded')).toBe('true')
  })

  it('renders inside the shared page header only when asked', () => {
    const withGuide = mount(ContentPageHeader, {
      props: { kicker: 'LIBRARY', title: 'Content', guideId: 'library' },
      global: { plugins: [i18n] },
    })
    expect(withGuide.find('[data-guide-id="library"]').exists()).toBe(true)

    const withoutGuide = mount(ContentPageHeader, {
      props: { kicker: 'LIBRARY', title: 'Content' },
      global: { plugins: [i18n] },
    })
    expect(withoutGuide.find('[data-testid="page-guide"]').exists()).toBe(false)
  })
})