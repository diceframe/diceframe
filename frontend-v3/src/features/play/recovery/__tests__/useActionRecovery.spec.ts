import { ref } from 'vue'
import { beforeEach, describe, expect, it } from 'vitest'
import {
  classifyRecoveryCode,
  clearActionRecovery,
  readActionRecovery,
  useActionRecovery,
  writeActionRecovery,
  type ActionRecoveryIdentity,
} from '../useActionRecovery'

describe('useActionRecovery', () => {
  const identity: ActionRecoveryIdentity = {
    gameKey: 'table-1',
    runId: 'run-1',
    actorId: 'player-a',
    round: 3,
  }

  beforeEach(() => {
    sessionStorage.clear()
  })

  it('persists, restores, and clears draft + recovery snapshots by identity', () => {
    writeActionRecovery(identity, 'Inspect the locked chest', {
      code: 'ROUND_PROCESSING_FAILED',
      message: 'Failed to process round',
      kind: 'editable',
      createdAt: Date.now(),
    })

    const snap = readActionRecovery(identity)
    expect(snap?.draft).toBe('Inspect the locked chest')
    expect(snap?.recovery?.code).toBe('ROUND_PROCESSING_FAILED')

    // Different round must not collide
    expect(readActionRecovery({ ...identity, round: 4 })).toBeNull()

    clearActionRecovery(identity)
    expect(readActionRecovery(identity)).toBeNull()
  })

  it('exposes reactive composable helpers and classifies backend codes', () => {
    const idRef = ref(identity)
    const state = useActionRecovery(idRef)
    expect(state.snapshot.value).toBeNull()

    state.save('Draw my blade', {
      code: 'ROUND_POST_COMMIT_FAILED',
      message: 'Refresh to verify round',
      kind: 'refresh',
      createdAt: Date.now(),
    })
    expect(state.snapshot.value?.draft).toBe('Draw my blade')
    expect(state.snapshot.value?.recovery?.kind).toBe('refresh')

    state.clear()
    expect(state.snapshot.value).toBeNull()

    expect(classifyRecoveryCode('ROUND_PROCESSING_FAILED')).toBe('ROUND_PROCESSING_FAILED')
    expect(classifyRecoveryCode('SOMETHING_ELSE')).toBe('UNKNOWN')
  })
})
