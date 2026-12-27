import { describe, expect, it, vi, beforeEach } from 'vitest'
import { ref } from 'vue'
import { ApiError } from '@/api/apiError'
import { isRecoverableAgentSessionError, streamAssistantAgent } from '../api'

function sseResponse(body: string): Response {
  const encoder = new TextEncoder()
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode(body))
      controller.close()
    },
  })
  return new Response(stream, {
    status: 200,
    headers: { 'Content-Type': 'text/event-stream' },
  })
}

describe('DF Agent SSE & HTTP error code propagation and stale session auto-recovery', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    localStorage.clear()
  })

  it('preserves error_code as ApiError from both SSE error events and non-200 JSON responses', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        sseResponse('event: error\ndata: {"code":"AGENT_SESSION_EXPIRED","error_code":"AGENT_SESSION_EXPIRED","error":"会话已过期"}\n\n'),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ ok: false, error_code: 'AGENT_SESSION_BUSY', error: '会话忙' }), {
          status: 409,
          headers: { 'Content-Type': 'application/json' },
        }),
      )

    let sseErr: unknown
    try {
      await streamAssistantAgent([{ role: 'user', content: 'hello' }], 'zh-CN', { onDelta: () => {} }, { sessionId: 'a'.repeat(32) })
    } catch (err) {
      sseErr = err
    }

    expect(sseErr).toBeInstanceOf(ApiError)
    expect((sseErr as ApiError).message).toBe('会话已过期')
    expect((sseErr as ApiError).code).toBe('AGENT_SESSION_EXPIRED')
    expect(isRecoverableAgentSessionError(sseErr)).toBe(true)

    let httpErr: unknown
    try {
      await streamAssistantAgent([{ role: 'user', content: 'hello' }], 'zh-CN', { onDelta: () => {} }, { sessionId: 'a'.repeat(32) })
    } catch (err) {
      httpErr = err
    }

    expect(httpErr).toBeInstanceOf(ApiError)
    expect((httpErr as ApiError).status).toBe(409)
    expect((httpErr as ApiError).code).toBe('AGENT_SESSION_BUSY')
    expect(isRecoverableAgentSessionError(httpErr)).toBe(false)
    expect(isRecoverableAgentSessionError(new ApiError('down', 200, 'MODEL_UNAVAILABLE'))).toBe(false)
  })

  it('auto-recovers expired session once transparently in useCreatorCopilot and clears stale message state', async () => {
    const staleSid = 'a'.repeat(32)
    const freshSid = 'b'.repeat(32)
    localStorage.setItem('df.creator.copilot.session.project-demo', staleSid)

    const sentSessionIds: Array<string | undefined> = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      if (url.includes('/api/assistant/agent/session/')) {
        return new Response(JSON.stringify({ ok: true, session_id: staleSid, status: 'idle', memory: [], receipts: [] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      if (url.includes('/api/assistant/agent/run')) {
        const body = JSON.parse(String(init?.body || '{}')) as { session_id?: string }
        sentSessionIds.push(body.session_id)
        if (body.session_id === staleSid) {
          return sseResponse(
            'event: sources\ndata: {"sources":[{"source":"stale.md","heading":"old"}]}\n\n'
            + 'event: error\ndata: {"code":"AGENT_SESSION_EXPIRED","error_code":"AGENT_SESSION_EXPIRED","error":"当前会话已过期"}\n\n',
          )
        }
        return sseResponse(
          `event: session\ndata: {"session_id":"${freshSid}","seq":1}\n\n`
          + 'event: message\ndata: {"delta":"已恢复并完成回答","seq":2}\n\n'
          + 'event: done\ndata: complete\n\n',
        )
      }
      return new Response('{}', { status: 200 })
    })

    const { useCreatorCopilot } = await import('@/pages/workspace/useCreatorCopilot')
    const copilot = useCreatorCopilot({
      projectId: ref('project-demo'),
      locale: ref('zh-CN'),
    })
    copilot.sessionId.value = staleSid

    await copilot.send('帮我检查一下清单')

    expect(sentSessionIds).toEqual([staleSid, undefined])
    expect(copilot.sessionId.value).toBe(freshSid)
    const last = copilot.messages.value.at(-1)
    expect(last?.error).toBeUndefined()
    expect(last?.sources).toEqual([])
    expect(last?.content).toBe('已恢复并完成回答')
  })

  it('does not silently drop a session that has an uploaded attachment on scope mismatch', async () => {
    const sid = 'd'.repeat(32)
    let runCalls = 0
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('/api/assistant/agent/attachments')) {
        return new Response(JSON.stringify({ ok: true, session_id: sid, chars: 120 }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      if (url.includes('/api/assistant/agent/run')) {
        runCalls += 1
        return sseResponse(
          'event: error\ndata: {"code":"AGENT_SESSION_SCOPE_MISMATCH","error_code":"AGENT_SESSION_SCOPE_MISMATCH","error":"当前会话属于其他作品或页面，请新建对话后再试。"}\n\n',
        )
      }
      return new Response('{}', { status: 200 })
    })

    const { useCreatorCopilot } = await import('@/pages/workspace/useCreatorCopilot')
    const copilot = useCreatorCopilot({
      projectId: ref('project-attach'),
      locale: ref('zh-CN'),
    })
    await copilot.uploadAttachment(new File(['notes'], 'rulebook.md', { type: 'text/markdown' }))
    await copilot.send('读一下刚上传的规则书')

    expect(runCalls).toBe(1)
    expect(copilot.sessionId.value).toBe(sid)
    expect(copilot.messages.value.at(-1)?.error).toContain('其他作品或页面')
  })

  it('does not silently retry non-recoverable errors like MODEL_UNAVAILABLE and surfaces exact message', async () => {
    const sid = 'c'.repeat(32)
    let runCalls = 0
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('/api/assistant/agent/run')) {
        runCalls += 1
        return sseResponse(
          'event: error\ndata: {"code":"MODEL_UNAVAILABLE","error_code":"MODEL_UNAVAILABLE","error":"模型服务暂时不可用，请稍后重试。"}\n\n',
        )
      }
      return new Response('{}', { status: 200 })
    })

    const { useCreatorCopilot } = await import('@/pages/workspace/useCreatorCopilot')
    const copilot = useCreatorCopilot({
      projectId: ref('project-demo2'),
      locale: ref('zh-CN'),
    })
    copilot.sessionId.value = sid

    await copilot.send('你好')

    expect(runCalls).toBe(1)
    expect(copilot.sessionId.value).toBe(sid)
    expect(copilot.messages.value.at(-1)?.error).toBe('模型服务暂时不可用，请稍后重试。')
  })
})
