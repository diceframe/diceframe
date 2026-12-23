import { beforeEach, describe, expect, it } from 'vitest'
import {
  AGENT_THREADS_KEY,
  createStoredThread,
  findLastUserMessageIndex,
  loadStoredThreads,
  persistStoredThreads,
  type StoredThread,
} from '../agentThreads'

describe('agentThreads', () => {
  beforeEach(() => {
    localStorage.removeItem(AGENT_THREADS_KEY)
  })

  it('creates, persists (capped at 30) and loads stored threads', () => {
    const created = createStoredThread('New Session')
    expect(created.title).toBe('New Session')
    expect(created.messages).toEqual([])

    const threads: StoredThread[] = Array.from({ length: 35 }, (_, i) => ({
      id: `th${i}`,
      title: `T${i}`,
      updatedAt: i,
      messages: [],
    }))
    persistStoredThreads(threads)
    const loaded = loadStoredThreads()
    expect(loaded).toHaveLength(30)
    expect(loaded[0]?.id).toBe('th0')
  })

  it('returns an empty list for malformed storage', () => {
    localStorage.setItem(AGENT_THREADS_KEY, '{not-json')
    expect(loadStoredThreads()).toEqual([])
  })

  it('locates the last user message index', () => {
    expect(findLastUserMessageIndex([
      { id: '1', role: 'user', content: 'hi' },
      { id: '2', role: 'assistant', content: 'hey' },
      { id: '3', role: 'user', content: 'again' },
    ])).toBe(2)
    expect(findLastUserMessageIndex([{ id: '1', role: 'assistant', content: 'only' }])).toBe(-1)
  })
})
