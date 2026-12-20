import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getAccessToken, setAccessToken } from '@/api/client'
import { WorkbenchRequestError, createWorkbenchApi } from '../api'
import type {
  AbilityRoll,
  CommitRequest,
  EvaluateRequest,
  PlanRequest,
  SheetRequest,
} from '../types.gen'

const RULE = 'dnd2024_srd'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function lastCall(fetchMock: ReturnType<typeof vi.fn>) {
  const call = fetchMock.mock.calls[fetchMock.mock.calls.length - 1]
  const [url, init] = call as [string, RequestInit]
  return { url, init, headers: init.headers as Headers, body: JSON.parse(String(init.body)) as Record<string, unknown> }
}

async function catchError(promise: Promise<unknown>): Promise<WorkbenchRequestError> {
  try {
    await promise
  } catch (err) {
    return err as WorkbenchRequestError
  }
  throw new Error('expected the request to reject')
}

describe('workbench api adapter', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  afterEach(() => {
    localStorage.clear()
  })

  it('sends plan/evaluate/commit/sheet POSTs with JSON headers and parses success envelopes', async () => {
    const fetchMock = vi.fn(async (url: string) => {
      const action = url.split('/').pop()
      return jsonResponse({ ok: true, contract_version: 1, result: { marker: action } })
    })
    const api = createWorkbenchApi(RULE, { fetch: fetchMock as unknown as typeof fetch })

    const planReq: PlanRequest = { mode: 'creation', draft: { name: 'Aria' }, target_level: 1 }
    const plan = await api.plan(planReq)
    expect((plan as unknown as { marker: string }).marker).toBe('plan')
    let call = lastCall(fetchMock)
    expect(call.url).toBe(`/api/rules/${RULE}/workbench/plan`)
    expect(call.init.method).toBe('POST')
    expect(call.init.credentials).toBe('include')
    expect(call.headers.get('Content-Type')).toBe('application/json')
    expect(call.headers.get('X-TRPG-Confirm')).toBe('true')
    expect(call.body).toEqual(planReq)

    const evalReq: EvaluateRequest = { plan_id: 'a'.repeat(64), draft_revision: 2, draft: { name: 'Aria' } }
    await api.evaluate(evalReq)
    call = lastCall(fetchMock)
    expect(call.url).toBe(`/api/rules/${RULE}/workbench/evaluate`)
    expect(call.body).toEqual(evalReq)

    const commitReq: CommitRequest = {
      plan_id: 'a'.repeat(64),
      operation_id: 'wb_1',
      expected_revision: null,
      draft_revision: 2,
      draft: { name: 'Aria' },
    }
    await api.commit(commitReq)
    call = lastCall(fetchMock)
    expect(call.url).toBe(`/api/rules/${RULE}/workbench/commit`)
    expect(call.body).toEqual(commitReq)

    const sheetReq: SheetRequest = { character: { ruleset_character: {} } }
    await api.sheet(sheetReq)
    call = lastCall(fetchMock)
    expect(call.url).toBe(`/api/rules/${RULE}/workbench/sheet`)
    expect(call.body).toEqual(sheetReq)
  })

  it('keeps the full error envelope (code, status, issues, contract_version)', async () => {
    const issues = [{ code: 'draft_invalid', severity: 'error', field: 'class_ref', message: 'Missing class' }]
    const fetchMock = vi.fn(async () => jsonResponse({
      ok: false,
      contract_version: 1,
      error_code: 'draft_not_ready',
      error: 'Draft is not ready',
      issues,
    }, 422))
    const api = createWorkbenchApi(RULE, { fetch: fetchMock as unknown as typeof fetch })
    const err = await catchError(api.commit({
      plan_id: 'a'.repeat(64),
      operation_id: 'wb_1',
      draft_revision: 1,
      draft: {},
    }))
    expect(err).toBeInstanceOf(WorkbenchRequestError)
    expect(err).toBeInstanceOf(Error)
    expect(err.name).toBe('WorkbenchRequestError')
    expect(err.code).toBe('draft_not_ready')
    expect(err.httpStatus).toBe(422)
    expect(err.issues).toEqual(issues)
    expect(err.contractVersion).toBe(1)
    expect(err.network).toBe(false)
    expect(err.aborted).toBe(false)
    expect(err.message).toBe('Draft is not ready')
  })

  it('maps 200 ok:false envelopes and rejects contract drift or malformed bodies', async () => {
    const okFalse = vi.fn(async () => jsonResponse({
      ok: false,
      contract_version: 1,
      error_code: 'stale_revision',
      error: 'Stale',
      issues: [],
    }))
    const api = createWorkbenchApi(RULE, { fetch: okFalse as unknown as typeof fetch })
    const stale = await catchError(api.evaluate({ plan_id: 'a'.repeat(64), draft_revision: 0, draft: {} }))
    expect(stale.code).toBe('stale_revision')
    expect(stale.httpStatus).toBe(200)

    const drift = createWorkbenchApi(RULE, {
      fetch: vi.fn(async () => jsonResponse({ ok: true, contract_version: 2, result: {} })) as unknown as typeof fetch,
    })
    const driftErr = await catchError(drift.plan({ mode: 'creation', draft: {} }))
    expect(driftErr.code).toBe('invalid_response')
    expect(driftErr.contractVersion).toBe(2)

    const noResult = createWorkbenchApi(RULE, {
      fetch: vi.fn(async () => jsonResponse({ ok: true, contract_version: 1 })) as unknown as typeof fetch,
    })
    expect((await catchError(noResult.plan({ mode: 'creation', draft: {} }))).code).toBe('invalid_response')

    const missingOk = createWorkbenchApi(RULE, {
      fetch: vi.fn(async () => jsonResponse({ result: {} })) as unknown as typeof fetch,
    })
    expect((await catchError(missingOk.plan({ mode: 'creation', draft: {} }))).code).toBe('invalid_response')
  })

  it('classifies non-JSON and non-envelope error bodies as invalid_response', async () => {
    const html = new Response('<html>oops</html>', { status: 500 })
    const api = createWorkbenchApi(RULE, { fetch: vi.fn(async () => html) as unknown as typeof fetch })
    const err = await catchError(api.plan({ mode: 'creation', draft: {} }))
    expect(err.code).toBe('invalid_response')
    expect(err.httpStatus).toBe(500)

    const notJson = new Response('plain text', { status: 200 })
    const api2 = createWorkbenchApi(RULE, { fetch: vi.fn(async () => notJson) as unknown as typeof fetch })
    expect((await catchError(api2.plan({ mode: 'creation', draft: {} }))).code).toBe('invalid_response')
  })

  it('maps transport failures to network_error and aborts to aborted', async () => {
    const offline = createWorkbenchApi(RULE, {
      fetch: vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      }) as unknown as typeof fetch,
    })
    const netErr = await catchError(offline.plan({ mode: 'creation', draft: {} }))
    expect(netErr.code).toBe('network_error')
    expect(netErr.network).toBe(true)
    expect(netErr.httpStatus).toBeNull()

    const aborting = createWorkbenchApi(RULE, {
      fetch: vi.fn(async () => {
        const aborted = new Error('aborted')
        aborted.name = 'AbortError'
        throw aborted
      }) as unknown as typeof fetch,
    })
    const abortErr = await catchError(aborting.evaluate({ plan_id: 'a'.repeat(64), draft_revision: 0, draft: {} }))
    expect(abortErr.code).toBe('aborted')
    expect(abortErr.aborted).toBe(true)
    expect(abortErr.httpStatus).toBeNull()
  })

  it('reads the ability_roll from the legacy roll route and handles its legacy error envelope', async () => {
    const record: AbilityRoll = {
      mode: 'rolled',
      roll_id: 'roll_0123456789abcdef',
      formula: '4d6kh3',
      rolls: [],
      values: [16, 14, 13, 12, 10, 8],
    }
    const fetchMock = vi.fn(async () => jsonResponse({
      ok: true,
      rule_id: RULE,
      formula: '4d6kh3',
      rolls: [],
      values: record.values,
      total_sum: 73,
      ability_roll: record,
    }))
    const api = createWorkbenchApi(RULE, { fetch: fetchMock as unknown as typeof fetch })
    const planId = 'b'.repeat(64)
    const roll = await api.roll({ planId })
    expect(roll).toEqual(record)
    let call = lastCall(fetchMock)
    expect(call.url).toBe(`/api/rules/${RULE}/builder/roll-abilities`)
    expect(call.body).toEqual({ plan_id: planId })

    await api.roll()
    call = lastCall(fetchMock)
    expect(call.body).toEqual({})

    // Legacy error envelope only carries `code` (no contract_version / issues).
    const unsupported = createWorkbenchApi(RULE, {
      fetch: vi.fn(async () => jsonResponse({
        ok: false,
        code: 'ability_roll_unsupported',
        error_code: 'ability_roll_unsupported',
        error: 'Nope',
      }, 422)) as unknown as typeof fetch,
    })
    const rollErr = await catchError(unsupported.roll())
    expect(rollErr.code).toBe('ability_roll_unsupported')
    expect(rollErr.httpStatus).toBe(422)
    expect(rollErr.contractVersion).toBeNull()
    expect(rollErr.issues).toEqual([])

    const missingRecord = createWorkbenchApi(RULE, {
      fetch: vi.fn(async () => jsonResponse({ ok: true, values: [] })) as unknown as typeof fetch,
    })
    expect((await catchError(missingRecord.roll())).code).toBe('invalid_response')
  })

  it('clears the access token and emits df:auth-expired on 401', async () => {
    setAccessToken('secret-token')
    expect(getAccessToken()).toBe('secret-token')
    const expired = vi.fn()
    window.addEventListener('df:auth-expired', expired)
    const fetchMock = vi.fn(async () => jsonResponse({ ok: false, error: 'unauthorized' }, 401))
    const api = createWorkbenchApi(RULE, { fetch: fetchMock as unknown as typeof fetch })
    const err = await catchError(api.plan({ mode: 'creation', draft: {} }))
    window.removeEventListener('df:auth-expired', expired)
    expect(err.code).toBe('unauthorized')
    expect(err.httpStatus).toBe(401)
    expect(err.network).toBe(false)
    expect(getAccessToken()).toBe('')
    expect(expired).toHaveBeenCalledTimes(1)
  })
})
