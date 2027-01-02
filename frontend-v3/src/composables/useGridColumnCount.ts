import { onBeforeUnmount, ref, watch } from 'vue'

/** Read the resolved auto-fill tracks, including empty tracks, rather than duplicating CSS breakpoints. */
export function useGridColumnCount() {
  const grid = ref<HTMLElement | null>(null)
  const columns = ref(1)
  let observer: ResizeObserver | undefined
  watch(grid, element => {
    observer?.disconnect()
    if (!element) return
    const measure = () => {
      const tracks = getComputedStyle(element).gridTemplateColumns
      if (tracks && tracks !== 'none') columns.value = tracks.trim().split(/\s+/).length
    }
    measure()
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(measure)
      observer.observe(element)
    }
  }, { flush: 'post' })
  onBeforeUnmount(() => observer?.disconnect())
  return { grid, columns }
}
