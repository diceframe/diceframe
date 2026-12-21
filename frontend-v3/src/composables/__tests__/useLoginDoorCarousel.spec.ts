import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref, type Ref } from 'vue'
import { mount } from '@vue/test-utils'
import {
  LOGIN_DOOR_ROTATE_MS,
  nextDoorSceneId,
  useLoginDoorCarousel,
} from '../useLoginDoorCarousel'

const Host = defineComponent({
  props: {
    scenes: { type: Array as () => Array<{ id: string }>, required: true },
    activeSceneId: { type: Object as () => Ref<string>, required: true },
    onAdvance: { type: Function as unknown as () => ((sceneId: string) => void) | undefined, default: undefined },
  },
  setup(props) {
    useLoginDoorCarousel({
      builtinScenes: () => props.scenes,
      activeSceneId: props.activeSceneId,
      onAdvance: props.onAdvance,
    })
    return () => h('div')
  },
})

describe('login door carousel', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('cycles only through built-in scenes and skips an active custom scene', () => {
    const scenes = [{ id: 'citadel' }, { id: 'harbor' }, { id: 'mountains' }]
    expect(nextDoorSceneId(scenes, 'citadel')).toBe('harbor')
    expect(nextDoorSceneId(scenes, 'mountains')).toBe('citadel')
    expect(nextDoorSceneId(scenes, 'missing')).toBe('citadel')
    expect(nextDoorSceneId([{ id: 'only' }], 'only')).toBe('only')
  })

  it('auto advances on an interval and stops after unmount or explicit stop', () => {
    vi.useFakeTimers()
    const activeSceneId = ref('citadel')
    const onAdvance = vi.fn()
    const wrapper = mount(Host, {
      props: {
        scenes: [{ id: 'citadel' }, { id: 'harbor' }, { id: 'mountains' }],
        activeSceneId,
        onAdvance,
      },
    })
    expect(activeSceneId.value).toBe('citadel')

    vi.advanceTimersByTime(LOGIN_DOOR_ROTATE_MS)
    expect(activeSceneId.value).toBe('harbor')
    expect(onAdvance).toHaveBeenLastCalledWith('harbor')

    vi.advanceTimersByTime(LOGIN_DOOR_ROTATE_MS)
    expect(activeSceneId.value).toBe('mountains')

    wrapper.unmount()
    vi.advanceTimersByTime(LOGIN_DOOR_ROTATE_MS)
    expect(activeSceneId.value).toBe('mountains')
  })

  it('does not rotate when a custom backdrop is active', () => {
    vi.useFakeTimers()
    const activeSceneId = ref('custom')
    const onAdvance = vi.fn()
    const wrapper = mount(Host, {
      props: {
        scenes: [{ id: 'citadel' }, { id: 'harbor' }],
        activeSceneId,
        onAdvance,
      },
    })
    vi.advanceTimersByTime(LOGIN_DOOR_ROTATE_MS * 3)
    expect(activeSceneId.value).toBe('custom')
    expect(onAdvance).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
