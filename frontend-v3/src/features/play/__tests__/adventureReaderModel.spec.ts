import { describe, expect, it } from 'vitest'
import {
  isRefInCatalog,
  provenanceLabelKey,
  readerBlockOrder,
  readerImages,
  readerTree,
  sharedSourceKey,
  type ReaderCatalog,
} from '../adventureReaderModel'

const catalog: ReaderCatalog = {
  sections: [
    { ref: 'source_section:ch1', id: 'ch1', title: 'Harbor Brief', path: ['Harbor Brief'], parent_ref: null, order: 1, block_count: 2 },
    { ref: 'source_section:logs', id: 'logs', title: 'Keeper Logs', path: ['Harbor Brief', 'Keeper Logs'], parent_ref: 'source_section:ch1', order: 2, block_count: 1 },
  ],
  blocks: [
    { ref: 'source_block:commission', id: 'commission', name: 'Commission', section_ref: 'source_section:ch1', section_path: ['Harbor Brief'], order: 1, chars: 40, provenance_kind: 'authored' },
    { ref: 'source_block:rumor', id: 'rumor', name: 'Oil Rumor', section_ref: 'source_section:ch1', section_path: ['Harbor Brief'], order: 2, chars: 80, provenance_kind: 'extracted' },
    { ref: 'source_block:confession', id: 'confession', name: 'Confession', section_ref: 'source_section:logs', section_path: ['Harbor Brief', 'Keeper Logs'], order: 1, chars: 120, provenance_kind: 'adapted' },
  ],
}

describe('adventure reader model', () => {
  it('derives chapter tree depth and continuous reading order', () => {
    const tree = readerTree(catalog)
    expect(tree).toHaveLength(2)
    expect(tree[1].depth).toBe(1)
    expect(tree[0].block_refs).toEqual(['source_block:commission', 'source_block:rumor'])
    expect(readerBlockOrder(catalog)).toEqual([
      'source_block:commission', 'source_block:rumor', 'source_block:confession',
    ])
    expect(isRefInCatalog(catalog, 'source_block:confession')).toBe(true)
    expect(isRefInCatalog(catalog, 'source_block:other')).toBe(false)
  })

  it('includes only server-revealed handout images', () => {
    const images = readerImages([
      { ref: 'handout:commission_note', name: 'Commission Note', image_url: '/api/games/web%7Cg/adventure-reveals/image?ref=handout%3Acommission_note' },
      { ref: 'handout:hidden_letter', name: 'Hidden Letter', image_url: '' },
      { ref: 'npc:keeper', name: 'Keeper', image_url: '/assets/keeper.png' },
    ], 'scene:tavern')
    expect(images).toHaveLength(1)
    expect(images[0]).toMatchObject({ ref: 'handout:commission_note', scene: 'scene:tavern', kind: 'handout' })
    expect(readerImages(null)).toEqual([])
  })

  it('maps provenance and shared source labels', () => {
    expect(provenanceLabelKey('authored')).toBe('adventureReaderProvenanceAuthored')
    expect(provenanceLabelKey('extracted')).toBe('adventureReaderProvenanceExtracted')
    expect(provenanceLabelKey('adapted')).toBe('adventureReaderProvenanceAdapted')
    expect(provenanceLabelKey(undefined)).toBe('adventureReaderProvenanceUnknown')
    expect(sharedSourceKey('pending-r1-6')).toBe('adventureReaderSharedPending')
    expect(sharedSourceKey('')).toBe('adventureReaderLocalOnly')
  })
})
