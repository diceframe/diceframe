import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { i18n } from '@/lib/i18n'
import VnStageView from '../components/VnStageView.vue'
import VnControlBar from '../components/VnControlBar.vue'

vi.mock('../engine/PixiStageController', () => {
  return {
    PixiStageController: class {
      isInitialized = false
      async init() {
        this.isInitialized = true
      }
      async setBackground() {}
      setAmbient() {}
      async syncActors() {}
      triggerEmotion() {}
      triggerFullBodySweep() {}
      setLipSync() {}
      triggerFlash() {}
      destroy() {}
    },
  }
})

describe('VnStageView cinema interactions', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'en'
  })

  it('advances dialogue when clicking blank stage area, opens backlog on wheel up, and embeds control bar in dialog curtain', async () => {
    const wrapper = mount(VnStageView, {
      props: {
        gameKey: 'vn-test',
        segments: [
          { id: 'b1', kind: 'dialogue', speaker_id: 'sakura', speaker_name: 'Sakura', text: 'Hello!', emotion: 'happy' },
          { id: 'b2', kind: 'dialogue', speaker_id: 'sakura', speaker_name: 'Sakura', text: 'Second line.', emotion: 'neutral' },
        ],
        logEntries: [
          {
            round: 1,
            story: {
              version: 1,
              segments: [
                { id: 'b1', kind: 'dialogue', speaker_id: 'sakura', speaker_name: 'Sakura', text: 'Hello!' },
              ],
            },
          },
        ],
      },
      global: { plugins: [i18n] },
    })

    // Stage uses .df-on-media so cinema curtain and pills stay dark-glass even in light mode.
    expect(wrapper.classes()).toContain('df-on-media')

    // VnControlBar is nested inside the dialog curtain section (not floating separately above it).
    const dialogSection = wrapper.find('.vn-dialog-curtain')
    expect(dialogSection.exists()).toBe(true)
    expect(dialogSection.findComponent(VnControlBar).exists()).toBe(true)

    // Clicking empty stage backdrop advances typewriter first, then moves to next beat.
    const stageAdvance = wrapper.find('[data-testid="vn-stage-advance-layer"]')
    expect(stageAdvance.exists()).toBe(true)
    await stageAdvance.trigger('click')
    expect(wrapper.emitted('beatChange')?.length ?? 0).toBeGreaterThanOrEqual(1)
    await stageAdvance.trigger('click')
    expect(wrapper.text()).toContain('Sakura')
    expect(wrapper.vm.queue.currentIndex.value).toBe(1)

    // Scrolling mouse wheel up opens backlog drawer.
    await wrapper.trigger('wheel', { deltaY: -120 })
    const backlog = wrapper.findComponent({ name: 'VnBacklogDrawer' })
    expect(backlog.props('open')).toBe(true)
  })

  it('applies compact dialog classes when compact prop is enabled and leaves default mode untouched', async () => {
    const defaultWrapper = mount(VnStageView, {
      props: {
        gameKey: 'vn-default',
        segments: [
          { id: 'b1', kind: 'narration', text: 'Default cinema mode.' },
        ],
      },
      global: { plugins: [i18n] },
    })

    expect(defaultWrapper.find('.vn-curtain-feather').classes()).toContain('h-12')
    expect(defaultWrapper.find('.vn-dialog-curtain').classes()).not.toContain('vn-dialog-compact')

    const compactWrapper = mount(VnStageView, {
      props: {
        gameKey: 'vn-compact',
        compact: true,
        segments: [
          { id: 'b1', kind: 'narration', text: 'Embedded TRPG stage narration.' },
        ],
      },
      global: { plugins: [i18n] },
    })

    expect(compactWrapper.find('.vn-dialog-curtain').classes()).toContain('vn-dialog-compact')
    expect(compactWrapper.find('.vn-curtain-feather').classes()).toContain('h-8')
    await compactWrapper.find('[data-testid="vn-stage-advance-layer"]').trigger('click')
    const compactBody = compactWrapper.find('p.vn-text-shadow')
    expect(compactBody.classes()).toContain('max-h-[132px]')
    expect(compactBody.classes()).toContain('overflow-y-auto')
    expect(compactBody.classes()).toContain('text-[15px]')
    expect(compactBody.classes()).toContain('leading-[1.68]')
  })
})
