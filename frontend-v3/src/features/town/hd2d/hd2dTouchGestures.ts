import type * as THREE from 'three'

export interface PointerSample {
  x: number
  y: number
  pointerType: string
}

export interface Hd2dTouchGestureCallbacks {
  onPinchZoom: (zoomMultiplier: number) => void
  onTwoFingerYaw: (deltaMidX: number) => void
  onMultiTouchStart?: () => void
}

export interface Hd2dTouchGestureController {
  readonly activeCount: number
  readonly isMultiTouch: boolean
  onPointerDown: (e: Pick<PointerEvent, 'pointerId' | 'clientX' | 'clientY' | 'pointerType'>) => boolean
  onPointerMove: (e: Pick<PointerEvent, 'pointerId' | 'clientX' | 'clientY' | 'pointerType'>) => boolean
  onPointerUp: (e: Pick<PointerEvent, 'pointerId'>) => { wasMultiTouch: boolean; remaining: number }
  onPointerCancel: (e: Pick<PointerEvent, 'pointerId'>) => void
  reset: () => void
}

/**
 * Multi-touch pointer tracker for the Three.js HD-2D diorama viewport:
 * - Two-finger pinch adjusts camera zoom distance.
 * - Two-finger horizontal drag rotates diorama camera yaw.
 * - Tracks `hadMultiTouch` until all fingers lift so releasing a pinch never triggers a stray tap.
 */
export function createHd2dTouchGestures(callbacks: Hd2dTouchGestureCallbacks): Hd2dTouchGestureController {
  const pointers = new Map<number, PointerSample>()
  let multiTouchActive = false
  let hadMultiTouch = false
  let prevDist = 0
  let prevMidX = 0
  let hasBaseline = false

  function readPair(): [PointerSample, PointerSample] | null {
    if (pointers.size < 2) return null
    const iter = pointers.values()
    const first = iter.next().value
    const second = iter.next().value
    if (!first || !second) return null
    return [first, second]
  }

  function seedBaseline(): void {
    const pair = readPair()
    if (!pair) {
      hasBaseline = false
      prevDist = 0
      return
    }
    const [a, b] = pair
    prevDist = Math.hypot(b.x - a.x, b.y - a.y)
    prevMidX = (a.x + b.x) * 0.5
    hasBaseline = true
  }

  function reset(): void {
    pointers.clear()
    multiTouchActive = false
    hadMultiTouch = false
    prevDist = 0
    prevMidX = 0
    hasBaseline = false
  }

  return {
    get activeCount() {
      return pointers.size
    },
    get isMultiTouch() {
      return multiTouchActive
    },
    onPointerDown(e) {
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY, pointerType: e.pointerType })
      if (pointers.size >= 2) {
        multiTouchActive = true
        hadMultiTouch = true
        seedBaseline()
        callbacks.onMultiTouchStart?.()
        return true
      }
      return multiTouchActive
    },
    onPointerMove(e) {
      if (pointers.has(e.pointerId)) {
        pointers.set(e.pointerId, { x: e.clientX, y: e.clientY, pointerType: e.pointerType })
      }
      const pair = readPair()
      if (!pair) return multiTouchActive
      const [a, b] = pair
      const dist = Math.hypot(b.x - a.x, b.y - a.y)
      const midX = (a.x + b.x) * 0.5
      if (hasBaseline) {
        if (prevDist > 10 && dist > 10) {
          callbacks.onPinchZoom(prevDist / dist)
        }
        const deltaMidX = midX - prevMidX
        if (Math.abs(deltaMidX) > 0.2) {
          callbacks.onTwoFingerYaw(deltaMidX)
        }
      }
      prevDist = dist
      prevMidX = midX
      hasBaseline = true
      return true
    },
    onPointerUp(e) {
      pointers.delete(e.pointerId)
      if (pointers.size < 2) {
        hasBaseline = false
        prevDist = 0
      } else {
        seedBaseline()
      }
      const remaining = pointers.size
      const wasMultiTouch = hadMultiTouch
      if (remaining === 0) {
        multiTouchActive = false
        hadMultiTouch = false
      }
      return { wasMultiTouch, remaining }
    },
    onPointerCancel(e) {
      pointers.delete(e.pointerId)
      hasBaseline = false
      prevDist = 0
      if (pointers.size === 0) {
        multiTouchActive = false
        hadMultiTouch = false
      }
    },
    reset,
  }
}

/** Extract the owning buildingId from Three.js raycast intersections. */
export function findBuildingIdFromHits(hits: THREE.Intersection[]): string {
  for (const h of hits) {
    let cur: THREE.Object3D | null = h.object
    while (cur) {
      if (typeof cur.userData?.buildingId === 'string') {
        return cur.userData.buildingId
      }
      cur = cur.parent
    }
  }
  return ''
}
