import { describe, expect, it } from 'vitest'
import { makePlan } from './helpers'
import {
  abilityErrorIssue,
  abilitiesRequirement,
  cantripsRequirement,
  classSkillsRequirement,
  fighterProjection,
  infoIssue,
  mageDiff,
  mageProjection,
  personaRequirement,
  personaWarningIssue,
  unavailableSpellsProjection,
} from './fixtures'
import {
  bookmarkItems,
  buildBookPages,
  diffCountsByPage,
  issueCountsByPage,
  seenCharacterIdOf,
  seenRevisionKey,
} from '../sheetPages'
import type { Issue } from '../types.gen'

describe('sheetPages book assembly', () => {
  it('groups mage sections into ordered pages and keeps section order', () => {
    const pages = buildBookPages(mageProjection())
    expect(pages.map((page) => page.page)).toEqual(['overview', 'features', 'spells', 'equipment', 'persona'])
    expect(pages[0]?.sections.map((section) => section.id)).toEqual(['identity', 'abilities', 'skills'])
    expect(pages[2]?.sections.map((section) => section.id)).toEqual(['spells'])
  })

  it('omits the spells page when the projection has no spells section', () => {
    const pages = buildBookPages(fighterProjection())
    expect(pages.map((page) => page.page)).toEqual(['overview', 'features', 'equipment', 'persona'])
  })

  it('keeps an unavailable section so its page still gets a bookmark', () => {
    const pages = buildBookPages(unavailableSpellsProjection())
    const spells = pages.find((page) => page.page === 'spells')
    expect(spells).toBeTruthy()
    expect(spells?.sections[0]?.availability).toBe('unavailable')
  })

  it('returns no pages for null or empty projections', () => {
    expect(buildBookPages(null)).toEqual([])
    expect(buildBookPages(undefined)).toEqual([])
    expect(buildBookPages({ sections: [] })).toEqual([])
  })

  it('sums section counts into bookmark items and marks empty pages', () => {
    const items = bookmarkItems(buildBookPages(mageProjection()))
    expect(items).toHaveLength(5)
    const overview = items.find((item) => item.page === 'overview')
    expect(overview).toMatchObject({ filled: 9, total: 11, empty: false, issueCount: 0, newCount: 0 })
    const persona = items.find((item) => item.page === 'persona')
    expect(persona).toMatchObject({ filled: 0, total: 2, empty: true })
  })

  it('takes newCount from the added entries of the diff', () => {
    const projection = mageProjection()
    const diffCounts = diffCountsByPage(projection, mageDiff())
    const items = bookmarkItems(buildBookPages(projection), { diffCounts })
    expect(items.find((item) => item.page === 'spells')?.newCount).toBe(1)
    expect(items.find((item) => item.page === 'overview')?.newCount).toBe(0)
    expect(items.find((item) => item.page === 'equipment')?.newCount).toBe(0)
  })

  it('hides newCount for pages already seen in the current revision', () => {
    const projection = mageProjection()
    const diffCounts = diffCountsByPage(projection, mageDiff())
    const items = bookmarkItems(buildBookPages(projection), { diffCounts, seenPages: ['spells'] })
    expect(items.find((item) => item.page === 'spells')?.newCount).toBe(0)
    const otherSeen = bookmarkItems(buildBookPages(projection), { diffCounts, seenPages: ['overview'] })
    expect(otherSeen.find((item) => item.page === 'spells')?.newCount).toBe(1)
  })

  it('derives seen character keys and revision keys', () => {
    expect(seenCharacterIdOf({ kind: 'card', card_id: ' card-1 ' })).toBe('card-1')
    expect(seenCharacterIdOf({ kind: 'card', card_id: '  ' })).toBeNull()
    expect(seenCharacterIdOf({ kind: 'seat', game_key: 'g1', user_id: 'u1' })).toBe('seat:g1:u1')
    expect(seenCharacterIdOf({ kind: 'seat', game_key: 'g1' })).toBeNull()
    expect(seenCharacterIdOf(null)).toBeNull()
    expect(seenRevisionKey({ projection_revision: 'rev1', expected_revision: 3 })).toBe('rev1:3')
    expect(seenRevisionKey({ projection_revision: 'rev1', expected_revision: null })).toBe('rev1:new')
    expect(seenRevisionKey(undefined)).toBe('')
  })

  it('counts issues per page through requirement ids', () => {
    const plan = makePlan({
      requirements: [
        abilitiesRequirement(),
        cantripsRequirement(),
        classSkillsRequirement(),
        personaRequirement(),
      ],
    })
    const issues: Issue[] = [
      abilityErrorIssue,
      { code: 'option_unavailable', severity: 'warning', requirement_id: 'cantrips' },
    ]
    const counts = issueCountsByPage(plan, issues)
    expect(counts).toEqual({ overview: 1, spells: 1 })
  })

  it('falls back to the draft field when no requirement id is present', () => {
    const plan = makePlan({ requirements: [abilitiesRequirement(), personaRequirement()] })
    const counts = issueCountsByPage(plan, [
      { code: 'draft_invalid', field: 'base_abilities' },
      personaWarningIssue,
    ])
    expect(counts).toEqual({ overview: 1, persona: 1 })
  })

  it('ignores info and unknown issues and counts each issue once', () => {
    const plan = makePlan({ requirements: [cantripsRequirement(), personaRequirement()] })
    const counts = issueCountsByPage(plan, [
      infoIssue,
      { code: 'draft_invalid', field: 'unknown_field' },
      { code: 'persona_over_limit', requirement_id: 'persona', field: 'persona.personality' },
    ])
    expect(counts).toEqual({ persona: 1 })
  })

  it('maps diff entries to pages and ignores unknown sections', () => {
    const projection = mageProjection()
    const counts = diffCountsByPage(projection, {
      entries: [
        ...(mageDiff().entries ?? []),
        { change: 'added', section_id: 'missing_section', entry_id: 'ghost', label: 'Ghost' },
        { change: 'bogus' as 'added', section_id: 'spells', entry_id: 'x', label: 'X' },
      ],
    })
    expect(counts.spells).toEqual({ added: 1, changed: 0, removed: 0 })
    expect(counts.overview).toEqual({ added: 0, changed: 1, removed: 0 })
    expect(counts.equipment).toEqual({ added: 0, changed: 0, removed: 1 })
    expect(counts.features).toBeUndefined()
  })

  it('builds one bookmark per page with a pages label key', () => {
    const items = bookmarkItems(buildBookPages(mageProjection()))
    expect(items.map((item) => item.labelKey)).toEqual([
      'workbenchPages.overview',
      'workbenchPages.features',
      'workbenchPages.spells',
      'workbenchPages.equipment',
      'workbenchPages.persona',
    ])
  })

  it('marks a page with zero total entries as empty', () => {
    const items = bookmarkItems(buildBookPages({
      sections: [{
        id: 'identity',
        kind: 'identity',
        title: 'Identity',
        counts: { filled: 0, empty: 0 },
      }],
    }))
    expect(items[0]).toMatchObject({ filled: 0, total: 0, empty: true })
  })
})
