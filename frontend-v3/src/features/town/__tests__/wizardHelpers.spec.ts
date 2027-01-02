import { describe, expect, it } from 'vitest'
import type { DfCharacterCardPreview } from '../types'
import { avatarStatsForOrigin } from '../wizard/wizardConstants'
import {
  buildSprite21PromptText,
  filterDfCardsByQuery,
  resolveDfCardAvatarUrl,
  withSpriteCacheBust,
} from '../wizard/wizardHelpers'

function card(overrides: Partial<DfCharacterCardPreview> = {}): DfCharacterCardPreview {
  return {
    id: 'card-1',
    name: 'Aria',
    roleTitle: 'Innkeeper',
    summary: 'Keeps the old ledger',
    avatarUrl: '',
    ...overrides,
  }
}

describe('town wizard helpers', () => {
  it('adds sprite cache busting only to world asset urls without an existing query', () => {
    expect(withSpriteCacheBust('/shared-assets/town-assets/worlds/a.png')).toBe('/shared-assets/town-assets/worlds/a.png?v=px3')
    expect(withSpriteCacheBust('/v2-assets/town-assets/worlds/a.png')).toBe('/v2-assets/town-assets/worlds/a.png?v=px3')
    expect(withSpriteCacheBust('/shared-assets/town-assets/worlds/a.png?v=1')).toBe('/shared-assets/town-assets/worlds/a.png?v=1')
    expect(withSpriteCacheBust('/api/town/custom-portraits/x.png')).toBe('/api/town/custom-portraits/x.png')
  })

  it('builds the 21-frame sprite prompt with optional extra requirements', () => {
    const plain = buildSprite21PromptText('Hero', '')
    expect(plain).toContain('Character: Hero. Keep identical head-to-body ratio')
    expect(plain).not.toContain('Additional appearance requirements')

    const detailed = buildSprite21PromptText('Hero', 'red scarf')
    expect(detailed).toContain('Character: Hero. Additional appearance requirements: red scarf. Keep identical')
  })

  it('filters DiceFrame character cards by name, role or summary', () => {
    const cards = [
      card({ id: 'a', name: 'Aria', roleTitle: 'Innkeeper' }),
      card({ id: 'b', name: 'Borin', roleTitle: 'Smith', summary: 'Forgemaster of the valley' }),
    ]
    expect(filterDfCardsByQuery(cards, '')).toBe(cards)
    expect(filterDfCardsByQuery(cards, '  ARIA ').map((c) => c.id)).toEqual(['a'])
    expect(filterDfCardsByQuery(cards, 'forgemaster').map((c) => c.id)).toEqual(['b'])
    expect(filterDfCardsByQuery(cards, 'smith').map((c) => c.id)).toEqual(['b'])
  })

  it('resolves a DiceFrame card avatar from direct url, builtin portrait or fallback', () => {
    expect(resolveDfCardAvatarUrl(card({ avatarUrl: '/avatar.png' }), '/fallback.png')).toBe('/avatar.png')
    expect(resolveDfCardAvatarUrl(card({ portrait: { kind: 'builtin', id: 'dnd5e:1' } }), '/fallback.png')).toBe(
      '/shared-assets/avatars/v3/dnd5e/realistic-2.jpg',
    )
    expect(resolveDfCardAvatarUrl(card(), '/fallback.png')).toBe('/fallback.png')
  })

  it('maps player origins to their avatar stats', () => {
    expect(avatarStatsForOrigin('farmer')).toEqual({ perception: 3, insight: 2, persuasion: 2, stealth: 2 })
    expect(avatarStatsForOrigin('merchant')).toEqual({ perception: 2, insight: 3, persuasion: 4, stealth: 1 })
    expect(avatarStatsForOrigin('miner')).toEqual({ perception: 4, insight: 2, persuasion: 1, stealth: 3 })
  })
})
