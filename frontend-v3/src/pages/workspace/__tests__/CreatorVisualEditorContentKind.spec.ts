import { mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import CreatorVisualEditor from '../CreatorVisualEditor.vue'
import CreatorSchemaForm from '../studio/CreatorSchemaForm.vue'

vi.mock('@/lib/i18n', () => ({ useAppLocale: () => ({ t: (key: string) => key }) }))

const declarations = {
  declared_contributions: [
    { kind: 'content', content_kind: 'relic', directory: 'data/relics', record_id_field: 'relic_id', keys: ['relic_id', 'uses', 'rarity'], enums: { rarity: ['plain', 'rare'] } },
    { kind: 'content', content_kind: 'faction', directory: 'data/factions', record_id_field: 'faction_id', keys: ['faction_id', 'visible', 'name'] },
  ],
}

it.each([
  ['data/relics/a.json', { relic_id: 'amber', uses: 3, rarity: 'plain', internal: false }, ['uses', 'rarity']],
  ['data/factions/sub/b.json', { faction_id: 'frost', name: 'Frost', visible: true, internal: true }, ['visible', 'name']],
] as const)('uses declaration fields at %s and preserves source-only fields', (filePath, source, paths) => {
  const wrapper = mount(CreatorVisualEditor, {
    props: { filePath, modelValue: JSON.stringify(source), manifestContent: JSON.stringify(declarations) },
  })
  const form = wrapper.getComponent(CreatorSchemaForm)
  expect(form.props('descriptor').fields.map(field => field.path)).toEqual(paths)
  if (filePath.includes('relics')) {
    expect(form.props('descriptor').fields[1]?.options).toEqual([
      { value: 'plain', label: 'plain' }, { value: 'rare', label: 'rare' },
    ])
  }

  form.vm.$emit('update:modelValue', { ...source, [paths[0]]: filePath.includes('relics') ? 4 : false })
  expect(JSON.parse(wrapper.emitted('update:modelValue')?.[0]?.[0] as string)).toEqual({
    ...source, [paths[0]]: filePath.includes('relics') ? 4 : false,
  })
})
