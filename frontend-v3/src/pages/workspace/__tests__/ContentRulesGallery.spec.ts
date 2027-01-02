import { mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import ContentRulesGallery from '../ContentRulesGallery.vue'

vi.mock('@/lib/i18n', () => ({ useAppLocale: () => ({ locale: { value: 'en' }, t: (key: string) => key }) }))
vi.mock('@/lib/theme', () => ({ useThemeState: () => ({ resolveCoverUrl: () => '/cover.png' }) }))

it('keeps the rule artwork behind theme-aware text and actions', async () => {
  const rule = { rule_id: 'sample', rule_name: 'Sample', custom: true }
  const page = mount(ContentRulesGallery, { props: { filteredRules: [rule], gameplays: [], rulesSubTab: 'rules' } })
  expect(page.get('article').classes()).not.toContain('df-on-media')
  expect(page.get('strong').classes()).toContain('text-[var(--text-primary)]')
  expect(page.get('p').classes()).toContain('text-[var(--text-secondary)]')
  await page.get('[aria-label="edit"]').trigger('click')
  expect(page.emitted('edit')).toEqual([[rule]])
  page.unmount()
})
