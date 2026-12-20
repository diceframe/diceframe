import { describe, expect, it } from 'vitest'
import { WORKBENCH_CONTRACT_VERSION } from '../types.gen'
import type { CharacterPlan, WorkbenchError, WorkbenchSuccess } from '../types.gen'

describe('workbench contract generated types', () => {
  it('exposes the frozen contract version', () => {
    expect(WORKBENCH_CONTRACT_VERSION).toBe(1)
  })

  it('types success envelopes with a contract-bound result', () => {
    const response: WorkbenchSuccess<CharacterPlan> = {
      ok: true,
      contract_version: 1,
      result: { plan_id: 'p1' } as CharacterPlan,
    }
    const error: WorkbenchError = {
      ok: false,
      contract_version: 1,
      error_code: 'invalid_request',
      error: 'Bad request',
    }
    expect(response.ok).toBe(true)
    expect(response.contract_version).toBe(1)
    expect(error.error_code).toBe('invalid_request')
  })
})
