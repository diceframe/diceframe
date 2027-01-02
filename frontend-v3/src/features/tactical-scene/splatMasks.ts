import { mulberry32, type CellCoord, type ProceduralMapSpec } from './proceduralMapSpec'

export function smooth(lo: number, hi: number, v: number) {
  const t = Math.max(0, Math.min(1, (v - lo) / (hi - lo)))
  return t * t * (3 - 2 * t)
}

export function noiseField(seed: number) {
  const random = mulberry32(seed)
  const table = Float32Array.from({ length: 65536 }, () => random() - 0.5)
  function noise(x: number, y: number) {
    const i = Math.floor(x)
    const j = Math.floor(y)
    const u = smooth(0, 1, x - i)
    const v = smooth(0, 1, y - j)
    const k = i + j * 256
    return (1 - v) * ((1 - u) * table[k & 65535] + u * table[(k + 1) & 65535])
      + v * ((1 - u) * table[(k + 256) & 65535] + u * table[(k + 257) & 65535])
  }
  return (x: number, y: number) => noise(x, y) + 0.5 * noise(2.1 * y, 2.1 * x)
    + 0.25 * noise(4.3 * x, 4.3 * y) + 0.125 * noise(8.7 * y, 8.7 * x)
}

// The generator encloses the board in rock and emits only interior XOR edges.
// Scan from the solid left border, toggling occupancy at each vertical crossing.
export function solidCells(s: ProceduralMapSpec): CellCoord[] {
  const edges = new Set<number>()
  for (const w of s.walls) {
    if (w.kind !== 'solid' || w.x0 !== w.x1) continue
    const x = Math.round((w.x0 - s.offsetX) / s.gridSize)
    const top = (Math.min(w.y0, w.y1) - s.offsetY) / s.gridSize
    const end = (Math.max(w.y0, w.y1) - s.offsetY) / s.gridSize
    for (let y = Math.max(0, Math.round(top)); y < Math.min(s.rows, end); y++) {
      edges.add(y * s.cols + x)
    }
  }
  const cells: CellCoord[] = []
  if (!edges.size) return cells
  for (let y = 0; y < s.rows; y++) {
    let inside = true
    for (let x = 0; x < s.cols; x++) {
      if (edges.has(y * s.cols + x)) inside = !inside
      if (inside) cells.push([x, y])
    }
  }
  return cells
}

export function surface(w: number, h: number) {
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('Canvas 2D')
  return ctx
}

// Integrated Gaussian over a cell interval, tabulated once per axis.
// The blur is specified in pixels at a reference resolution of 48 px/cell.
function weights(count: number, size: number, blur: number) {
  const sigma = blur / 48
  const radius = Math.ceil(3 * sigma * size)
  const kernel = Array.from({ length: radius * 2 + 1 }, (_, i) =>
    Math.exp(-0.5 * ((i - radius) / (size * sigma)) ** 2))
  const total = kernel.reduce((a, b) => a + b, 0)
  return Array.from({ length: count }, (_, i) => {
    let left = 0
    let right = 0
    const cell = Math.floor(i / size)
    for (let k = -radius; k <= radius; k++) {
      if (i + k < cell * size) left += kernel[k + radius] / total
      else if (i + k >= (cell + 1) * size) right += kernel[k + radius] / total
    }
    return [left, 1 - left - right, right]
  })
}

export function makeMasks(s: ProceduralMapSpec) {
  const size = Math.max(1, Math.min(48, Math.floor(1200 / Math.max(s.cols, s.rows))))
  const width = s.cols * size
  const height = s.rows * size
  const fbm = noiseField(s.seed)
  function mask(sample: (x: number, y: number) => number) {
    const ctx = surface(width, height)
    const image = ctx.createImageData(width, height)
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        image.data[(y * width + x) * 4 + 3] = 255 * sample(x, y)
      }
    }
    ctx.putImageData(image, 0, 0)
    return ctx.canvas
  }
  function patches(offset: number) {
    return mask((x, y) => smooth(-0.14, 0.29, fbm(x / size * 0.8 + offset, y / size * 0.8)))
  }
  function terrain(cells: CellCoord[], blur: number) {
    const grid = new Uint8Array(s.rows * s.cols)
    for (const [x, y] of cells) {
      if (x >= 0 && x < s.cols && y >= 0 && y < s.rows) grid[y * s.cols + x] = 1
    }
    const wx = weights(width, size, blur)
    const wy = weights(height, size, blur)
    return mask((x, y) => {
      const cx = Math.floor(x / size)
      const cy = Math.floor(y / size)
      let value = 0
      for (let j = -1; j <= 1; j++) {
        const row = Math.max(0, Math.min(s.rows - 1, cy + j)) * s.cols
        value += wy[y][j + 1] * (
          wx[x][0] * grid[row + Math.max(0, cx - 1)] + wx[x][1] * grid[row + cx]
          + wx[x][2] * grid[row + Math.min(s.cols - 1, cx + 1)])
      }
      const warp = value > 0 && value < 1 ? fbm(x / size * 2, y / size * 2) * (blur - 3) * 0.065 : 0
      return smooth(0.31, 0.55, value + warp)
    })
  }
  return { terrain, patches }
}
