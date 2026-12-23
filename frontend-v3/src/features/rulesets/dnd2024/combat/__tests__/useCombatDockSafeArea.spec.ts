import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, nextTick, reactive, shallowRef } from 'vue'
import { COMBAT_DOCK_SAFE_BOTTOM_VAR, useCombatDockSafeArea } from '../useCombatDockSafeArea'

class FakeResizeObserver {
  static instances: FakeResizeObserver[] = []
  target: Element | null = null
  disconnected = false
  readonly callback: ResizeObserverCallback
  constructor(callback: ResizeObserverCallback) {
    this.callback = callback
    FakeResizeObserver.instances.push(this)
  }
  observe(target: Element): void { this.target = target }
  unobserve(): void {}
  disconnect(): void { this.disconnected = true }
  trigger(): void { this.callback([], this as unknown as ResizeObserver) }
}

function fakeElement(getHeight: () => number) {
  const styles = new Map<string, string>()
  const el = {
    getBoundingClientRect: () => ({ height: getHeight() }) as DOMRect,
    style: {
      setProperty: (name: string, value: string) => { styles.set(name, value) },
    },
  } as unknown as HTMLElement
  return { el, styles }
}

const wrappers: VueWrapper[] = []

function mountHarness(activeInitially: boolean, initialHeight: number) {
  const state = reactive({ active: activeInitially, height: initialHeight })
  const dockInfo = fakeElement(() => state.height)
  const targetInfo = fakeElement(() => 0)
  const dock = shallowRef<HTMLElement | null>(dockInfo.el)
  const target = shallowRef<HTMLElement | null>(targetInfo.el)
  const Harness = defineComponent({
    setup() {
      useCombatDockSafeArea({
        active: () => state.active,
        dock,
        target,
      })
      return () => null
    },
  })
  const wrapper = mount(Harness)
  wrappers.push(wrapper)
  return { wrapper, state, dockInfo, targetInfo }
}

beforeEach(() => {
  FakeResizeObserver.instances = []
  vi.stubGlobal('ResizeObserver', FakeResizeObserver)
})

afterEach(() => {
  while (wrappers.length) wrappers.pop()!.unmount()
  vi.unstubAllGlobals()
})

describe('useCombatDockSafeArea', () => {
  it('observes the dock and writes height plus gap to the stage root', async () => {
    const { dockInfo, targetInfo } = mountHarness(true, 120)
    await nextTick()
    await nextTick()

    expect(FakeResizeObserver.instances).toHaveLength(1)
    expect(FakeResizeObserver.instances[0]!.target).toBe(dockInfo.el)
    expect(targetInfo.styles.get(COMBAT_DOCK_SAFE_BOTTOM_VAR)).toBe('132px')
  })

  it('updates the safe area when the dock resizes', async () => {
    const { state, targetInfo } = mountHarness(true, 120)
    await nextTick()
    await nextTick()

    state.height = 200.2
    FakeResizeObserver.instances[0]!.trigger()
    expect(targetInfo.styles.get(COMBAT_DOCK_SAFE_BOTTOM_VAR)).toBe('213px')
  })

  it('keeps the CSS fallback when the first measurement is zero', async () => {
    const { state, targetInfo } = mountHarness(true, 0)
    await nextTick()
    await nextTick()

    expect(FakeResizeObserver.instances).toHaveLength(1)
    expect(targetInfo.styles.has(COMBAT_DOCK_SAFE_BOTTOM_VAR)).toBe(false)

    state.height = 150
    FakeResizeObserver.instances[0]!.trigger()
    expect(targetInfo.styles.get(COMBAT_DOCK_SAFE_BOTTOM_VAR)).toBe('162px')
  })

  it('disconnects when inactive and re-observes on fullscreen toggle', async () => {
    const { state, targetInfo } = mountHarness(true, 120)
    await nextTick()
    await nextTick()
    const first = FakeResizeObserver.instances[0]!
    expect(first.disconnected).toBe(false)

    state.active = false
    await nextTick()
    await nextTick()
    expect(first.disconnected).toBe(true)

    state.active = true
    await nextTick()
    await nextTick()
    expect(FakeResizeObserver.instances).toHaveLength(2)
    const second = FakeResizeObserver.instances[1]!
    expect(second.disconnected).toBe(false)

    state.height = 140
    second.trigger()
    expect(targetInfo.styles.get(COMBAT_DOCK_SAFE_BOTTOM_VAR)).toBe('152px')
  })

  it('disconnects the observer on unmount', async () => {
    const { wrapper } = mountHarness(true, 120)
    await nextTick()
    await nextTick()
    const observer = FakeResizeObserver.instances[0]!
    expect(observer.disconnected).toBe(false)

    wrapper.unmount()
    wrappers.length = 0
    expect(observer.disconnected).toBe(true)
  })

  it('still syncs once when ResizeObserver is unavailable', async () => {
    vi.stubGlobal('ResizeObserver', undefined)
    const { targetInfo } = mountHarness(true, 100)
    await nextTick()
    await nextTick()

    expect(targetInfo.styles.get(COMBAT_DOCK_SAFE_BOTTOM_VAR)).toBe('112px')
  })

  it('leaves only one connected observer after rapid fullscreen toggles', async () => {
    const { state } = mountHarness(false, 100)
    await nextTick()
    expect(FakeResizeObserver.instances).toHaveLength(0)

    state.active = true
    await nextTick()
    await nextTick()
    expect(FakeResizeObserver.instances).toHaveLength(1)

    // Rapid true -> false -> true toggle while the observer is live.
    state.active = false
    await nextTick()
    state.active = true
    await nextTick()
    await nextTick()

    expect(FakeResizeObserver.instances).toHaveLength(2)
    expect(FakeResizeObserver.instances[0]!.disconnected).toBe(true)
    expect(FakeResizeObserver.instances.filter(item => !item.disconnected)).toHaveLength(1)

    // A final false leaves no live observer behind.
    state.active = false
    await nextTick()
    await nextTick()
    expect(FakeResizeObserver.instances.filter(item => !item.disconnected)).toHaveLength(0)
  })
})
