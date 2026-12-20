import { describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'

import { useSpellPreview, type SpellPreviewResponse } from '../src/features/rulesets/dnd2024/combat/hud/useSpellPreview'

const FIREBALL_AT = (x: number, y: number) => ({
  type: 'cast_spell', actor_id: 'player:gm', spell_ref: 'spell:fireball',
  slot_level: 3, area_origin: { x, y },
})

/**
 * S0-GEO4 step 3: the card asks "who would this touch" without becoming a
 * second source of truth. Three things have to hold, and all three are about
 * *not* showing an answer that no longer applies.
 */
type SendIntent = (key: string, intent: Record<string, unknown>) => Promise<SpellPreviewResponse>

function setup(overrides: Partial<{
  send: SendIntent
  version: number
  enabled: boolean
  delay: number
}> = {}) {
  const payload = ref<Record<string, unknown> | null>(FIREBALL_AT(5.5, 5.5))
  const version = ref(overrides.version ?? 7)
  const enabled = ref(overrides.enabled ?? true)
  // 显式给 `vi.fn` 签名：不写的话它从"零参默认实现"推断，`calls[0][1]` 就成了
  // 可选参数，类型检查会在断言里报 possibly undefined（CI 抓到过一次）。
  const send = vi.fn<SendIntent>(overrides.send ?? (async () => ({
    ok: true, preview: true, version: 7, result: { affected: ['enemy:goblin-1'] },
  })))
  const preview = useSpellPreview({
    gameKey: ref('web|combat|bot'),
    payload,
    version,
    enabled,
    send,
    describeError: () => '落点距离 200 尺，这个法术最远 150 尺。请把落点挪近些。',
    delay: overrides.delay ?? 20,
  })
  return { payload, version, enabled, send, preview }
}

const settle = async (ms = 60) => {
  await vi.advanceTimersByTimeAsync(ms)
  await nextTick()
}

describe('spell preview', () => {
  it('asks once per quiet period and reads only the server-named list', async () => {
    vi.useFakeTimers()
    const { payload, send, preview } = setup()

    await settle()
    expect(send).toHaveBeenCalledTimes(1)
    // 预览的载荷就是提交的那个，外加 `preview` 与必填的 `expected_version`。
    const [, sent] = send.mock.calls[0]
    expect(sent).toMatchObject({
      preview: true, expected_version: 7, area_origin: { x: 5.5, y: 5.5 },
    })
    // `intent_id` 由组合式函数现生成（同一次预览要能按指纹去重），所以只断言形状。
    expect(typeof sent.intent_id).toBe('string')
    expect(preview.affected).toEqual(['enemy:goblin-1'])

    // 连点几格：只有停下之后那一次算数。
    payload.value = FIREBALL_AT(4.5, 4.5)
    await nextTick()
    payload.value = FIREBALL_AT(4.5, 4.5)
    await nextTick()
    await settle()
    expect(send).toHaveBeenCalledTimes(2)
    vi.useRealTimers()
  })

  it('drops the old list the moment the point moves', async () => {
    vi.useFakeTimers()
    const { payload, preview } = setup()
    await settle()
    expect(preview.affected).toHaveLength(1)

    payload.value = FIREBALL_AT(2.5, 2.5)
    await nextTick()
    // 新答案还没回来：宁可什么都不高亮，也不让环停在上一个落点上。
    expect(preview.affected).toEqual([])
    vi.useRealTimers()
  })

  it('ignores an answer that arrives after a newer question', async () => {
    vi.useFakeTimers()
    const pending: Array<(value: SpellPreviewResponse) => void> = []
    const { payload, preview } = setup({
      send: () => new Promise<SpellPreviewResponse>(resolve => { pending.push(resolve) }),
    })
    await settle()
    expect(pending).toHaveLength(1)

    payload.value = FIREBALL_AT(2.5, 2.5)
    await nextTick()
    await settle()
    expect(pending).toHaveLength(2)

    // 先回的是旧问题，它的名单已经不代表现在这个落点。
    pending[0]!({ ok: true, version: 7, result: { affected: ['enemy:goblin-1'] } })
    await nextTick()
    expect(preview.affected).toEqual([])

    pending[1]!({ ok: true, version: 7, result: { affected: ['enemy:wolf-1'] } })
    await nextTick()
    expect(preview.affected).toEqual(['enemy:wolf-1'])
    vi.useRealTimers()
  })

  it('does not redraw the board with an answer that arrived after the card closed', async () => {
    vi.useFakeTimers()
    const pending: Array<(value: SpellPreviewResponse) => void> = []
    const { payload, preview } = setup({
      send: () => new Promise<SpellPreviewResponse>(resolve => { pending.push(resolve) }),
    })
    await settle()
    expect(pending).toHaveLength(1)

    // 换法术/离开卡面：这一次变化不排新请求，但必须作废在途的那一次——否则
    // 答案回来时序号还是"最新"，金色环会画回一个已经没有落点的卡上。
    payload.value = null
    await nextTick()

    pending[0]!({ ok: true, version: 7, result: { affected: ['enemy:goblin-1'] } })
    await nextTick()
    expect(preview.affected).toEqual([])
    vi.useRealTimers()
  })

  it('does not repaint the ring once a write has taken over', async () => {
    vi.useFakeTimers()
    const pending: Array<(value: SpellPreviewResponse) => void> = []
    const { enabled, preview } = setup({
      send: () => new Promise<SpellPreviewResponse>(resolve => { pending.push(resolve) }),
    })
    await settle()
    expect(pending).toHaveLength(1)

    // 确认施放：预览必须让路，晚到的名单不能盖回正在结算的那一帧。
    enabled.value = false
    await nextTick()

    pending[0]!({ ok: true, version: 7, result: { affected: ['enemy:goblin-1'] } })
    await nextTick()
    expect(preview.affected).toEqual([])
    vi.useRealTimers()
  })

  it('throws away a list computed against an older state version', async () => {
    vi.useFakeTimers()
    const { version, preview } = setup({
      send: async () => ({ ok: true, version: 6, result: { affected: ['enemy:goblin-1'] } }),
    })
    await settle()
    // 这份名单是对 version 6 的局面算的；玩家手里已经是 7，它不作数。
    expect(preview.affected).toEqual([])

    version.value = 6
    await nextTick()
    await settle()
    expect(preview.affected).toEqual(['enemy:goblin-1'])
    vi.useRealTimers()
  })

  it('says why the placement would be refused instead of pretending it is empty', async () => {
    vi.useFakeTimers()
    const { preview, send } = setup({
      send: async () => { throw new Error('area_origin is 200 ft away; the spell reaches 150 ft') },
    })
    await settle()
    expect(send).toHaveBeenCalledTimes(1)
    expect(preview.affected).toEqual([])
    expect(preview.error).toContain('落点距离 200 尺')
    vi.useRealTimers()
  })

  it('routes a refused preview message through describeError', async () => {
    vi.useFakeTimers()
    const { preview } = setup({
      send: async () => ({ ok: false, error: 'another creature occupies that cell' }),
    })
    await settle()
    expect(preview.affected).toEqual([])
    // 服务端用 ok:false 带回来的拒绝原因与抛出的请求错误走同一条本地化路径。
    expect(preview.error).toBe('落点距离 200 尺，这个法术最远 150 尺。请把落点挪近些。')
    vi.useRealTimers()
  })

  it('asks nothing while there is no cast to preview', async () => {
    vi.useFakeTimers()
    const { payload, send, preview } = setup()
    payload.value = null
    await nextTick()
    await settle()
    expect(send).not.toHaveBeenCalled()
    expect(preview.affected).toEqual([])
    vi.useRealTimers()
  })

  it('stays quiet while a write is in flight', async () => {
    vi.useFakeTimers()
    const { enabled, send } = setup()
    enabled.value = false
    await nextTick()
    await settle()
    expect(send).not.toHaveBeenCalled()
    vi.useRealTimers()
  })
})
