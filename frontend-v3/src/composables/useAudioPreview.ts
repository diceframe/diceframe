import { onBeforeUnmount } from 'vue'

/**
 * Plays temporary Blob audio previews (TTS tests, voice auditions) while
 * guaranteeing previous playback is halted and object URLs are revoked on
 * end, error, replay, or component unmount.
 */
export function useAudioPreview() {
  let activeAudio: HTMLAudioElement | null = null
  const activeUrls = new Set<string>()

  function stopAll(): void {
    if (activeAudio) {
      try {
        activeAudio.pause()
        activeAudio.onended = null
        activeAudio.onerror = null
        activeAudio.src = ''
      } catch { /* ignore */ }
      activeAudio = null
    }
    for (const url of activeUrls) {
      URL.revokeObjectURL(url)
    }
    activeUrls.clear()
  }

  async function playBlob(blob: Blob, playbackRate = 1.0): Promise<void> {
    stopAll()
    const url = URL.createObjectURL(blob)
    activeUrls.add(url)
    const audio = new Audio(url)
    audio.playbackRate = Number.isFinite(playbackRate) && playbackRate > 0 ? playbackRate : 1.0
    activeAudio = audio
    const cleanup = () => {
      if (activeAudio === audio) activeAudio = null
      if (activeUrls.has(url)) {
        URL.revokeObjectURL(url)
        activeUrls.delete(url)
      }
    }
    audio.onended = cleanup
    audio.onerror = cleanup
    try {
      await audio.play()
    } catch (err) {
      cleanup()
      throw err
    }
  }

  onBeforeUnmount(stopAll)

  return {
    playBlob,
    stopAll,
  }
}
