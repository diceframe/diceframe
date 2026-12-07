import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import { SUPPORTED_LOCALES, i18n, type Locale } from '../src/i18n'
import PageGuide from '../src/components/content/PageGuide.vue'
import ContentPageHeader from '../src/components/content/ContentPageHeader.vue'
import { pageGuideCopy, type PageGuideId } from '../src/features/onboarding/pageGuideCopy'
import { setupChecklistCopy } from '../src/features/onboarding/setupChecklistCopy'

/**
 * Interface labels the guides quote. A reader follows these hints literally, so
 * each label has to be spelled the way the interface shows it in that language.
 * Only keys a component really renders belong here: an unused catalog entry
 * is not something the reader can click.
 */
const QUOTED_LABEL_KEYS = [
  'settingsSectionApi', 'aiProviders', 'providerAdd', 'providerSelectModels', 'providerAddAllModels', 'providerSave',
  'settingsSectionModels', 'modelRoleMain', 'modelRoutingSave', 'testConnection',
  'navOverview', 'createAdventure', 'importCharacterCard', 'importTavernCard',
]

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

  it('spells every quoted interface label the way the interface does', () => {
    for (const rawLocale of SUPPORTED_LOCALES) {
      const locale = rawLocale as Locale
      // vue-i18n falls back to English for a missing community key, exactly like the UI does.
      i18n.global.locale.value = locale
      const guide = pageGuideCopy(locale)
      const checklist = setupChecklistCopy(locale)
      expect(checklist.guest.trim(), locale).not.toBe('')
      const text = [
        ...guide.pages.characters, ...guide.pages.settings, ...guide.pages.create,
        ...Object.values(checklist.steps),
      ].map(item => Object.values(item).join(' ')).join('\n')

      for (const key of QUOTED_LABEL_KEYS) {
        const label = i18n.global.t(key)
        expect(text, `${locale}: the guide must quote the label of ${key}`).toContain(label)
      }
    }
  })

  it('starts collapsed and remembers an opened page', async () => {
    const first = mountGuide('library')
    expect(first.find('[data-testid="page-guide-items"]').isVisible()).toBe(false)
    expect(first.find('[data-testid="page-guide-toggle"]').attributes('aria-expanded')).toBe('false')

    await first.find('[data-testid="page-guide-toggle"]').trigger('click')

    expect(first.find('[data-testid="page-guide-toggle"]').attributes('aria-expanded')).toBe('true')
    expect(localStorage.getItem('diceframe:page-guide:v1:library')).toBe('1')

    const second = mountGuide('library')
    expect(second.find('[data-testid="page-guide-toggle"]').attributes('aria-expanded')).toBe('true')

    // Opening one workspace must not open the others.
    expect(mountGuide('settings').find('[data-testid="page-guide-toggle"]').attributes('aria-expanded')).toBe('false')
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
