import { beforeEach, describe, expect, it } from 'vitest'
import {
  evaluatePeerEntryVisible,
  refreshPeerEntryVisibility,
  resetPeerEntryVisibilityForTest,
  usePeerEntryVisibility,
} from '../usePeerEntryVisibility'

describe('usePeerEntryVisibility', () => {
  beforeEach(() => {
    resetPeerEntryVisibilityForTest()
  })

  it('evaluates entry_visible strictly fail-closed', () => {
    expect(evaluatePeerEntryVisible({ entry_visible: true })).toBe(true)
    expect(evaluatePeerEntryVisible({ entry_visible: false })).toBe(false)
    expect(evaluatePeerEntryVisible({ entry_visible: 'true' })).toBe(false)
    expect(evaluatePeerEntryVisible({ entry_visible: 1 })).toBe(false)
    expect(evaluatePeerEntryVisible({})).toBe(false)
    expect(evaluatePeerEntryVisible(null)).toBe(false)
    expect(evaluatePeerEntryVisible(undefined)).toBe(false)
  })

  it('starts hidden and becomes visible only when Hub explicitly returns entry_visible === true', async () => {
    const { peerEntryVisible, loaded } = usePeerEntryVisibility()
    expect(peerEntryVisible.value).toBe(false)
    expect(loaded.value).toBe(false)

    const result = await refreshPeerEntryVisibility(async () => ({ ok: true, entry_visible: true }))
    expect(result).toBe(true)
    expect(peerEntryVisible.value).toBe(true)
    expect(loaded.value).toBe(true)
  })

  it('fails closed to false when Hub request rejects or returns non-boolean truthy value', async () => {
    const { peerEntryVisible } = usePeerEntryVisibility()
    await refreshPeerEntryVisibility(async () => ({ entry_visible: true }))
    expect(peerEntryVisible.value).toBe(true)

    await refreshPeerEntryVisibility(async () => { throw new Error('hub offline') }, true)
    expect(peerEntryVisible.value).toBe(false)

    await refreshPeerEntryVisibility(async () => ({ entry_visible: 'true' as unknown as boolean }), true)
    expect(peerEntryVisible.value).toBe(false)
  })
})
