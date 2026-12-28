export interface PinchPoint {
  x: number
  y: number
}

export interface PinchGestureEvent {
  scale: number
  centerX: number
  centerY: number
  dx: number
  dy: number
}

export interface UsePinchPanGestureOptions {
  onPinch: (event: PinchGestureEvent) => void
  onPinchStart?: () => void
  onPinchEnd?: () => void
}

function twoPointMetrics(a: PinchPoint, b: PinchPoint) {
  return {
    dist: Math.hypot(b.x - a.x, b.y - a.y),
    centerX: (a.x + b.x) / 2,
    centerY: (a.y + b.y) / 2,
  }
}

/**
 * Tracks multi-touch pointer positions via Map<pointerId, Point> to drive
 * pinch-to-zoom and two-finger pan without relying on TouchEvents.
 */
export function usePinchPanGesture(options: UsePinchPanGestureOptions) {
  const pointers = new Map<number, PinchPoint>()
  let pinching = false
  let prevDist = 0
  let prevCenter: PinchPoint | null = null

  function seedPinch() {
    const iter = pointers.values()
    const a = iter.next().value
    const b = iter.next().value
    if (!a || !b) return
    const m = twoPointMetrics(a, b)
    prevDist = m.dist
    prevCenter = { x: m.centerX, y: m.centerY }
  }

  function trackDown(e: PointerEvent): boolean {
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
    if (pointers.size >= 2) {
      const started = !pinching
      pinching = true
      seedPinch()
      if (started) options.onPinchStart?.()
      return true
    }
    return false
  }

  function trackMove(e: PointerEvent): boolean {
    if (!pointers.has(e.pointerId)) return false
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
    if (pointers.size < 2) return false
    const iter = pointers.values()
    const a = iter.next().value
    const b = iter.next().value
    if (!a || !b) return false
    const m = twoPointMetrics(a, b)
    if (prevDist > 4 && m.dist > 4 && prevCenter) {
      options.onPinch({
        scale: m.dist / prevDist,
        centerX: m.centerX,
        centerY: m.centerY,
        dx: m.centerX - prevCenter.x,
        dy: m.centerY - prevCenter.y,
      })
    }
    prevDist = m.dist
    prevCenter = { x: m.centerX, y: m.centerY }
    return true
  }

  function trackUp(e?: PointerEvent): boolean {
    if (e) pointers.delete(e.pointerId)
    else pointers.clear()
    if (pointers.size >= 2) {
      seedPinch()
      return true
    }
    prevDist = 0
    prevCenter = null
    if (pinching) {
      pinching = false
      options.onPinchEnd?.()
    }
    return false
  }

  function reset(): void {
    pointers.clear()
    prevDist = 0
    prevCenter = null
    pinching = false
  }

  function isPinching(): boolean {
    return pinching || pointers.size >= 2
  }

  function activeCount(): number {
    return pointers.size
  }

  return {
    trackDown,
    trackMove,
    trackUp,
    reset,
    isPinching,
    activeCount,
  }
}
