import { describe, expect, it } from 'vitest'
import { useImageLightbox } from '../useImageLightbox'

describe('useImageLightbox', () => {
  it('opens and closes a clicked content image', () => {
    const lightbox = useImageLightbox()
    const img = document.createElement('img')
    img.src = 'https://example.test/scene.png'
    img.alt = 'Scene'
    const event = new MouseEvent('click', { bubbles: true, cancelable: true })
    Object.defineProperty(event, 'target', { value: img })

    expect(lightbox.openClickedImage(event)).toBe(true)
    expect(event.defaultPrevented).toBe(true)
    expect(lightbox.src.value).toBe('https://example.test/scene.png')
    expect(lightbox.alt.value).toBe('Scene')

    lightbox.closeImage()
    expect(lightbox.src.value).toBe('')
    expect(lightbox.alt.value).toBe('')
  })

  it('ignores clicks outside images and empty urls', () => {
    const lightbox = useImageLightbox()
    const div = document.createElement('div')
    const event = new MouseEvent('click', { bubbles: true, cancelable: true })
    Object.defineProperty(event, 'target', { value: div })

    expect(lightbox.openClickedImage(event)).toBe(false)
    expect(lightbox.openImage('')).toBe(false)
    expect(lightbox.src.value).toBe('')
  })
})
