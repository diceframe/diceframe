import { describe, expect, it } from 'vitest'
import {
  averageCornerColor,
  dataUrlToRawBase64,
  removeConnectedEdgeBackgroundFromImageData,
} from '../utils/canvasMatting'

function makeImageData(
  width: number,
  height: number,
  fill: [number, number, number, number] = [255, 255, 255, 255],
): ImageData {
  const data = new Uint8ClampedArray(width * height * 4)
  for (let i = 0; i < width * height; i += 1) {
    const off = i * 4
    data[off] = fill[0]
    data[off + 1] = fill[1]
    data[off + 2] = fill[2]
    data[off + 3] = fill[3]
  }
  return { data, width, height, colorSpace: 'srgb' } as ImageData
}

function setPixel(
  img: ImageData,
  x: number,
  y: number,
  rgba: [number, number, number, number],
) {
  const off = (y * img.width + x) * 4
  img.data[off] = rgba[0]
  img.data[off + 1] = rgba[1]
  img.data[off + 2] = rgba[2]
  img.data[off + 3] = rgba[3]
}

function getAlpha(img: ImageData, x: number, y: number): number {
  return img.data[(y * img.width + x) * 4 + 3] ?? -1
}

describe('canvasMatting', () => {
  it('removes contiguous edge background while protecting enclosed interior pixels of the same color', () => {
    const img = makeImageData(10, 10, [255, 255, 255, 255])

    // Draw a closed dark ring from (2,2) to (7,7) enclosing white pixels at (3..6, 3..6)
    for (let x = 2; x <= 7; x += 1) {
      setPixel(img, x, 2, [20, 20, 20, 255])
      setPixel(img, x, 7, [20, 20, 20, 255])
    }
    for (let y = 2; y <= 7; y += 1) {
      setPixel(img, 2, y, [20, 20, 20, 255])
      setPixel(img, 7, y, [20, 20, 20, 255])
    }

    const result = removeConnectedEdgeBackgroundFromImageData(img, {
      tolerance: 10,
      feather: 0,
    })

    // Exterior background removed
    expect(getAlpha(result.imageData, 0, 0)).toBe(0)
    expect(getAlpha(result.imageData, 9, 9)).toBe(0)
    expect(getAlpha(result.imageData, 1, 5)).toBe(0)
    expect(result.removedPixels).toBe(64)

    // Subject ring and enclosed white interior preserved
    expect(getAlpha(result.imageData, 2, 2)).toBe(255)
    expect(getAlpha(result.imageData, 4, 4)).toBe(255)
    expect(getAlpha(result.imageData, 5, 5)).toBe(255)

    // Original ImageData is not mutated
    expect(getAlpha(img, 0, 0)).toBe(255)
  })

  it('applies soft alpha feathering on near-background edge pixels touching removed backdrop', () => {
    const img = makeImageData(8, 8, [255, 255, 255, 255])

    // Solid dark center (2..5, 2..5), with a near-white anti-aliased pixel at (2,2)
    for (let y = 2; y <= 5; y += 1) {
      for (let x = 2; x <= 5; x += 1) {
        setPixel(img, x, y, [30, 30, 30, 255])
      }
    }
    // Distance from white = 16; tolerance=10, feather=1 => featherTolerance=22
    // Expected keepRatio = (16 - 10) / (22 - 10) = 0.5 -> alpha ~ 128
    setPixel(img, 2, 2, [239, 239, 239, 255])

    const result = removeConnectedEdgeBackgroundFromImageData(img, {
      tolerance: 10,
      feather: 1,
    })

    expect(getAlpha(result.imageData, 1, 1)).toBe(0)
    const featheredAlpha = getAlpha(result.imageData, 2, 2)
    expect(featheredAlpha).toBeGreaterThan(0)
    expect(featheredAlpha).toBeLessThan(255)
    expect(featheredAlpha).toBe(128)
    // Solid dark pixel far from backdrop color stays fully opaque
    expect(getAlpha(result.imageData, 3, 3)).toBe(255)
  })

  it('computes corner average color and strips data url prefix cleanly', () => {
    const img = makeImageData(6, 6, [10, 200, 30, 255])
    expect(averageCornerColor(img.data, img.width, img.height)).toEqual([10, 200, 30, 255])
    expect(dataUrlToRawBase64('data:image/png;base64,iVBORw0KGgo=')).toBe('iVBORw0KGgo=')
    expect(dataUrlToRawBase64('plainBase64')).toBe('plainBase64')
  })
})
