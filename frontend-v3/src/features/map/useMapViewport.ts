import { onBeforeUnmount, onMounted, ref, watch, type ComputedRef, type Ref } from 'vue'
import { usePinchPanGesture } from '@/composables/usePinchPanGesture'
import type { MapData } from './types'

export interface MapFocusPoint {
  x: number
  y: number
}

const MIN_ZOOM = 0.25
const MAX_ZOOM = 8

export function useMapViewport(options: {
  map: ComputedRef<MapData | null | undefined>
  isStaticPreview: ComputedRef<boolean>
  focusPoint: ComputedRef<MapFocusPoint | undefined>
  svgEl: Ref<SVGSVGElement | null>
}) {
  const zoom = ref(1)
  const centerX = ref(0)
  const centerY = ref(0)

  let resetAnim = 0
  let dragging = false
  let moved = false
  let lastX = 0
  let lastY = 0

  function viewportScale(targetZoom = zoom.value): number {
    const nominalSize = 100 / targetZoom
    const rect = options.svgEl.value?.getBoundingClientRect()
    if (!rect?.width || !rect.height) return 100 / nominalSize
    return Math.min(rect.width / nominalSize, rect.height / nominalSize)
  }

  function animateTo(target: { zoom: number; centerX: number; centerY: number }) {
    const start = { zoom: zoom.value, centerX: centerX.value, centerY: centerY.value }
    const startTime = performance.now()
    const duration = 260
    const step = (now: number) => {
      const p = Math.min(1, (now - startTime) / duration)
      const ease = 1 - Math.pow(1 - p, 3)
      zoom.value = start.zoom + (target.zoom - start.zoom) * ease
      centerX.value = start.centerX + (target.centerX - start.centerX) * ease
      centerY.value = start.centerY + (target.centerY - start.centerY) * ease
      if (p < 1) resetAnim = requestAnimationFrame(step)
      else resetAnim = 0
    }
    resetAnim = requestAnimationFrame(step)
  }

  function defaultTarget() {
    const dz = Number(options.map.value?.active_map?.default_view?.zoom)
    const dx = Number(options.map.value?.active_map?.default_view?.x)
    const dy = Number(options.map.value?.active_map?.default_view?.y)
    return {
      zoom: Number.isFinite(dz) ? Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, dz)) : 1,
      centerX: Number.isFinite(dx) ? dx : 0,
      centerY: Number.isFinite(dy) ? dy : 0,
    }
  }

  function resetToDefault(animate = false) {
    if (resetAnim) { cancelAnimationFrame(resetAnim); resetAnim = 0 }
    const target = defaultTarget()
    if (!animate) {
      zoom.value = target.zoom
      centerX.value = target.centerX
      centerY.value = target.centerY
      return
    }
    animateTo(target)
  }

  function resetView(animate = true) {
    if (resetAnim) { cancelAnimationFrame(resetAnim); resetAnim = 0 }
    const target = defaultTarget()
    const focus = options.focusPoint.value
    if (focus) {
      target.centerX = focus.x
      target.centerY = focus.y
    }
    if (!animate) {
      zoom.value = target.zoom
      centerX.value = target.centerX
      centerY.value = target.centerY
      return
    }
    animateTo(target)
  }

  function zoomAtClient(factor: number, clientX?: number, clientY?: number) {
    const next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom.value * factor))
    if (next === zoom.value) return
    const rect = options.svgEl.value?.getBoundingClientRect()
    if (clientX === undefined || clientY === undefined || !rect?.width || !rect.height) {
      zoom.value = next
      return
    }
    const localX = clientX - rect.left - rect.width / 2
    const localY = clientY - rect.top - rect.height / 2
    const scale = viewportScale()
    const mx = centerX.value + localX / scale
    const my = centerY.value + localY / scale
    zoom.value = next
    const nextScale = viewportScale(next)
    centerX.value = mx - localX / nextScale
    centerY.value = my - localY / nextScale
  }

  function zoomBy(factor: number) {
    if (options.isStaticPreview.value) return
    if (resetAnim) { cancelAnimationFrame(resetAnim); resetAnim = 0 }
    zoomAtClient(factor)
  }

  const pinch = usePinchPanGesture({
    onPinchStart: () => {
      dragging = false
      moved = true
    },
    onPinch: ({ scale, centerX: clientX, centerY: clientY, dx, dy }) => {
      if (options.isStaticPreview.value) return
      zoomAtClient(scale, clientX, clientY)
      if (dx || dy) {
        const worldPerPixel = 1 / viewportScale()
        centerX.value -= dx * worldPerPixel
        centerY.value -= dy * worldPerPixel
      }
    },
  })

  function onWheel(e: WheelEvent) {
    if (options.isStaticPreview.value) return
    e.preventDefault()
    zoomAtClient(Math.exp(-e.deltaY * 0.002), e.clientX, e.clientY)
  }

  function onPointerDown(e: PointerEvent) {
    if (options.isStaticPreview.value) return
    try {
      ;(e.currentTarget as SVGSVGElement).setPointerCapture(e.pointerId)
    } catch { /* ignore unsupported pointer capture */ }
    if (pinch.trackDown(e)) return
    dragging = true
    moved = false
    lastX = e.clientX
    lastY = e.clientY
  }

  function onPointerMove(e: PointerEvent) {
    if (pinch.trackMove(e)) return
    if (!dragging) return
    const dx = e.clientX - lastX
    const dy = e.clientY - lastY
    lastX = e.clientX
    lastY = e.clientY
    if (!moved) {
      if (Math.abs(dx) + Math.abs(dy) <= 2) return
      moved = true
    }
    const worldPerPixel = 1 / viewportScale()
    centerX.value -= dx * worldPerPixel
    centerY.value -= dy * worldPerPixel
  }

  function onPointerUp(e?: PointerEvent) {
    pinch.trackUp(e)
    dragging = false
  }

  function wasDragged(): boolean {
    return moved
  }

  watch(
    () => `${options.map.value?.active_map?.id || ''}:${options.map.value?.locations?.length || 0}`,
    () => { pinch.reset(); resetToDefault() },
    { immediate: true },
  )
  watch(options.svgEl, (el, prev) => {
    prev?.removeEventListener('wheel', onWheel)
    el?.addEventListener('wheel', onWheel, { passive: false })
  })
  onMounted(() => {
    options.svgEl.value?.addEventListener('wheel', onWheel, { passive: false })
  })
  onBeforeUnmount(() => {
    pinch.reset()
    if (resetAnim) { cancelAnimationFrame(resetAnim); resetAnim = 0 }
    options.svgEl.value?.removeEventListener('wheel', onWheel)
  })

  return {
    zoom,
    centerX,
    centerY,
    resetToDefault,
    resetView,
    zoomBy,
    onPointerDown,
    onPointerMove,
    onPointerUp,
    wasDragged,
  }
}
