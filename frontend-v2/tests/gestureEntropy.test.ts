import { afterEach, describe, expect, it, vi } from 'vitest'

/**
 * 采样器的状态（轨迹、nonce、detach）是模块级的，所以每条用例都重新求值模块，
 * 否则上一条用例剩下的指针轨迹会让下一条用例"莫名其妙地"拿到 `gesture`。
 */
async function loadModule() {
  vi.resetModules()
  return import('@/lib/gestureEntropy')
}

/** 采样点上限 8 个、每点 3 字节，加 8 字节会话 nonce。 */
const GESTURE_HEX_LENGTH = (8 + 8 * 3) * 2
/** 无轨迹时是 8 字节 nonce 加一个 float64 时间戳。 */
const TIMING_HEX_LENGTH = (8 + 8) * 2

/** jsdom 的 Event 不带 clientX/clientY，按需补上。 */
function pointerMove(x: number, y: number): Event {
  const event = new Event('pointermove')
  Object.defineProperty(event, 'clientX', { value: x })
  Object.defineProperty(event, 'clientY', { value: y })
  return event
}

/**
 * 第一个采样点只用来定基准（没有上一个点就没有位移），
 * 所以整满一个窗口要 MAX_SAMPLES + 1 次移动。
 */
function trail(host: EventTarget, moves: number): void {
  for (let index = 0; index < moves; index += 1) {
    host.dispatchEvent(pointerMove(index * 7 + 1, index * 3 + 2))
  }
}

afterEach(() => vi.unstubAllGlobals())

describe('gesture entropy sampler', () => {
  it('turns a full pointer trail into one fixed 32-byte block', async () => {
    const { attachGestureTracking, sampleGestureEntropy } = await loadModule()
    const host = new EventTarget()
    const detach = attachGestureTracking(host)

    trail(host, 9)
    const sampled = sampleGestureEntropy()
    detach()

    expect(sampled?.entropySource).toBe('gesture')
    expect(sampled?.entropy).toHaveLength(GESTURE_HEX_LENGTH)
    expect(sampled?.entropy).toMatch(/^[0-9a-f]+$/)
  })

  it('keeps the block size fixed however long the trail grows', async () => {
    const { attachGestureTracking, sampleGestureEntropy } = await loadModule()
    const host = new EventTarget()
    const detach = attachGestureTracking(host)

    trail(host, 40)
    const sampled = sampleGestureEntropy()
    detach()

    // 只保留最近 8 个采样点：越靠近按下时刻的手势越能代表"这一下"。
    expect(sampled?.entropy).toHaveLength(GESTURE_HEX_LENGTH)
  })

  it('clamps wild pointer deltas so one sample stays one byte', async () => {
    const { attachGestureTracking, sampleGestureEntropy } = await loadModule()
    const host = new EventTarget()
    const detach = attachGestureTracking(host)

    for (let index = 0; index < 12; index += 1) {
      host.dispatchEvent(pointerMove(index % 2 === 0 ? 60_000 : -60_000, index * 9_000))
    }
    const sampled = sampleGestureEntropy()
    detach()

    expect(sampled?.entropySource).toBe('gesture')
    expect(sampled?.entropy).toHaveLength(GESTURE_HEX_LENGTH)
  })

  it('falls back to a timing stamp when no pointer ever moved', async () => {
    const { sampleGestureEntropy } = await loadModule()

    const sampled = sampleGestureEntropy()

    // 键盘提交、无障碍模式、触摸板手势不被识别时走到这里。它弱，但因果仍成立：
    // 时间在玩家手里。
    expect(sampled?.entropySource).toBe('timing')
    expect(sampled?.entropy).toHaveLength(TIMING_HEX_LENGTH)
  })

  it('returns null instead of inventing a source without a CSPRNG', async () => {
    vi.stubGlobal('crypto', {})
    const { sampleGestureEntropy } = await loadModule()

    // 服务端会如实标 `server`。这里若返回一段全零字节并自称 `gesture`，
    // 就是在审计里撒谎。
    expect(sampleGestureEntropy()).toBeNull()
  })

  it('stops sampling once detached', async () => {
    const { attachGestureTracking, sampleGestureEntropy } = await loadModule()
    const host = new EventTarget()
    const detach = attachGestureTracking(host)

    detach()
    trail(host, 12)

    expect(sampleGestureEntropy()?.entropySource).toBe('timing')
  })

  it('is idempotent: a second attach reuses the first listener', async () => {
    const { attachGestureTracking } = await loadModule()
    const host = new EventTarget()

    const first = attachGestureTracking(host)
    const second = attachGestureTracking(host)

    expect(second).toBe(first)
    first()
  })

  it('drops the trail on reset but keeps the session nonce', async () => {
    const { attachGestureTracking, resetGestureTracking, sampleGestureEntropy } =
      await loadModule()
    const host = new EventTarget()
    const detach = attachGestureTracking(host)
    const before = sampleGestureEntropy()

    trail(host, 9)
    expect(sampleGestureEntropy()?.entropySource).toBe('gesture')

    resetGestureTracking()
    const after = sampleGestureEntropy()
    detach()

    // 换局/换座位清轨迹，但同一会话的 nonce 不变——熵的差异只该来自手势。
    expect(after?.entropySource).toBe('timing')
    expect(after?.entropy.slice(0, 16)).toBe(before?.entropy.slice(0, 16))
  })

  it('starts and stops as the page is entered and left', async () => {
    const { setGestureTrackingActive, sampleGestureEntropy } = await loadModule()
    const host = new EventTarget()

    setGestureTrackingActive(true, host)
    trail(host, 9)
    expect(sampleGestureEntropy()?.entropySource).toBe('gesture')

    // 保活的页面被切走：组件不会卸载，监听必须自己摘掉，
    // 否则玩家在别的工作台里点鼠标也在采样。
    setGestureTrackingActive(false, host)
    trail(host, 12)
    expect(sampleGestureEntropy()?.entropySource).toBe('timing')

    // 切回来：先换一份干净轨迹，上一次的采样点不能跟着回来。
    setGestureTrackingActive(true, host)
    expect(sampleGestureEntropy()?.entropySource).toBe('timing')
    trail(host, 9)
    expect(sampleGestureEntropy()?.entropySource).toBe('gesture')
    setGestureTrackingActive(false, host)
  })
})
