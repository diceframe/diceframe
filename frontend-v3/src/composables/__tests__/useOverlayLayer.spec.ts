import { effectScope, nextTick, ref } from 'vue'
import { describe, expect, it } from 'vitest'
import { useOverlayLayer } from '../useOverlayLayer'

describe('useOverlayLayer', () => {
  it('stacks later-open overlays above earlier ones and compacts after close', async () => {
    const scope = effectScope()
    const firstOpen = ref(false)
    const secondOpen = ref(false)
    const first = scope.run(() => useOverlayLayer(() => firstOpen.value))!
    const second = scope.run(() => useOverlayLayer(() => secondOpen.value))!

    firstOpen.value = true
    await nextTick()
    expect(first.value?.zIndex).toBe('calc(var(--z-modal) + 0)')

    secondOpen.value = true
    await nextTick()
    expect(second.value?.zIndex).toBe('calc(var(--z-modal) + 1)')

    firstOpen.value = false
    await nextTick()
    expect(first.value).toBeUndefined()
    expect(second.value?.zIndex).toBe('calc(var(--z-modal) + 0)')

    scope.stop()
  })

  it('supports a higher base layer for global confirm dialogs', async () => {
    const scope = effectScope()
    const open = ref(false)
    const style = scope.run(() => useOverlayLayer(() => open.value, '--z-modal-top'))!
    open.value = true
    await nextTick()
    expect(style.value?.zIndex).toBe('calc(var(--z-modal-top) + 0)')
    scope.stop()
  })
})
