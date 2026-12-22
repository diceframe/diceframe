import { ref } from 'vue'

export function useImageLightbox() {
  const src = ref('')
  const alt = ref('')

  function openImage(url: string, text = ''): boolean {
    if (!url) return false
    src.value = url
    alt.value = text
    return true
  }

  function closeImage() {
    src.value = ''
    alt.value = ''
  }

  function openClickedImage(event: MouseEvent): boolean {
    const target = event.target
    const img = target instanceof HTMLElement ? target.closest('img') : null
    if (!img) return false
    const url = img.getAttribute('src') || ''
    if (!url) return false
    event.preventDefault()
    return openImage(url, img.getAttribute('alt') || '')
  }

  return { src, alt, openImage, closeImage, openClickedImage }
}
