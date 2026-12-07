// 手势熵：把"按下的那一下"压成一段字节，随 intent 一次提交。
//
// 为什么不做哈希：熵的作用是**因果**（我的手动过这个数），不是保密。服务端用
// 一份每局生成、玩家读不到的 seed 做 HMAC，所以就算这段字节全是零，骰子依然不可预测。
// 于是客户端不需要 sha256，也就不受"必须是安全上下文"的限制——自建局大多跑在
// http://192.168.x.x 上，那里连 crypto.subtle 都没有。要在客户端做哈希，就得手写
// 一份 sha256 或者引一个供应商依赖，为一件本来不需要它的事。
//
// 为什么是定长：服务端只接受 16..64 字节。定长也让"同一段手势"在两次提交里不会因为
// 采样点个数不同而产生长度差异。

/** 采样点上限：每个点 3 字节（dx, dy, dt），加上 8 字节会话 nonce = 32 字节。 */
const MAX_SAMPLES = 8
const SAMPLE_BYTES = 3
const NONCE_BYTES = 8

export type GestureEntropySource = 'gesture' | 'timing'

export interface GestureEntropy {
  /** 十六进制字符串，16..64 字节。 */
  entropy: string
  entropySource: GestureEntropySource
}

let samples: number[] = []
let last: { x: number; y: number; t: number } | null = null
let nonce: Uint8Array | null = null
let detachTracking: (() => void) | null = null

function clampByte(value: number): number {
  const rounded = Math.round(value)
  if (!Number.isFinite(rounded)) return 0
  return Math.max(-128, Math.min(127, rounded)) & 0xff
}

function sessionNonce(): Uint8Array | null {
  if (nonce) return nonce
  const source = globalThis.crypto
  if (!source?.getRandomValues) return null
  nonce = source.getRandomValues(new Uint8Array(NONCE_BYTES))
  return nonce
}

function toHex(bytes: Uint8Array): string {
  let out = ''
  for (const byte of bytes) out += byte.toString(16).padStart(2, '0')
  return out
}

function onPointerMove(event: PointerEvent): void {
  const now = performance.now()
  if (last) {
    samples.push(
      clampByte(event.clientX - last.x),
      clampByte(event.clientY - last.y),
      clampByte(now - last.t),
    )
    // 只留最近若干个点：越靠近按下时刻的手势越能代表"这一下"。
    while (samples.length > MAX_SAMPLES * SAMPLE_BYTES) samples.splice(0, SAMPLE_BYTES)
  }
  last = { x: event.clientX, y: event.clientY, t: now }
}

/**
 * 开始记录指针轨迹。重复调用是幂等的；返回 detach。
 *
 * 挂在 `window` 的捕获阶段并 passive：这份数据只用来产生熵，任何一处
 * `preventDefault` 都不该影响它，它也不该拖慢页面。
 */
export function attachGestureTracking(target?: EventTarget): () => void {
  if (detachTracking) return detachTracking
  const host = target ?? globalThis.window
  if (!host?.addEventListener) return () => {}
  const listener = (event: Event) => onPointerMove(event as PointerEvent)
  host.addEventListener('pointermove', listener, { passive: true })
  detachTracking = () => {
    host.removeEventListener('pointermove', listener)
    detachTracking = null
    last = null
  }
  return detachTracking
}

/** 清空已采集的轨迹（换局、换座位时用），会话 nonce 保留。 */
export function resetGestureTracking(): void {
  samples = []
  last = null
}

/**
 * 进入 / 离开"玩家正在这里按鼠标"的页面。
 *
 * 监听挂在 `window` 上，采样器自己不认识页面边界；而游玩页是被 KeepAlive 保活的，
 * 组件不会卸载。所以进出必须显式成对调用：离开时摘掉监听（在别的工作台里点鼠标
 * 不该继续采样），进入时换一份干净的轨迹（这一段属于当前坐在这里的人）。
 *
 * 重复调用幂等。
 */
export function setGestureTrackingActive(active: boolean, target?: EventTarget): void {
  detachTracking?.()
  detachTracking = null
  if (!active) return
  resetGestureTracking()
  attachGestureTracking(target)
}

/**
 * 生成这一次提交的熵，并**消费**掉已采集的轨迹。
 *
 * - 采到足够的指针轨迹：`gesture`，字节 = nonce ‖ 采样点；
 * - 没采到（键盘提交、无障碍模式、触摸板手势不被识别）：`timing`，
 *   字节 = nonce ‖ 按下时刻。它弱，但因果仍然成立：时间在玩家手里；
 * - 连 `crypto.getRandomValues` 都没有：返回 null，调用方不带熵，
 *   服务端如实标 `server`。绝不伪造一个来源。
 *
 * 采样后清空轨迹：一次提交只代表"刚才这一段手"。不清的话，一次提交之后
 * 玩家不再移动，下一次提交会沿用同一批采样点——那已经不是这一次的手势了。
 */
export function sampleGestureEntropy(): GestureEntropy | null {
  const base = sessionNonce()
  if (!base) return null

  const trail = samples.slice(-MAX_SAMPLES * SAMPLE_BYTES)
  samples = []
  if (trail.length >= MAX_SAMPLES * SAMPLE_BYTES) {
    const bytes = new Uint8Array(NONCE_BYTES + MAX_SAMPLES * SAMPLE_BYTES)
    bytes.set(base, 0)
    trail.forEach((value, index) => {
      bytes[NONCE_BYTES + index] = value
    })
    return { entropy: toHex(bytes), entropySource: 'gesture' }
  }

  const bytes = new Uint8Array(NONCE_BYTES + 8)
  bytes.set(base, 0)
  new DataView(bytes.buffer).setFloat64(NONCE_BYTES, performance.now(), false)
  return { entropy: toHex(bytes), entropySource: 'timing' }
}
