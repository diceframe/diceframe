import { DOMWrapper, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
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

async function openGuide(guideId: PageGuideId) {
  const wrapper = mountGuide(guideId)
  await wrapper.get('[data-testid="page-guide-toggle"]').trigger('click')
  return wrapper
}

// The popover teleports to <body> so page stacking contexts cannot paint over it.
function bodyEl(selector: string) {
  return new DOMWrapper(document.body.querySelector(selector))
}

function bodyAll(selector: string) {
  return Array.from(document.body.querySelectorAll(selector)).map(el => new DOMWrapper(el))
}

describe('page guide', () => {
  it('describes three controls for every page in every shipped locale', () => {
    for (const locale of SUPPORTED_LOCALES) {
      const copy = pageGuideCopy(locale)
      expect(copy.label.trim()).not.toBe('')
      expect(copy.searchPlaceholder.trim()).not.toBe('')
      expect(copy.noMatches.trim()).not.toBe('')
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

  it('opens the page tasks from the help trigger and closes on Escape', async () => {
    i18n.global.locale.value = 'en'
    const wrapper = mountGuide('library')
    expect(wrapper.find('[data-testid="page-guide-panel"]').exists()).toBe(false)

    await wrapper.get('[data-testid="page-guide-toggle"]').trigger('click')
    expect(wrapper.get('[data-testid="page-guide-toggle"]').attributes('aria-expanded')).toBe('true')
    expect(bodyAll('[data-testid="page-guide-items"] li')).toHaveLength(3)

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await wrapper.vm.$nextTick()
    expect(document.body.querySelector('[data-testid="page-guide-panel"]')).toBeNull()
    expect(wrapper.get('[data-testid="page-guide-toggle"]').attributes('aria-expanded')).toBe('false')
    wrapper.unmount()
  })

  it("searches every workspace's tasks from any page", async () => {
    i18n.global.locale.value = 'zh-CN'
    const wrapper = await openGuide('settings')

    await bodyEl('.page-guide-search').setValue('导入角色卡')
    const items = bodyAll('[data-testid="page-guide-items"] li')
    expect(items.length).toBeGreaterThan(0)
    expect(items[0].text()).toContain('卡库')
    expect(items[0].text()).toContain('角色')

    await bodyEl('.page-guide-search').setValue('不存在的功能')
    expect(document.body.querySelector('[data-testid="page-guide-items"]')).toBeNull()
    expect(bodyEl('.page-guide-panel').text()).toContain('没有匹配的说明')
    wrapper.unmount()
  })

  it('renders the trigger inside the shared page header only when asked', () => {
    const withGuide = mount(ContentPageHeader, {
      props: { kicker: 'LIBRARY', title: 'Content', guideId: 'library' },
      global: { plugins: [i18n] },
    })
    expect(withGuide.find('.content-page-heading-title-row [data-guide-id="library"]').exists()).toBe(true)

    const withoutGuide = mount(ContentPageHeader, {
      props: { kicker: 'LIBRARY', title: 'Content' },
      global: { plugins: [i18n] },
    })
    expect(withoutGuide.find('[data-testid="page-guide"]').exists()).toBe(false)
  })
})