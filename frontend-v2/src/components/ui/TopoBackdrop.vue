<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useTheme } from '@/composables/useTheme'

/**
 * Living topographic contour backdrop: faint accent contour lines traced from a
 * lightweight 3D value-noise field (~18fps). Automatically pauses when the tab
 * is hidden, when low-effects mode is active, or under prefers-reduced-motion.
 */
const canvasRef = ref<HTMLCanvasElement | null>(null)
const { current, skin, ornaments, effects } = useTheme()

const CELL = 34
const LEVELS = [0.36, 0.45, 0.54, 0.63, 0.72]
const FRAME_MS = 56
const RENDER_SCALE = 0.75

let raf = 0
let disposed = false
let contourColor = '#c7a362'

function hash3(x: number, y: number, z: number): number {
  let h = (x * 374761393 + y * 668265263 + z * 2147483647) | 0
  h = (h ^ (h >>> 13)) | 0
  h = Math.imul(h, 1274126177)
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296
}

function smooth(t: number): number {
  return t * t * (3 - 2 * t)
}

function valueNoise3(x: number, y: number, z: number): number {
  const ix = Math.floor(x)
  const iy = Math.floor(y)
  const iz = Math.floor(z)
  const fx = smooth(x - ix)
  const fy = smooth(y - iy)
  const fz = smooth(z - iz)
  const lerp = (a: number, b: number, t: number) => a + (b - a) * t
  const c000 = hash3(ix, iy, iz)
  const c100 = hash3(ix + 1, iy, iz)
  const c010 = hash3(ix, iy + 1, iz)
  const c110 = hash3(ix + 1, iy + 1, iz)
  const c001 = hash3(ix, iy, iz + 1)
  const c101 = hash3(ix + 1, iy, iz + 1)
  const c011 = hash3(ix, iy + 1, iz + 1)
  const c111 = hash3(ix + 1, iy + 1, iz + 1)
  return lerp(
    lerp(lerp(c000, c100, fx), lerp(c010, c110, fx), fy),
    lerp(lerp(c001, c101, fx), lerp(c011, c111, fx), fy),
    fz,
  )
}

function syncContourColor(): void {
  if (typeof document === 'undefined') return
  contourColor = getComputedStyle(document.documentElement).getPropertyValue('--df-accent').trim() || '#c7a362'
}

onMounted(() => {
  if (typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent)) return
  const canvas = canvasRef.value
  const ctx = canvas?.getContext('2d')
  if (!canvas || !ctx) return

  const reducedMotion = typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  let cols = 0
  let rows = 0
  let field = new Float32Array(0)
  let lastDraw = 0
  const started = performance.now()

  const resize = () => {
    canvas.width = Math.max(1, Math.ceil(window.innerWidth * RENDER_SCALE))
    canvas.height = Math.max(1, Math.ceil(window.innerHeight * RENDER_SCALE))
    cols = Math.ceil(canvas.width / CELL) + 2
    rows = Math.ceil(canvas.height / CELL) + 2
    field = new Float32Array(cols * rows)
  }

  const drawFrame = (elapsedSec: number) => {
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    if (!ornaments.value) return
    const isLight = current.value === 'light'
    const z = elapsedSec * 0.042
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const nx = (c * CELL + elapsedSec * 1.3) * 0.0052
        const ny = (r * CELL + elapsedSec * 0.45) * 0.0052
        field[r * cols + c] = valueNoise3(nx, ny, z) * 0.68 + valueNoise3(nx * 2.1, ny * 2.1, z * 1.5) * 0.32
      }
    }

    for (let li = 0; li < LEVELS.length; li++) {
      const lvl = LEVELS[li]
      const indexLine = li % 2 === 0
      ctx.beginPath()
      ctx.strokeStyle = contourColor
      ctx.globalAlpha = isLight
        ? (indexLine ? 0.11 : 0.06)
        : (indexLine ? 0.08 : 0.042)
      ctx.lineWidth = indexLine ? 1.05 : 0.72
      for (let r = 0; r < rows - 1; r++) {
        for (let c = 0; c < cols - 1; c++) {
          const a = field[r * cols + c]
          const b = field[r * cols + c + 1]
          const d = field[(r + 1) * cols + c]
          const e = field[(r + 1) * cols + c + 1]
          const pts: Array<[number, number]> = []
          const x0 = c * CELL
          const y0 = r * CELL
          if ((a < lvl) !== (b < lvl)) pts.push([x0 + ((lvl - a) / (b - a)) * CELL, y0])
          if ((b < lvl) !== (e < lvl)) pts.push([x0 + CELL, y0 + ((lvl - b) / (e - b)) * CELL])
          if ((d < lvl) !== (e < lvl)) pts.push([x0 + ((lvl - d) / (e - d)) * CELL, y0 + CELL])
          if ((a < lvl) !== (d < lvl)) pts.push([x0, y0 + ((lvl - a) / (d - a)) * CELL])
          if (pts.length === 2) {
            ctx.moveTo(pts[0][0], pts[0][1])
            ctx.lineTo(pts[1][0], pts[1][1])
          }
        }
      }
      ctx.stroke()
    }
  }

  const loop = (now: number) => {
    if (disposed) return
    if (reducedMotion || effects.value === 'low' || !ornaments.value) {
      raf = 0
      return
    }
    raf = window.requestAnimationFrame(loop)
    if (document.hidden || now - lastDraw < FRAME_MS) return
    lastDraw = now
    drawFrame((now - started) / 1000)
  }

  const kick = () => {
    syncContourColor()
    drawFrame((performance.now() - started) / 1000)
    if (!raf && !reducedMotion && effects.value !== 'low' && ornaments.value) {
      raf = window.requestAnimationFrame(loop)
    }
  }

  resize()
  kick()

  const onResize = () => {
    resize()
    drawFrame((performance.now() - started) / 1000)
  }
  window.addEventListener('resize', onResize, { passive: true })

  const stopWatch = watch([current, skin, ornaments, effects], () => {
    window.requestAnimationFrame(kick)
  })

  onBeforeUnmount(() => {
    disposed = true
    stopWatch()
    window.removeEventListener('resize', onResize)
    if (raf) window.cancelAnimationFrame(raf)
  })
})
</script>

<template>
  <canvas
    v-show="ornaments"
    ref="canvasRef"
    class="df-topo-backdrop"
    aria-hidden="true"
  />
</template>

<style scoped>
.df-topo-backdrop {
  position: fixed;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
  z-index: 0;
}
</style>
