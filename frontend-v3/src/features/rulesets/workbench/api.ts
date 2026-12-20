import { authHeaders, buildApiUrl, clearAccessToken } from '@/api/client'
import { WORKBENCH_CONTRACT_VERSION } from './types.gen'
import type {
  AbilityRoll,
  CharacterPlan,
  CommitRequest,
  CommitResult,
  EvaluateRequest,
  Evaluation,
  Issue,
  PlanRequest,
  SheetRequest,
  SheetResult,
} from './types.gen'

export interface WorkbenchRequestErrorInit {
  code: string
  httpStatus: number | null
  issues?: Issue[]
  contractVersion?: number | null
  network?: boolean
  aborted?: boolean
  message?: string
}

export class WorkbenchRequestError extends Error {
  code: string
  httpStatus: number | null
  issues: Issue[]
  contractVersion: number | null
  network: boolean
  aborted: boolean

  constructor(init: WorkbenchRequestErrorInit) {
    super(init.message || init.code)
    Object.setPrototypeOf(this, new.target.prototype)
    this.name = 'WorkbenchRequestError'
    this.code = init.code
    this.httpStatus = init.httpStatus
    this.issues = init.issues ?? []
    this.contractVersion = init.contractVersion ?? null
    this.network = init.network ?? false
    this.aborted = init.aborted ?? false
  }
}

export interface RollRequestOptions {
  planId?: string | null
  signal?: AbortSignal
}

export interface WorkbenchApi {
  plan(request: PlanRequest, signal?: AbortSignal): Promise<CharacterPlan>
  evaluate(request: EvaluateRequest, signal?: AbortSignal): Promise<Evaluation>
  commit(request: CommitRequest, signal?: AbortSignal): Promise<CommitResult>
  sheet(request: SheetRequest, signal?: AbortSignal): Promise<SheetResult>
  roll(options?: RollRequestOptions): Promise<AbilityRoll>
}

export interface CreateWorkbenchApiOptions {
  fetch?: typeof fetch
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function parseIssues(raw: unknown): Issue[] {
  return Array.isArray(raw) ? (raw.filter(isRecord) as unknown as Issue[]) : []
}

function parseContractVersion(raw: unknown): number | null {
  return typeof raw === 'number' ? raw : null
}

function toTransportError(err: unknown, signal?: AbortSignal): WorkbenchRequestError {
  const name = isRecord(err) || err instanceof Error ? String((err as { name?: unknown }).name ?? '') : ''
  if (signal?.aborted || name === 'AbortError') {
    return new WorkbenchRequestError({
      code: 'aborted',
      httpStatus: null,
      aborted: true,
      message: 'request aborted',
    })
  }
  const message = err instanceof Error ? err.message : 'network error'
  return new WorkbenchRequestError({
    code: 'network_error',
    httpStatus: null,
    network: true,
    message,
  })
}

function toResponseError(parsed: unknown, httpStatus: number, parseFailed: boolean): WorkbenchRequestError {
  if (!parseFailed && isRecord(parsed)) {
    const errorCode = typeof parsed.error_code === 'string' && parsed.error_code.trim() ? parsed.error_code : ''
    const legacyCode = typeof parsed.code === 'string' && parsed.code.trim() ? parsed.code : ''
    const code = errorCode || legacyCode
    if (code) {
      const message = typeof parsed.error === 'string' && parsed.error ? parsed.error : code
      return new WorkbenchRequestError({
        code,
        httpStatus,
        issues: parseIssues(parsed.issues),
        contractVersion: parseContractVersion(parsed.contract_version),
        message,
      })
    }
  }
  return new WorkbenchRequestError({
    code: 'invalid_response',
    httpStatus,
    message: `HTTP ${httpStatus}`,
  })
}

function invalidResponse(httpStatus: number, message: string): WorkbenchRequestError {
  return new WorkbenchRequestError({ code: 'invalid_response', httpStatus, message })
}

interface PostResult {
  httpOk: boolean
  status: number
  payload: unknown
  parseFailed: boolean
}

async function sendPost(
  fetchImpl: typeof fetch,
  path: string,
  body: unknown,
  signal?: AbortSignal,
): Promise<PostResult> {
  let response: Response
  try {
    response = await fetchImpl(buildApiUrl(path), {
      method: 'POST',
      credentials: 'include',
      headers: authHeaders(undefined, true, 'POST', path),
      body: JSON.stringify(body ?? {}),
      signal,
    })
  } catch (err) {
    throw toTransportError(err, signal)
  }
  if (response.status === 401) {
    clearAccessToken()
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('df:auth-expired'))
    }
    throw new WorkbenchRequestError({
      code: 'unauthorized',
      httpStatus: 401,
      message: 'unauthorized',
    })
  }
  let payload: unknown = null
  let parseFailed = false
  try {
    payload = await response.json()
  } catch {
    parseFailed = true
  }
  return { httpOk: response.ok, status: response.status, payload, parseFailed }
}

function readWorkbenchEnvelope<T>(result: PostResult): T {
  if (!result.httpOk) throw toResponseError(result.payload, result.status, result.parseFailed)
  if (result.parseFailed || !isRecord(result.payload)) {
    throw invalidResponse(result.status, 'invalid response body')
  }
  const parsed = result.payload
  if (parsed.ok !== true) throw toResponseError(parsed, result.status, false)
  const version = parseContractVersion(parsed.contract_version)
  if (version !== WORKBENCH_CONTRACT_VERSION) {
    throw new WorkbenchRequestError({
      code: 'invalid_response',
      httpStatus: result.status,
      contractVersion: version,
      message: `unexpected contract_version: ${String(parsed.contract_version)}`,
    })
  }
  if (!('result' in parsed)) throw invalidResponse(result.status, 'missing result')
  return parsed.result as T
}

export function createWorkbenchApi(
  ruleId: string,
  options: CreateWorkbenchApiOptions = {},
): WorkbenchApi {
  const fetchImpl: typeof fetch = options.fetch ?? ((input, init) => fetch(input, init))
  const base = `/rules/${encodeURIComponent(ruleId)}`

  async function postWorkbench<T>(action: string, body: unknown, signal?: AbortSignal): Promise<T> {
    const result = await sendPost(fetchImpl, `${base}/workbench/${action}`, body, signal)
    return readWorkbenchEnvelope<T>(result)
  }

  return {
    plan: (request, signal) => postWorkbench<CharacterPlan>('plan', request, signal),
    evaluate: (request, signal) => postWorkbench<Evaluation>('evaluate', request, signal),
    commit: (request, signal) => postWorkbench<CommitResult>('commit', request, signal),
    sheet: (request, signal) => postWorkbench<SheetResult>('sheet', request, signal),
    roll: async (rollOptions = {}) => {
      const body = rollOptions.planId ? { plan_id: rollOptions.planId } : {}
      const result = await sendPost(fetchImpl, `${base}/builder/roll-abilities`, body, rollOptions.signal)
      if (!result.httpOk) throw toResponseError(result.payload, result.status, result.parseFailed)
      if (result.parseFailed || !isRecord(result.payload) || result.payload.ok !== true) {
        throw invalidResponse(result.status, 'invalid roll response')
      }
      const record = result.payload.ability_roll
      if (!isRecord(record)) throw invalidResponse(result.status, 'roll response missing ability_roll')
      return record as unknown as AbilityRoll
    },
  }
}
