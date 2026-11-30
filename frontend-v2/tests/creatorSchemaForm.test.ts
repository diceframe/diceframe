import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import {
  applyField, appendArrayItem, getPath, removeArrayItem, setArrayItem, setPath,
} from '@/features/creator/workbench/schema'
import SchemaForm from '@/features/creator/workbench/SchemaForm.vue'

describe('schema helpers', () => {
  it('applyField changes only the declared path and preserves unknown keys', () => {
    const source = { a: 1, check_mechanic: { dice: 'd20', extra: true } }
    const next = applyField(source, 'check_mechanic.dice', 'd6')
    expect(getPath(next, 'check_mechanic.dice')).toBe('d6')
    expect(getPath(next, 'check_mechanic.extra')).toBe(true)
    expect(next.a).toBe(1)
    // original is not mutated
    expect(getPath(source, 'check_mechanic.dice')).toBe('d20')
  })

  it('setPath creates intermediate objects', () => {
    const target: Record<string, unknown> = {}
    setPath(target, 'check_mechanic.critical.success', 20)
    expect(getPath(target, 'check_mechanic.critical.success')).toBe(20)
  })

  it('array add, edit and remove preserve the rest', () => {
    const source = { attributes: [{ key: 'str', name: '力量', note: 'kept' }], extra: 'x' }
    const added = appendArrayItem(source, 'attributes', { key: 'dex', name: '敏捷' })
    expect((getPath(added, 'attributes') as unknown[]).length).toBe(2)
    const edited = setArrayItem(added, 'attributes', 0, { key: 'str', name: '力量', note: 'kept', min: 1 })
    expect(getPath(edited, 'attributes.0.min')).toBe(1)
    expect(getPath(edited, 'attributes.0.note')).toBe('kept')
    const removed = removeArrayItem(edited, 'attributes', 0)
    expect((getPath(removed, 'attributes') as unknown[]).length).toBe(1)
    expect(removed.extra).toBe('x')
  })
})

describe('SchemaForm', () => {
  const descriptor = {
    fields: [{ path: 'dice_system', label: 'Dice', type: 'text' as const }],
    lists: [{ path: 'attributes', label: 'Attributes', keyOf: (item: Record<string, unknown>, i: number) => String(item.key ?? i), blank: () => ({ key: '', name: '' }), fields: [{ path: 'key', label: 'Key', type: 'text' as const }, { path: 'name', label: 'Name', type: 'text' as const }] }],
  }

  it('edits a field and emits the whole object with unknowns preserved', async () => {
    const model = { dice_system: 'd20', combat_model: 'hp_based', attributes: [] }
    const wrapper = mount(SchemaForm, { props: { modelValue: model, descriptor, zh: false } })
    await wrapper.find('input.schema-control').setValue('2d6')
    const emitted = wrapper.emitted('update:modelValue')!.at(-1)![0] as Record<string, unknown>
    expect(emitted.dice_system).toBe('2d6')
    expect(emitted.combat_model).toBe('hp_based')
  })

  it('adds and removes list rows', async () => {
    const model = { dice_system: 'd20', attributes: [] as Record<string, unknown>[] }
    const wrapper = mount(SchemaForm, { props: { modelValue: model, descriptor, zh: false } })
    await wrapper.find('.schema-add').trigger('click')
    const added = wrapper.emitted('update:modelValue')!.at(-1)![0] as { attributes: unknown[] }
    expect(added.attributes.length).toBe(1)
  })

  it('formats an array field to text and parses it back via transforms', async () => {
    const transformDescriptor = {
      fields: [{
        path: 'tags', label: 'Tags', type: 'text' as const,
        format: (value: unknown) => Array.isArray(value) ? value.join('、') : String(value ?? ''),
        parse: (text: string) => text.split(/[,，、]/).map(part => part.trim()).filter(Boolean),
      }],
      lists: [],
    }
    const wrapper = mount(SchemaForm, { props: { modelValue: { tags: ['a', 'b'] }, descriptor: transformDescriptor, zh: false } })
    const input = wrapper.find('input.schema-control')
    expect((input.element as HTMLInputElement).value).toBe('a、b')
    await input.setValue('x、 y, z')
    const emitted = wrapper.emitted('update:modelValue')!.at(-1)![0] as { tags: string[] }
    expect(emitted.tags).toEqual(['x', 'y', 'z'])
  })

  it('renders readonly fields disabled with their value', () => {
    const readonlyDescriptor = {
      fields: [{ path: 'id', label: 'ID', type: 'readonly' as const }],
      lists: [],
    }
    const wrapper = mount(SchemaForm, { props: { modelValue: { id: 'pack-1' }, descriptor: readonlyDescriptor, zh: false } })
    const input = wrapper.find('input.schema-control')
    expect((input.element as HTMLInputElement).disabled).toBe(true)
    expect((input.element as HTMLInputElement).value).toBe('pack-1')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
  })
})