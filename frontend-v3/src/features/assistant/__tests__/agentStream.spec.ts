import { afterEach, expect, it, vi } from 'vitest'
import { streamAssistantAgentConfirm } from '../api'

vi.mock('@/api/client', () => ({ authHeaders: () => ({}), buildApiUrl: (url: string) => url, invalidateApiCache: vi.fn() }))

afterEach(() => vi.unstubAllGlobals())

it.each([true, false])('distinguishes SSE completion from a closed socket (done=%s)', async done => {
  const body = 'event: status\ndata: {}\n\n' + (done ? 'event: done\ndata: complete' : '')
  vi.stubGlobal('fetch', vi.fn(async () => new Response(body)))
  const onInterrupted = vi.fn()
  await streamAssistantAgentConfirm('s', 'a', 'd', true, { onDelta: vi.fn(), onInterrupted })
  expect(onInterrupted).toHaveBeenCalledTimes(done ? 0 : 1)
})
