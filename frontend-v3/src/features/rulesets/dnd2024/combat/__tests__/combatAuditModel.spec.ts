import { describe, expect, it } from 'vitest'
import { auditActors, auditCategoryOf, filterAuditEvents, replayEntries } from '../combatAuditModel'

const events = [
  { type: 'dnd2024.combat.started', actor_name: 'GM', summary: 'Combat begins' },
  { type: 'dnd2024.move.completed', actor_name: 'Keeper', summary: 'Moved 20 ft' },
  { type: 'dnd2024.attack.hit', actor_name: 'Keeper', summary: 'Staff hits' },
  { type: 'dnd2024.cover.declared', actor_name: 'Keeper', summary: 'Half cover' },
]

describe('combat audit model', () => {
  it('classifies categories and collects actors', () => {
    expect(auditCategoryOf(events[0])).toBe('system')
    expect(auditCategoryOf(events[1])).toBe('movement')
    expect(auditCategoryOf(events[2])).toBe('attack')
    expect(auditCategoryOf(events[3])).toBe('spatial')
    expect(auditActors(events)).toEqual(['GM', 'Keeper'])
  })

  it('filters by category, actor and query without mutating authoritative events', () => {
    const snapshot = JSON.stringify(events)
    expect(filterAuditEvents(events, { category: 'attack' }).map(e => e.summary)).toEqual(['Staff hits'])
    expect(filterAuditEvents(events, { actor: 'Keeper' })).toHaveLength(3)
    expect(filterAuditEvents(events, { query: 'cover' }).map(e => e.type)).toEqual(['dnd2024.cover.declared'])
    expect(filterAuditEvents(events, { query: 'nothing' })).toEqual([])
    expect(JSON.stringify(events)).toBe(snapshot)
  })

  it('replays chronological sequence with stable indices', () => {
    const reversed = filterAuditEvents(events, { chronological: false })
    expect(reversed[0].type).toBe('dnd2024.cover.declared')
    const replay = replayEntries(filterAuditEvents(events, { chronological: true }))
    expect(replay.map(row => row.seq)).toEqual([1, 2, 3, 4])
    expect(replay[0].event.type).toBe('dnd2024.combat.started')
  })
})
