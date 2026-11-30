import { describe, expect, it } from 'vitest'
import { descriptorFromValue, schemaToDescriptor } from '@/features/creator/workbench/derive'

describe('descriptorFromValue', () => {
  it('turns scalars into fields, hides internal keys, flattens nested objects', () => {
    const value = { id: 'x', kind: 'npc', name: '向导', summary: '示例', stats: { hp: 10, brave: true } }
    const d = descriptorFromValue(value, { zh: false })
    const paths = d.fields.map(field => field.path)
    expect(paths).toContain('name')
    expect(paths).toContain('summary')
    expect(paths).toContain('stats.hp')
    expect(d.fields.find(field => field.path === 'stats.hp')!.type).toBe('number')
    expect(d.fields.find(field => field.path === 'stats.brave')!.type).toBe('toggle')
    expect(paths).not.toContain('id')
    expect(paths).not.toContain('kind')
  })

  it('shows a newly added field automatically (format change needs no code)', () => {
    const before = Object.keys(descriptorFromValue({ name: 'a' }).fields.map(() => ({}))).length
    expect(before).toBeDefined()
    const after = descriptorFromValue({ name: 'a', role: '守夜人' })
    expect(after.fields.map(field => field.path)).toContain('role')
  })

  it('renders a string array as a comma field and object arrays as lists', () => {
    const value = {
      name: '灯',
      tags: ['灯塔', '灯'],
      attributes: [{ key: 'str', name: '力量', min: 1, max: 20 }],
    }
    const d = descriptorFromValue(value, { zh: false })
    const tags = d.fields.find(field => field.path === 'tags')!
    expect(tags.parse?.('a, b')).toEqual(['a', 'b'])
    expect(d.lists.map(list => list.path)).toContain('attributes')
    expect(d.lists[0].fields.map(field => field.path)).toEqual(['key', 'name', 'min', 'max'])
    expect(d.lists[0].fields.find(field => field.path === 'min')!.type).toBe('number')
  })
})

describe('schemaToDescriptor', () => {
  it('maps enum to a select and array-of-object to a list', () => {
    const schema = {
      type: 'object',
      properties: {
        dice: { enum: ['d20', 'd100'] },
        attributes: { type: 'array', items: { type: 'object', properties: { key: { type: 'string' }, min: { type: 'number' } } } },
      },
    }
    const d = schemaToDescriptor(schema, { zh: false })
    expect(d.fields[0].type).toBe('select')
    expect(d.fields[0].options?.map(option => option.value)).toEqual(['d20', 'd100'])
    expect(d.lists[0].path).toBe('attributes')
    expect(d.lists[0].fields.find(field => field.path === 'min')!.type).toBe('number')
  })
})