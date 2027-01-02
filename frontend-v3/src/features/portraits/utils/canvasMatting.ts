export type RgbaColor = [number, number, number, number]

export interface MattingOptions {
  tolerance?: number
  feather?: number
}

export interface MattingImageDataResult {
  imageData: ImageData
  removedPixels: number
  color: RgbaColor
}

export interface MattingDataUrlResult {
  dataUrl: string
  base64: string
  removedPixels: number
  color: RgbaColor
}

const ALPHA_ALREADY_EMPTY = 8

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value))
}

function cloneImageData(source: ImageData): ImageData {
  const copy = new Uint8ClampedArray(source.data)
  if (typeof ImageData === 'function') {
    return new ImageData(copy, source.width, source.height)
  }
  return {
    data: copy,
    width: source.width,
    height: source.height,
    colorSpace: source.colorSpace || 'srgb',
  } as ImageData
}

function loadImage(dataUrl: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image()
    image.onload = () => resolve(image)
    image.onerror = () => reject(new Error('Failed to decode image'))
    image.src = dataUrl
  })
}

export function dataUrlToRawBase64(dataUrl: string): string {
  const commaIdx = dataUrl.indexOf(',')
  return commaIdx >= 0 ? dataUrl.slice(commaIdx + 1) : dataUrl
}

export function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result === 'string') resolve(reader.result)
      else reject(new Error('Failed to read file'))
    }
    reader.onerror = () => reject(new Error('Failed to read file'))
    reader.readAsDataURL(file)
  })
}

export function averageCornerColor(
  data: Uint8ClampedArray,
  width: number,
  height: number,
): RgbaColor {
  const minDim = Math.max(1, Math.min(width, height))
  const sampleSize = Math.min(minDim, Math.max(1, Math.min(12, Math.floor(minDim / 10) || 1)))
  const points: Array<[number, number]> = []

  for (let y = 0; y < sampleSize; y += 1) {
    for (let x = 0; x < sampleSize; x += 1) {
      points.push(
        [x, y],
        [width - 1 - x, y],
        [x, height - 1 - y],
        [width - 1 - x, height - 1 - y],
      )
    }
  }

  let sumR = 0
  let sumG = 0
  let sumB = 0
  let sumA = 0
  for (const [x, y] of points) {
    const offset = (y * width + x) * 4
    sumR += data[offset] ?? 0
    sumG += data[offset + 1] ?? 0
    sumB += data[offset + 2] ?? 0
    sumA += data[offset + 3] ?? 0
  }

  const count = Math.max(1, points.length)
  return [
    Math.round(sumR / count),
    Math.round(sumG / count),
    Math.round(sumB / count),
    Math.round(sumA / count),
  ]
}

function pixelMatchesColor(
  data: Uint8ClampedArray,
  offset: number,
  color: RgbaColor,
  tolerance: number,
): boolean {
  if ((data[offset + 3] ?? 0) <= ALPHA_ALREADY_EMPTY) return true
  return (
    Math.max(
      Math.abs((data[offset] ?? 0) - color[0]),
      Math.abs((data[offset + 1] ?? 0) - color[1]),
      Math.abs((data[offset + 2] ?? 0) - color[2]),
    ) <= tolerance
  )
}

/**
 * Pure four-corner sampling + 4-connected border BFS background removal with
 * optional edge feathering. Does not mutate the caller's ImageData.
 */
export function removeConnectedEdgeBackgroundFromImageData(
  source: ImageData,
  options: MattingOptions = {},
): MattingImageDataResult {
  const tolerance = clamp(options.tolerance ?? 42, 0, 255)
  const featherRadius = Math.max(0, Math.min(4, Math.round(options.feather ?? 2)))

  const imageData = cloneImageData(source)
  const { width, height, data } = imageData
  if (width <= 0 || height <= 0) {
    return { imageData, removedPixels: 0, color: [0, 0, 0, 0] }
  }

  const color = averageCornerColor(data, width, height)
  const marked = new Uint8Array(width * height)
  const queue: number[] = []

  const enqueue = (x: number, y: number) => {
    if (x < 0 || y < 0 || x >= width || y >= height) return
    const index = y * width + x
    if (marked[index]) return
    const offset = index * 4
    if (!pixelMatchesColor(data, offset, color, tolerance)) return
    marked[index] = 1
    queue.push(index)
  }

  for (let x = 0; x < width; x += 1) {
    enqueue(x, 0)
    enqueue(x, height - 1)
  }
  for (let y = 1; y < height - 1; y += 1) {
    enqueue(0, y)
    enqueue(width - 1, y)
  }

  for (let cursor = 0; cursor < queue.length; cursor += 1) {
    const index = queue[cursor]!
    const x = index % width
    const y = Math.floor(index / width)
    enqueue(x + 1, y)
    enqueue(x - 1, y)
    enqueue(x, y + 1)
    enqueue(x, y - 1)
  }

  for (let index = 0; index < marked.length; index += 1) {
    if (marked[index]) data[index * 4 + 3] = 0
  }

  if (featherRadius > 0) {
    const featherTolerance = tolerance + featherRadius * 12
    const denom = Math.max(1, featherTolerance - tolerance)
    for (let y = 0; y < height; y += 1) {
      for (let x = 0; x < width; x += 1) {
        const index = y * width + x
        if (marked[index]) continue

        let touchesBackground = false
        for (let dy = -featherRadius; dy <= featherRadius && !touchesBackground; dy += 1) {
          const ny = y + dy
          if (ny < 0 || ny >= height) continue
          const rowOffset = ny * width
          for (let dx = -featherRadius; dx <= featherRadius; dx += 1) {
            if (dx === 0 && dy === 0) continue
            const nx = x + dx
            if (nx < 0 || nx >= width) continue
            if (marked[rowOffset + nx]) {
              touchesBackground = true
              break
            }
          }
        }

        if (!touchesBackground) continue
        const offset = index * 4
        const distance = Math.max(
          Math.abs((data[offset] ?? 0) - color[0]),
          Math.abs((data[offset + 1] ?? 0) - color[1]),
          Math.abs((data[offset + 2] ?? 0) - color[2]),
        )
        if (distance > featherTolerance) continue
        const keepRatio = clamp((distance - tolerance) / denom, 0, 1)
        data[offset + 3] = Math.round((data[offset + 3] ?? 0) * keepRatio)
      }
    }
  }

  return {
    imageData,
    removedPixels: queue.length,
    color,
  }
}

export async function matImageDataUrl(
  dataUrl: string,
  options: MattingOptions = {},
): Promise<MattingDataUrlResult> {
  if (typeof document === 'undefined') {
    throw new Error('Canvas is unavailable')
  }

  const image = await loadImage(dataUrl)
  const width = Math.max(1, image.naturalWidth || image.width)
  const height = Math.max(1, image.naturalHeight || image.height)
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height

  const context = canvas.getContext('2d', { willReadFrequently: true })
  if (!context) {
    throw new Error('Canvas is unavailable')
  }

  context.clearRect(0, 0, width, height)
  context.drawImage(image, 0, 0, width, height)

  const sourceData = context.getImageData(0, 0, width, height)
  const result = removeConnectedEdgeBackgroundFromImageData(sourceData, {
    tolerance: clamp(options.tolerance ?? 42, 0, 255),
    feather: clamp(options.feather ?? 2, 0, 4),
  })
  context.putImageData(result.imageData, 0, 0)

  const outputDataUrl = canvas.toDataURL('image/png')
  return {
    dataUrl: outputDataUrl,
    base64: dataUrlToRawBase64(outputDataUrl),
    removedPixels: result.removedPixels,
    color: result.color,
  }
}
