import { computed, ref } from 'vue'
import { describe, expect, it } from 'vitest'
import { useGridBoardCamera } from '../useGridBoardView'

describe('useGridBoardCamera', () => {
  it('allows zooming out to 60% with a centered viewBox and resets cleanly to 100%', () => {
    const width = computed(() => 640)
    const height = computed(() => 480)
    const svgEl = ref<SVGSVGElement | null>(null)
    const cam = useGridBoardCamera(width, height, svgEl)

    cam.zoomBy(0.8)
    expect(cam.zoom.value).toBeCloseTo(0.8, 5)
    expect(cam.zoomPercent.value).toBe('80%')
    expect(cam.currentViewBox.value.w).toBeCloseTo(800, 3)
    expect(cam.currentViewBox.value.h).toBeCloseTo(600, 3)
    expect(cam.panX.value).toBeCloseTo(-80, 3)
    expect(cam.panY.value).toBeCloseTo(-60, 3)

    // Clamps cleanly at 60% minimum zoom
    cam.zoomBy(0.5)
    expect(cam.zoom.value).toBeCloseTo(0.6, 5)
    expect(cam.zoomPercent.value).toBe('60%')

    cam.resetCamera()
    expect(cam.zoom.value).toBe(1)
    expect(cam.panX.value).toBe(0)
    expect(cam.panY.value).toBe(0)
    expect(cam.viewBox.value).toBe('0 0 640 480')
  })

  it('maps client coordinates accurately under letterboxed xMidYMid meet framing', () => {
    const width = computed(() => 640)
    const height = computed(() => 480)
    const fakeSvg = {
      getBoundingClientRect: () => ({
        left: 0,
        top: 0,
        width: 1280,
        height: 480,
        right: 1280,
        bottom: 480,
        x: 0,
        y: 0,
        toJSON: () => ({}),
      }),
    } as unknown as SVGSVGElement
    const svgEl = ref<SVGSVGElement | null>(fakeSvg)
    const cam = useGridBoardCamera(width, height, svgEl)

    // Board 640x480 inside 1280x480 renders at scale 1 with x in [320, 960].
    expect(cam.clientToSvg(320, 0)).toEqual({ x: 0, y: 0 })
    expect(cam.clientToSvg(640, 240)).toEqual({ x: 320, y: 240 })
    expect(cam.clientToSvg(960, 480)).toEqual({ x: 640, y: 480 })
  })
})
