import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { getAccessToken, setAccessToken } from '@/api/client'
import { WorkbenchRequestError } from '../api'
import {
  createBuilderChoicesLoader,
  parseBuilderChoices,
  toPlanOption,
  useBuilderChoices,
} from '../choices'

const RULE = 'dnd2024_srd'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function choicesBody() {
  return {
    ok: true,
    contract_version: 1,
    choices: {
      classes: [
        { ref: 'class:mage', name: 'Mage', summary: 'Arcane caster', source_ref: 'class:mage', automation_level: 'guided' },
        { ref: 'class:fighter', name: 'Fighter' },
      ],
      species: [{ ref: 'species:elf', name: 'Elf', summary: 'Graceful' }],
      backgrounds: [{ ref: 'background:scholar', name: 'Scholar', summary: 'Seeker' }],
    },
  }
}

async function catchError(promise: Promise<unknown>): Promise<WorkbenchRequestError> {
  try {
    await promise
  } catch (err) {
    return err as WorkbenchRequestError
  }
  throw new Error('expected the request to reject')
}

describe('builder choices adapter', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  afterEach(() => {
    localStorage.clear()
  })

  it('parses the three groups and falls back for optional fields', () => {
    const parsed = parseBuilderChoices(choicesBody())
    expect(parsed.classes).toHaveLength(2)
    expect(parsed.classes[0]).toEqual({
      ref: 'class:mage',
      name: 'Mage',
      summary: 'Arcane caster',
      sourceRef: 'class:mage',
      automationLevel: 'guided',
    })
    expect(parsed.classes[1]).toEqual({
      ref: 'class:fighter',
      name: 'Fighter',
      summary: '',
      sourceRef: null,
      automationLevel: null,
    })
    expect(parsed.species[0]?.ref).toBe('species:elf')
    expect(parsed.backgrounds[0]?.name).toBe('Scholar')
  })

  it('drops malformed entries and collapses missing arrays to empty lists', () => {
    const parsed = parseBuilderChoices({
      choices: {
        classes: [{ ref: 'class:ok', name: 'OK' }, { ref: 'class:missing_name' }, { name: 'No Ref' }, 'junk', null],
        species: 'not-an-array',
        backgrounds: [{ ref: ' ', name: 'Blank Ref' }, { ref: 'background:ok', name: 'Fine' }],
      },
    })
    expect(parsed.classes.map((row) => row.ref)).toEqual(['class:ok'])
    expect(parsed.species).toEqual([])
    expect(parsed.backgrounds.map((row) => row.ref)).toEqual(['background:ok'])

    expect(parseBuilderChoices(null).classes).toEqual([])
    expect(parseBuilderChoices('nope').species).toEqual([])
    expect(parseBuilderChoices({ nothing: true }).backgrounds).toEqual([])
  })

  it('posts to builder/choices with language and caches the success per key', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(choicesBody()))
    const loader = createBuilderChoicesLoader({ fetch: fetchMock as unknown as typeof fetch })

    const first = await loader.load(RULE, 'zh-CN')
    expect(first.classes.map((row) => row.ref)).toEqual(['class:mage', 'class:fighter'])
    expect(fetchMock).toHaveBeenCalledTimes(1)

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe(`/api/rules/${RULE}/builder/choices?language=zh-CN`)
    expect(init.method).toBe('POST')
    expect(init.credentials).toBe('include')
    expect(String(init.body)).toBe('{}')
    const headers = init.headers as Headers
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(headers.get('X-TRPG-Confirm')).toBe('true')

    const again = await loader.load(RULE, 'zh-CN', new AbortController().signal)
    expect(again).toBe(first)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('caches separately for each content locale', async () => {
    const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => jsonResponse(choicesBody()))
    const loader = createBuilderChoicesLoader({ fetch: fetchMock as unknown as typeof fetch })
    await loader.load(RULE, 'zh-CN')
    await loader.load(RULE, 'en')
    expect(fetchMock).toHaveBeenCalledTimes(2)
    const urls = fetchMock.mock.calls.map((call) => String(call[0]))
    expect(urls[0]).toContain('language=zh-CN')
    expect(urls[1]).toContain('language=en')
  })

  it('turns an error envelope into a WorkbenchRequestError with code and status', async () => {
    const fetchMock = vi.fn(async () => jsonResponse({ ok: false, error_code: 'invalid_request', error: 'bad request' }, 400))
    const loader = createBuilderChoicesLoader({ fetch: fetchMock as unknown as typeof fetch })
    const err = await catchError(loader.load(RULE, 'zh-CN'))
    expect(err).toBeInstanceOf(WorkbenchRequestError)
    expect(err.code).toBe('invalid_request')
    expect(err.httpStatus).toBe(400)
    expect(err.message).toBe('bad request')

    const legacyFetch = vi.fn(async () => jsonResponse({ ok: false, code: 'rule_not_found' }, 404))
    const legacyLoader = createBuilderChoicesLoader({ fetch: legacyFetch as unknown as typeof fetch })
    const legacyErr = await catchError(legacyLoader.load(RULE, 'zh-CN'))
    expect(legacyErr.code).toBe('rule_not_found')
    expect(legacyErr.httpStatus).toBe(404)
  })

  it('rejects an ok envelope whose choices payload is not an object', async () => {
    const fetchMock = vi.fn(async () => jsonResponse({ ok: true, choices: ['nope'] }))
    const loader = createBuilderChoicesLoader({ fetch: fetchMock as unknown as typeof fetch })
    const err = await catchError(loader.load(RULE, 'zh-CN'))
    expect(err.code).toBe('invalid_response')
    expect(err.httpStatus).toBe(200)
  })

  it('clears the access token and emits df:auth-expired on 401', async () => {
    setAccessToken('secret-token')
    const expired = vi.fn()
    window.addEventListener('df:auth-expired', expired)
    const fetchMock = vi.fn(async () => jsonResponse({ ok: false, error: 'unauthorized' }, 401))
    const loader = createBuilderChoicesLoader({ fetch: fetchMock as unknown as typeof fetch })
    const err = await catchError(loader.load(RULE, 'zh-CN'))
    window.removeEventListener('df:auth-expired', expired)
    expect(err.code).toBe('unauthorized')
    expect(err.httpStatus).toBe(401)
    expect(err.network).toBe(false)
    expect(getAccessToken()).toBe('')
    expect(expired).toHaveBeenCalledTimes(1)
  })

  it('maps aborts to aborted and transport failures to network_error', async () => {
    const controller = new AbortController()
    controller.abort()
    const aborting = vi.fn(async () => {
      const err = new Error('aborted')
      err.name = 'AbortError'
      throw err
    })
    const abortLoader = createBuilderChoicesLoader({ fetch: aborting as unknown as typeof fetch })
    const aborted = await catchError(abortLoader.load(RULE, 'zh-CN', controller.signal))
    expect(aborted.code).toBe('aborted')
    expect(aborted.aborted).toBe(true)

    const failing = vi.fn(async () => {
      throw new TypeError('offline')
    })
    const networkLoader = createBuilderChoicesLoader({ fetch: failing as unknown as typeof fetch })
    const network = await catchError(networkLoader.load(RULE, 'zh-CN'))
    expect(network.code).toBe('network_error')
    expect(network.network).toBe(true)
  })

  it('maps choices to PlanOption and drives status through the composable', async () => {
    const option = toPlanOption({
      ref: 'species:elf',
      name: 'Elf',
      summary: '',
      sourceRef: null,
      automationLevel: null,
    })
    expect(option).toEqual({
      ref: 'species:elf',
      name: 'Elf',
      description: null,
      source_ref: null,
      automation_level: null,
    })

    let fail = true
    const fetchMock = vi.fn(async () => {
      if (fail) throw new TypeError('offline')
      return jsonResponse(choicesBody())
    })
    const loader = createBuilderChoicesLoader({ fetch: fetchMock as unknown as typeof fetch })
    const state = useBuilderChoices(loader, { ruleId: RULE, contentLocale: 'zh-CN' })
    expect(state.status.value).toBe('loading')
    await flushPromises()
    await flushPromises()
    expect(state.status.value).toBe('error')
    expect(state.error.value?.code).toBe('network_error')
    expect(state.choices.value).toBeNull()

    fail = false
    await state.reload()
    expect(state.status.value).toBe('ready')
    expect(state.error.value).toBeNull()
    expect(state.choices.value?.classes).toHaveLength(2)
  })
})
