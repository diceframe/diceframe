import { describe, expect, it } from 'vitest'
import {
  formatTraceTag,
  isDraftDirty,
  isWorldReadOnly,
  recoveryStatusKey,
  serializeDraft,
} from './lorebookHelpers'
import type { WorldSummary } from '@/api/types'

const fakeT = (key: string) => `tr:${key}`

describe('lorebookHelpers', () => {
  it('formats activation trace rows into readable localized tags without raw JSON', () => {
    const names = new Map([['e1', 'Old Harbor']])
    const tag = formatTraceTag(
      { entry_id: 'e1', final_state: 'included', reason_code: 'keyword' },
      fakeT,
      names,
    )
    expect(tag.entryLabel).toBe('Old Harbor')
    expect(tag.stateLabel).toBe('tr:loreTraceIncluded')
    expect(tag.reasonLabel).toBe('tr:loreReasonKeyword')
    expect(tag.included).toBe(true)
    expect(tag.rawTitle).not.toContain('{')
  })

  it('falls back gracefully for hidden or unknown trace entries', () => {
    const tag = formatTraceTag({ final_state: 'omitted', reason_code: 'hidden' }, fakeT)
    expect(tag.entryLabel).toBe('tr:loreTraceHiddenEntry')
    expect(tag.stateLabel).toBe('tr:loreTraceOmitted')
    expect(tag.reasonLabel).toBe('tr:loreReasonHidden')
    expect(tag.included).toBe(false)
  })

  it('maps recovery operation status to i18n keys', () => {
    expect(recoveryStatusKey('prepared')).toBe('loreRecoveryStatusPrepared')
    expect(recoveryStatusKey('undone')).toBe('loreRecoveryStatusUndone')
    expect(recoveryStatusKey('restored')).toBe('loreRecoveryStatusRestored')
    expect(recoveryStatusKey('applied')).toBe('loreRecoveryStatusApplied')
    expect(recoveryStatusKey('other')).toBe('loreRecoveryStatusUnknown')
  })

  it('identifies built-in / non-user worlds as read-only', () => {
    expect(isWorldReadOnly({ id: 'w1', source: 'builtin' } as unknown as WorldSummary)).toBe(true)
    expect(isWorldReadOnly({ id: 'w2', editable: false } as unknown as WorldSummary)).toBe(true)
    expect(isWorldReadOnly({ id: 'w3', source: 'user', editable: true } as unknown as WorldSummary)).toBe(false)
    expect(isWorldReadOnly(null)).toBe(false)
  })

  it('tracks dirty draft state accurately', () => {
    const draft = { name: 'Tavern', content: 'Cozy' }
    const snap = serializeDraft(draft)
    expect(isDraftDirty(draft, snap)).toBe(false)
    expect(isDraftDirty({ ...draft, content: 'Updated' }, snap)).toBe(true)
    expect(isDraftDirty(null, snap)).toBe(false)
  })
})
