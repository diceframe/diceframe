import { computed, ref, watch, type ComputedRef, type Ref } from 'vue'
import { apiBlob } from '@/api/client'
import { usePinchPanGesture } from '@/composables/usePinchPanGesture'
import {
  rulesetGameplayApi,
  type TacticalSceneEnvironment,
  type TacticalSceneLightProjection,
} from '@/api/modules/rulesetGameplay'
import { prepareSkin, renderProceduralBattlemapUrl } from '@/features/tactical-scene/proceduralMapRenderer'
import { lightConePath } from './battleView'

export interface MappedSceneLight {
  id: string
  cx: number
  cy: number
  rDim: number
  rBright: number
  maxR: number
  color: string
  dimOpacity: number
  brightOpacity: number
  isCone: boolean
  clipId: string
  conePath: string
}

export function useGridBoardLighting(
  gameKey: () => string,
  boardId: () => string,
  width: ComputedRef<number>,
  height: ComputedRef<number>,
  uid: string,
  ruleId: () => string | undefined = () => undefined,
) {
  const sceneLights = ref<TacticalSceneLightProjection[]>([])
  const sceneEnvironment = ref<TacticalSceneEnvironment | null>(null)
  const sceneDimensions = ref<{ width: number; height: number; offsetX: number; offsetY: number } | null>(null)
  const sceneBackdropUrl = ref('')
  let ownedBackdropObjectUrl = ''
  let sceneSeq = 0

  function clearBackdropUrl(): void {
    if (ownedBackdropObjectUrl) {
      URL.revokeObjectURL(ownedBackdropObjectUrl)
      ownedBackdropObjectUrl = ''
    }
    sceneBackdropUrl.value = ''
  }

  async function resolveSceneBackdrop(
    key: string,
    bg: { source_path?: string; asset_id?: string } | null | undefined,
    seq: number,
  ): Promise<void> {
    clearBackdropUrl()
    if (!bg) return
    const assetId = String(bg.asset_id || '').trim()
    const sourcePath = String(bg.source_path || '').trim()
    if (assetId && key) {
      try {
        const res = await apiBlob(`/games/${encodeURIComponent(key)}/generated-images/${encodeURIComponent(assetId)}`)
        const objUrl = URL.createObjectURL(await res.blob())
        if (seq !== sceneSeq) {
          URL.revokeObjectURL(objUrl)
          return
        }
        ownedBackdropObjectUrl = objUrl
        sceneBackdropUrl.value = objUrl
        return
      } catch {
        // fall back to source_path below
      }
    }
    if (!sourcePath || seq !== sceneSeq) return
    if (sourcePath.startsWith('/api/')) {
      try {
        const res = await apiBlob(sourcePath.slice(4))
        const objUrl = URL.createObjectURL(await res.blob())
        if (seq !== sceneSeq) {
          URL.revokeObjectURL(objUrl)
          return
        }
        ownedBackdropObjectUrl = objUrl
        sceneBackdropUrl.value = objUrl
        return
      } catch {
        return
      }
    }
    if (sourcePath.startsWith('http://') || sourcePath.startsWith('https://') || sourcePath.startsWith('/') || sourcePath.startsWith('data:')) {
      sceneBackdropUrl.value = sourcePath
    }
  }

  watch(
    () => [gameKey(), boardId(), ruleId()] as const,
    async ([key, sceneId]) => {
      const seq = ++sceneSeq
      sceneLights.value = []
      sceneEnvironment.value = null
      sceneDimensions.value = null
      clearBackdropUrl()
      if (!key || !sceneId) return
      try {
        const response = await rulesetGameplayApi.fetchTacticalScene(key, sceneId)
        if (seq !== sceneSeq) return
        const scene = response?.scene
        const lights = Object.values(scene?.placeables?.lights || {})
        sceneLights.value = lights.filter(light => light.hidden !== true)
        sceneEnvironment.value = scene?.environment || null
        if (scene?.dimensions && scene.dimensions.width > 0 && scene.dimensions.height > 0) {
          sceneDimensions.value = {
            width: scene.dimensions.width,
            height: scene.dimensions.height,
            offsetX: scene.dimensions.offset_x || 0,
            offsetY: scene.dimensions.offset_y || 0,
          }
        }
        await resolveSceneBackdrop(key, scene?.background as { source_path?: string; asset_id?: string } | null | undefined, seq)
        if (seq === sceneSeq && !sceneBackdropUrl.value && scene) {
          const proceduralUrl = renderProceduralBattlemapUrl(scene, ruleId())
          if (proceduralUrl) sceneBackdropUrl.value = proceduralUrl
          if (await prepareSkin(scene, ruleId()) && seq === sceneSeq) {
            sceneBackdropUrl.value = renderProceduralBattlemapUrl(scene, ruleId())
          }
        }
      } catch {
        if (seq === sceneSeq) {
          sceneLights.value = []
          sceneEnvironment.value = null
          sceneDimensions.value = null
          clearBackdropUrl()
        }
      }
    },
    { immediate: true },
  )

  const mappedLights = computed<MappedSceneLight[]>(() => {
    const dim = sceneDimensions.value
    if (!dim || !sceneLights.value.length) return []
    const sx = width.value / dim.width
    const sy = height.value / dim.height
    const sr = (sx + sy) / 2
    return sceneLights.value
      .filter(light => light.radius.dim > 0 || light.radius.bright > 0)
      .map((light, index) => {
        const cx = (light.position.x - dim.offsetX) * sx
        const cy = (light.position.y - dim.offsetY) * sy
        const rDim = light.radius.dim * sr
        const rBright = light.radius.bright * sr
        const maxR = Math.max(rDim, rBright, 1)
        const isCone = light.angle > 0 && light.angle < 360
        return {
          id: light.canonical_id,
          cx,
          cy,
          rDim,
          rBright,
          maxR,
          color: light.color || '#ffd27f',
          dimOpacity: 0.16 * Math.min(1, Math.max(0, light.intensity)),
          brightOpacity: 0.32 * Math.min(1, Math.max(0, light.intensity)),
          isCone,
          clipId: `gb-lc-${uid}-${index}`,
          conePath: isCone ? lightConePath(cx, cy, maxR * 1.05, light.rotation, light.angle) : '',
        }
      })
  })

  const darknessOpacity = computed(() => {
    const env = sceneEnvironment.value
    if (!env || env.global_illumination) return 0
    return Math.min(1, Math.max(0, env.darkness)) * 0.55
  })

  function disposeLighting(): void {
    sceneSeq += 1
    clearBackdropUrl()
  }

  return { mappedLights, darknessOpacity, sceneBackdropUrl, disposeLighting }
}

