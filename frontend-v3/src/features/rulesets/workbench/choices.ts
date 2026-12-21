import {
  getCurrentInstance,
  onBeforeUnmount,
  ref,
  toValue,
  watchEffect,
  type MaybeRefOrGetter,
  type Ref,
} from 'vue'
import { authHeaders, buildApiUrl, clearAccessToken } from '@/api/client'
import { WorkbenchRequestError } from './api'
import type { ContentLocale } from './draft'
import type { AutomationLevel, Issue, PlanOption } from './types.gen'

export interface BuilderChoiceOption {
  ref: string
  name: string
  summary: string
  sourceRef: string | null
  automationLevel: AutomationLevel | null
}

export interface BuilderChoices {
  classes: BuilderChoiceOption[]
  species: BuilderChoiceOption[]
  backgrounds: BuilderChoiceOption[]
}

export type BuilderChoicesStatus = 'idle' | 'loading' | 'ready' | 'error'

export interface BuilderChoicesLoaderOptions {
  fetch?: typeof fetch
}

export interface BuilderChoicesLoader {
  load(ruleId: string, contentLocale: ContentLocale, signal?: AbortSignal): Promise<BuilderChoices>
}

export interface BuilderChoicesSource {
  ruleId: MaybeRefOrGetter<string>
  contentLocale: MaybeRefOrGetter<ContentLocale>
}

export interface UseBuilderChoicesResult {
  choices: Ref<BuilderChoices | null>
  status: Ref<BuilderChoicesStatus>
  error: Ref<WorkbenchRequestError | null>
  reload(): Promise<void>
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function isAutomationLevel(value: unknown): value is AutomationLevel {
  return value === 'deterministic' || value === 'guided' || value === 'reference'
}

function parseChoiceOption(raw: unknown): BuilderChoiceOption | null {
  if (!isRecord(raw)) return null
  const ref = typeof raw.ref === 'string' && raw.ref.trim() ? raw.ref : ''
  const name = typeof raw.name === 'string' && raw.name.trim() ? raw.name : ''
  if (!ref || !name) return null
  return {
    ref,
    name,
    summary: typeof raw.summary === 'string' ? raw.summary : '',
    sourceRef: typeof raw.source_ref === 'string' && raw.source_ref ? raw.source_ref : null,
    automationLevel: isAutomationLevel(raw.automation_level) ? raw.automation_level : null,
  }
}

function parseChoiceGroup(raw: unknown): BuilderChoiceOption[] {
  if (!Array.isArray(raw)) return []
  const rows: BuilderChoiceOption[] = []
  for (const row of raw) {
    const parsed = parseChoiceOption(row)
    if (parsed) rows.push(parsed)
  }
  return rows
}

/** Fail-open parser: malformed groups collapse to empty lists, malformed entries are dropped. */
export function parseBuilderChoices(raw: unknown): BuilderChoices {
  const source = isRecord(raw) && isRecord(raw.choices) ? raw.choices : isRecord(raw) ? raw : {}
  return {
    classes: parseChoiceGroup(source.classes),
    species: parseChoiceGroup(source.species),
    backgrounds: parseChoiceGroup(source.backgrounds),
  }
}

export function toPlanOption(choice: BuilderChoiceOption): PlanOption {
  return {
    ref: choice.ref,
    name: choice.name,
    description: choice.summary || null,
    source_ref: choice.sourceRef,
    automation_level: choice.automationLevel,
  }
}

function parseIssues(raw: unknown): Issue[] {
  return Array.isArray(raw) ? (raw.filter(isRecord) as unknown as Issue[]) : []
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
  return new WorkbenchRequestError({
    code: 'network_error',
    httpStatus: null,
    network: true,
    message: err instanceof Error ? err.message : 'network error',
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
        contractVersion: typeof parsed.contract_version === 'number' ? parsed.contract_version : null,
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

/**
 * `/builder/choices` adapter. Successes are cached per `ruleId::contentLocale`
 * (the route sits behind the builder rate-limit bucket); failures are not.
 */
export function createBuilderChoicesLoader(options: BuilderChoicesLoaderOptions = {}): BuilderChoicesLoader {
  const fetchImpl: typeof fetch = options.fetch ?? ((input, init) => fetch(input, init))
  const cache = new Map<string, BuilderChoices>()

  async function request(
    ruleId: string,
    contentLocale: ContentLocale,
    signal?: AbortSignal,
  ): Promise<BuilderChoices> {
    const path = `/rules/${encodeURIComponent(ruleId)}/builder/choices?language=${encodeURIComponent(contentLocale)}`
    let response: Response
    try {
      response = await fetchImpl(buildApiUrl(path), {
        method: 'POST',
        credentials: 'include',
        headers: authHeaders(undefined, true, 'POST', path),
        body: '{}',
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
    if (!response.ok) throw toResponseError(payload, response.status, parseFailed)
    if (parseFailed || !isRecord(payload)) {
      throw invalidResponse(response.status, 'invalid response body')
    }
    if (payload.ok !== true) throw toResponseError(payload, response.status, false)
    if (!isRecord(payload.choices)) {
      throw invalidResponse(response.status, 'invalid builder choices payload')
    }
    return parseBuilderChoices(payload.choices)
  }

  async function load(
    ruleId: string,
    contentLocale: ContentLocale,
    signal?: AbortSignal,
  ): Promise<BuilderChoices> {
    const key = `${ruleId}::${contentLocale}`
    const cached = cache.get(key)
    if (cached) return cached
    const parsed = await request(ruleId, contentLocale, signal)
    cache.set(key, parsed)
    return parsed
  }

  return { load }
}

/** Reactive wrapper: loads once per `(ruleId, contentLocale)`, aborts in-flight work on change/unmount. */
export function useBuilderChoices(
  loader: BuilderChoicesLoader,
  source: BuilderChoicesSource,
): UseBuilderChoicesResult {
  const choices = ref<BuilderChoices | null>(null)
  const status = ref<BuilderChoicesStatus>('idle')
  const error = ref<WorkbenchRequestError | null>(null)
  let controller: AbortController | null = null
  let active = true

  async function load(): Promise<void> {
    controller?.abort()
    const current = new AbortController()
    controller = current
    const ruleId = toValue(source.ruleId)
    const contentLocale = toValue(source.contentLocale)
    status.value = 'loading'
    error.value = null
    try {
      const result = await loader.load(ruleId, contentLocale, current.signal)
      if (!active || controller !== current) return
      choices.value = result
      status.value = 'ready'
    } catch (err) {
      if (!active || controller !== current) return
      const failure = err instanceof WorkbenchRequestError
        ? err
        : new WorkbenchRequestError({
            code: 'unknown',
            httpStatus: null,
            message: err instanceof Error ? err.message : 'builder choices failed',
          })
      if (failure.aborted) return
      error.value = failure
      status.value = 'error'
    }
  }

  const stop = watchEffect(() => {
    void toValue(source.ruleId)
    void toValue(source.contentLocale)
    void load()
  })

  if (getCurrentInstance()) {
    onBeforeUnmount(() => {
      active = false
      controller?.abort()
      stop()
    })
  }

  return {
    choices,
    status,
    error,
    reload: () => {
      return load()
    },
  }
}
