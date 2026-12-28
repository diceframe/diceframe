import { describe, expect, it, vi } from 'vitest'
import { usePinchPanGesture } from '../usePinchPanGesture'

function ptr(pointerId: number, clientX: number, clientY: number): PointerEvent {
  return { pointerId, clientX, clientY } as PointerEvent
}

describe('usePinchPanGesture', () => {
  it('emits pinch scale and pan deltas when two pointers move apart and cleans up on pointercancel', () => {
    const onPinch = vi.fn()
    const onPinchStart = vi.fn()
    const onPinchEnd = vi.fn()
    const gesture = usePinchPanGesture({ onPinch, onPinchStart, onPinchEnd })

    expect(gesture.trackDown(ptr(1, 0, 0))).toBe(false)
    expect(gesture.isPinching()).toBe(false)

    expect(gesture.trackDown(ptr(2, 100, 0))).toBe(true)
    expect(gesture.isPinching()).toBe(true)
    expect(onPinchStart).toHaveBeenCalledTimes(1)

    expect(gesture.trackMove(ptr(2, 200, 0))).toBe(true)
    expect(onPinch).toHaveBeenCalledTimes(1)
    expect(onPinch.mock.calls[0]?.[0]).toMatchObject({
      scale: 2,
      centerX: 100,
      centerY: 0,
      dx: 50,
      dy: 0,
    })

    // pointercancel releases the second finger and ends pinch mode
    expect(gesture.trackUp(ptr(2, 200, 0))).toBe(false)
    expect(gesture.isPinching()).toBe(false)
    expect(gesture.activeCount()).toBe(1)
    expect(onPinchEnd).toHaveBeenCalledTimes(1)

    gesture.trackUp(ptr(1, 0, 0))
    expect(gesture.activeCount()).toBe(0)
  })
})
