import { describe, expect, it } from 'vitest'
import {
  builtinPortraits,
  builtinRule,
  defaultBuiltinPortrait,
  initials,
  resolveBuiltinPortrait,
} from '../portraits'

describe('utils/portraits', () => {
  it('maps supported rules and falls back to freeform_fantasy', () => {
    expect(builtinRule('dnd5e')).toBe('dnd5e')
    expect(builtinRule('dnd5e_en')).toBe('dnd5e')
    expect(builtinRule('unknown_custom_rule')).toBe('freeform_fantasy')
  })

  it('generates 8 builtin portraits with canonical rule:index ids and shared-assets paths', () => {
    const list = builtinPortraits('freeform_coc')
    expect(list).toHaveLength(8)
    expect(list[0]).toMatchObject({
      id: 'freeform_coc:0',
      style: 'realistic',
      image: '/shared-assets/avatars/v3/freeform_coc/realistic-1.jpg',
    })
    expect(list[4]).toMatchObject({
      id: 'freeform_coc:4',
      style: 'anime',
      image: '/shared-assets/avatars/v3/freeform_coc/anime-1.jpg',
    })
  })

  it('resolves explicit builtin portrait id and falls back deterministically by seed', () => {
    const resolved = resolveBuiltinPortrait({ kind: 'builtin', id: 'dnd5e:5' }, 'freeform_wuxia', 'hero')
    expect(resolved.id).toBe('dnd5e:5')
    expect(resolved.image).toBe('/shared-assets/avatars/v3/dnd5e/anime-2.jpg')

    const d1 = defaultBuiltinPortrait('dnd5e', 'hero-1')
    const d2 = defaultBuiltinPortrait('dnd5e', 'hero-1')
    expect(d1.id).toBe(d2.id)
  })

  it('computes initials for CJK and Latin names', () => {
    expect(initials('林风')).toBe('林')
    expect(initials('Aria Vance')).toBe('AR')
    expect(initials('')).toBe('?')
  })
})