export function useGridBoardCamera(
  width: ComputedRef<number>,
  height: ComputedRef<number>,
  svgEl: Ref<SVGSVGElement | null>,
) {
  const MIN_ZOOM = 0.6
  const MAX_ZOOM = 3.5
  const zoom = ref(1)
  const panX = ref(0)
  const panY = ref(0)

  function clampCamera(nextZoom: number, nextX: number, nextY: number): void {
    const z = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, nextZoom))
    const vw = width.value / z
    const vh = height.value / z
    zoom.value = z
    panX.value = vw >= width.value
      ? (width.value - vw) / 2
      : Math.min(width.value - vw, Math.max(0, nextX))
    panY.value = vh >= height.value
      ? (height.value - vh) / 2
      : Math.min(height.value - vh, Math.max(0, nextY))
  }

  function resetCamera(): void {
    zoom.value = 1
    panX.value = 0
    panY.value = 0
  }

  function zoomBy(factor: number): void {
    const vw = width.value / zoom.value
    const vh = height.value / zoom.value
    const cx = panX.value + vw / 2
    const cy = panY.value + vh / 2
    const nextZ = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom.value * factor))
    clampCamera(nextZ, cx - width.value / nextZ / 2, cy - height.value / nextZ / 2)
  }

  const currentViewBox = computed(() => ({
    x: panX.value,
    y: panY.value,
    w: width.value / zoom.value,
    h: height.value / zoom.value,
  }))

  const viewBox = computed(() => {
    if (zoom.value === 1 && panX.value === 0 && panY.value === 0) {
      return `0 0 ${width.value} ${height.value}`
    }
    const vb = currentViewBox.value
    return `${vb.x.toFixed(2)} ${vb.y.toFixed(2)} ${vb.w.toFixed(2)} ${vb.h.toFixed(2)}`
  })

  const zoomPercent = computed(() => `${Math.round(zoom.value * 100)}%`)

  function meetMetrics(): { scale: number; offsetX: number; offsetY: number } | null {
    const rect = svgEl.value?.getBoundingClientRect()
    if (!rect?.width || !rect.height) return null
    const vb = currentViewBox.value
    if (!vb.w || !vb.h) return null
    const scale = Math.min(rect.width / vb.w, rect.height / vb.h)
    return {
      scale,
      offsetX: rect.left + (rect.width - vb.w * scale) / 2,
      offsetY: rect.top + (rect.height - vb.h * scale) / 2,
    }
  }

  function clientToSvg(clientX: number, clientY: number): { x: number; y: number } | null {
    const m = meetMetrics()
    if (!m) return null
    const vb = currentViewBox.value
    return {
      x: vb.x + (clientX - m.offsetX) / m.scale,
      y: vb.y + (clientY - m.offsetY) / m.scale,
    }
  }

  function zoomAtClient(factor: number, clientX: number, clientY: number, dx = 0, dy = 0): void {
    const m = meetMetrics()
    const nextZ = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom.value * factor))
    if (!m) {
      clampCamera(nextZ, panX.value, panY.value)
      return
    }
    const vb = currentViewBox.value
    const rx = (clientX - m.offsetX) / (vb.w * m.scale)
    const ry = (clientY - m.offsetY) / (vb.h * m.scale)
    const nextW = width.value / nextZ
    const nextH = height.value / nextZ
    const nextPanX = vb.x + rx * vb.w - rx * nextW - (dx / (vb.w * m.scale)) * nextW
    const nextPanY = vb.y + ry * vb.h - ry * nextH - (dy / (vb.h * m.scale)) * nextH
    clampCamera(nextZ, nextPanX, nextPanY)
  }

  function createPinchHandler(onPinchStart?: () => void) {
    return usePinchPanGesture({
      onPinchStart,
      onPinch: ({ scale, centerX, centerY, dx, dy }) => {
        zoomAtClient(scale, centerX, centerY, dx, dy)
      },
    })
  }

  function onWheel(e: WheelEvent): void {
    const nextZ = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom.value * Math.exp(-e.deltaY * 0.002)))
    if (nextZ === zoom.value) return
    e.preventDefault()
    zoomAtClient(Math.exp(-e.deltaY * 0.002), e.clientX, e.clientY)
  }

  return { zoom, panX, panY, clampCamera, resetCamera, zoomBy, zoomAtClient, meetMetrics, clientToSvg, createPinchHandler, currentViewBox, viewBox, zoomPercent, onWheel }
}
