import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import BuilderPreviewSidebar from '../BuilderPreviewSidebar.vue'
import { useAppLocale } from '@/lib/i18n'
import type { CharacterSheetProjection } from '@/features/rulesets/workbench'

function projection(): CharacterSheetProjection {
  return {
    sections: [
      {
        id: 'identity',
        kind: 'identity',
        title: 'Identity',
        counts: { filled: 1, empty: 0 },
        entries: [{ id: 'name', label: 'Name', value: 'Mira' }],
      },
      {
        id: 'spells',
        kind: 'spells',
        title: 'Spells',
        counts: { filled: 1, empty: 0 },
        entries: [{ id: 'spell:fire_bolt', label: 'Fire Bolt', value: 'Cantrip' }],
      },
    ],
  }
}

describe('BuilderPreviewSidebar', () => {
  beforeEach(() => {
    useAppLocale().locale.value = 'zh-CN'
  })

  it('renders the read-only sheet manual in compact mode and switches pages from its bookmarks', async () => {
    const wrapper = mount(BuilderPreviewSidebar, {
      props: { sheet: projection(), isReady: true, evaluationStatus: 'fresh', issueCount: 0 },
    })
    expect(wrapper.find('[data-testid="builder-preview-sidebar"]').exists()).toBe(true)
    const manual = wrapper.find('[data-testid="sheet-manual"]')
    expect(manual.exists()).toBe(true)
    expect(manual.attributes('data-compact')).toBe('true')
    expect(wrapper.find('[data-page="overview"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="sheet-entry-name"]').element.tagName).toBe('DIV')

    await wrapper.find('[data-testid="sheet-bookmark-spells"]').trigger('click')
    await nextTick()
    expect(wrapper.find('[data-page="spells"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="sheet-entry-spell:fire_bolt"]').text()).toContain('Fire Bolt')
  })

  it('shows the loading placeholder while the first evaluation is pending', () => {
    const { t } = useAppLocale()
    const wrapper = mount(BuilderPreviewSidebar, {
      props: { sheet: null, isReady: false, evaluationStatus: 'pending', issueCount: 2 },
    })
    expect(wrapper.find('[data-testid="sheet-manual"]').exists()).toBe(false)
    expect(wrapper.text()).toContain(t('loading'))
  })

  it('shows the placeholder when the projection has no filled entries', () => {
    const { t } = useAppLocale()
    const empty: CharacterSheetProjection = {
      sections: [{
        id: 'identity',
        kind: 'identity',
        title: 'Identity',
        counts: { filled: 0, empty: 0 },
        entries: [],
      }],
    }
    const emptyWrapper = mount(BuilderPreviewSidebar, {
      props: { sheet: empty, isReady: false, evaluationStatus: 'fresh', issueCount: 0 },
    })
    expect(emptyWrapper.find('[data-testid="sheet-manual"]').exists()).toBe(false)
    expect(emptyWrapper.text()).toContain(t('builderPreviewPlaceholder'))

    const nullWrapper = mount(BuilderPreviewSidebar, {
      props: { sheet: null, isReady: false, evaluationStatus: 'fresh', issueCount: 0 },
    })
    expect(nullWrapper.find('[data-testid="sheet-manual"]').exists()).toBe(false)
    expect(nullWrapper.text()).toContain(t('builderPreviewPlaceholder'))
  })
})
