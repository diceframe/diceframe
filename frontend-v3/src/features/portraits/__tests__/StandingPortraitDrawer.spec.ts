/* eslint-disable vue/one-component-per-file */
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import ExpressionGrid from '../ExpressionGrid.vue'
import StandingPortraitDrawer from '../StandingPortraitDrawer.vue'

const mockUpload = vi.fn()
const mockGenerate = vi.fn()
const mockRemove = vi.fn()
const mockResolveUrl = vi.fn()
const mockBindNpcStandingPortrait = vi.fn()
const mockUpdateNpcVoice = vi.fn()
const mockMatImageDataUrl = vi.fn()

vi.mock('@/api/modules/standingPortraits', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/modules/standingPortraits')>()
  return {
    ...actual,
    resolveStandingPortraitUrl: (...args: unknown[]) => mockResolveUrl(...args),
    standingPortraitsApi: {
      upload: (...args: unknown[]) => mockUpload(...args),
      generate: (...args: unknown[]) => mockGenerate(...args),
      remove: (...args: unknown[]) => mockRemove(...args),
      assetPath: actual.standingPortraitAssetPath,
      resolveUrl: (...args: unknown[]) => mockResolveUrl(...args),
      bindNpcStandingPortrait: (...args: unknown[]) => mockBindNpcStandingPortrait(...args),
    },
  }
})

vi.mock('@/api/modules/games', () => ({
  gamesApi: {
    updateNpcVoice: (...args: unknown[]) => mockUpdateNpcVoice(...args),
  },
}))

vi.mock('../utils/canvasMatting', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../utils/canvasMatting')>()
  return {
    ...actual,
    matImageDataUrl: (...args: unknown[]) => mockMatImageDataUrl(...args),
  }
})

const DfModalStub = defineComponent({
  props: { open: Boolean, title: String, subtitle: String, width: String },
  emits: ['update:open', 'close'],
  setup(props, { slots }) {
    return () => (props.open
      ? h('div', { 'data-testid': 'df-modal', 'data-width': props.width }, [
          slots.default?.(),
          slots.footer?.(),
        ])
      : null)
  },
})

const DfTabsStub = defineComponent({
  props: { modelValue: String, items: Array },
  emits: ['update:modelValue'],
  setup(props, { emit }) {
    return () => h(
      'div',
      { 'data-testid': 'df-tabs' },
      ((props.items as Array<{ id: string; label: string }>) || []).map(item =>
        h(
          'button',
          {
            type: 'button',
            'data-testid': `tab-${item.id}`,
            onClick: () => emit('update:modelValue', item.id),
          },
          item.label,
        ),
      ),
    )
  },
})

const VoicePickerStub = defineComponent({
  props: { modelValue: String },
  emits: ['update:modelValue'],
  setup(props, { emit }) {
    return () => h('button', {
      type: 'button',
      'data-testid': 'voice-picker-select',
      onClick: () => emit('update:modelValue', 'archetype:female_youth'),
    }, props.modelValue || 'none')
  },
})

const globalStubs = {
  DfModal: DfModalStub,
  DfTabs: DfTabsStub,
  VoicePicker: VoicePickerStub,
}

describe('ExpressionGrid', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockResolveUrl.mockResolvedValue('blob:mock-portrait')
  })

  it('passes main portrait asset_id as reference_asset_id for single and batch preset generation', async () => {
    mockGenerate.mockImplementation(async (payload: { emotion: string }) => ({
      ok: true,
      standing_portrait: { kind: 'upload', asset_id: `asset_${payload.emotion}` },
    }))

    const wrapper = mount(ExpressionGrid, {
      props: {
        mainPortrait: { kind: 'upload', asset_id: 'main_ref_123' },
        expressions: { happy: { kind: 'upload', asset_id: 'existing_happy' } },
        characterPrompt: 'Silver-haired lighthouse apprentice',
      },
    })
    await flushPromises()

    // Single slot generate
    await wrapper.get('[data-testid="expression-generate-smug"]').trigger('click')
    await flushPromises()

    expect(mockGenerate).toHaveBeenCalledWith(expect.objectContaining({
      reference_asset_id: 'main_ref_123',
      emotion: 'smug',
      prompt: 'Silver-haired lighthouse apprentice',
      remove_bg: true,
      preview_only: false,
    }))

    mockGenerate.mockClear()

    // Batch common 4 presets should skip 'happy' and generate shy, angry, sad
    await wrapper.get('[data-testid="generate-common-expressions-btn"]').trigger('click')
    await flushPromises()

    expect(mockGenerate).toHaveBeenCalledTimes(3)
    expect(mockGenerate.mock.calls.map(c => c[0].emotion)).toEqual(['shy', 'angry', 'sad'])
    for (const call of mockGenerate.mock.calls) {
      expect(call[0].reference_asset_id).toBe('main_ref_123')
    }
  })

  it('clears an existing expression slot cleanly', async () => {
    const wrapper = mount(ExpressionGrid, {
      props: {
        mainPortrait: { kind: 'upload', asset_id: 'main_ref_123' },
        expressions: { happy: { kind: 'upload', asset_id: 'existing_happy' } },
      },
    })
    await flushPromises()

    await wrapper.get('[data-testid="expression-clear-happy"]').trigger('click')
    await flushPromises()

    expect(wrapper.emitted('cleared')?.[0]).toEqual(['happy'])
    const updates = wrapper.emitted('update:expressions')
    expect(updates?.[updates.length - 1]?.[0]).toEqual({})
  })
})

describe('StandingPortraitDrawer', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockResolveUrl.mockResolvedValue('blob:mock-main')
    mockMatImageDataUrl.mockResolvedValue({
      dataUrl: 'data:image/png;base64,bWF0dGVk',
      base64: 'bWF0dGVk',
      removedPixels: 120,
      color: [255, 255, 255, 255],
    })
  })

  it('generates main portrait and emits offline draft payload with voice and live2d policy', async () => {
    mockGenerate.mockResolvedValueOnce({
      ok: true,
      standing_portrait: { kind: 'upload', asset_id: 'gen_main_01' },
    })

    const wrapper = mount(StandingPortraitDrawer, {
      props: {
        open: true,
        characterName: 'Lin Wanqing',
        initialPrompt: 'Coastal school uniform, soft light',
      },
      global: { stubs: globalStubs },
    })
    await flushPromises()

    // Direct AI generate
    await wrapper.get('[data-testid="generate-save-portrait-btn"]').trigger('click')
    await flushPromises()

    expect(mockGenerate).toHaveBeenCalledWith(expect.objectContaining({
      prompt: 'Coastal school uniform, soft light',
      remove_bg: true,
      preview_only: false,
    }))

    // Switch to voice & Live2D tab
    await wrapper.get('[data-testid="tab-voice"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="voice-picker-select"]').trigger('click')
    await flushPromises()

    const inputs = wrapper.findAll('input')
    await inputs[0]!.setValue('/models/wanqing/model.model3.json')

    const textareas = wrapper.findAll('textarea')
    await textareas[0]!.setValue('angry_loop\ncry')
    await textareas[1]!.setValue('idle_sleep')

    // Save draft
    await wrapper.get('[data-testid="save-standing-portrait-btn"]').trigger('click')
    await flushPromises()

    const emitted = wrapper.emitted('saveDraft')
    expect(emitted).toBeTruthy()
    expect(emitted?.[0]?.[0]).toEqual({
      standing_portrait: { kind: 'upload', asset_id: 'gen_main_01' },
      standing_portrait_expressions: {},
      voice_profile: 'archetype:female_youth',
      live2d_model_url: '/models/wanqing/model.model3.json',
      live2d_controls: {
        disabledExpressions: ['angry_loop', 'cry'],
        disabledMotions: ['idle_sleep'],
      },
    })
    expect(mockBindNpcStandingPortrait).not.toHaveBeenCalled()
  })

  it('supports preview_only generate -> matting canvas -> upload persistence in bind mode', async () => {
    mockGenerate.mockResolvedValueOnce({
      ok: true,
      preview_data_url: 'data:image/png;base64,cmF3',
    })
    mockUpload.mockResolvedValueOnce({
      ok: true,
      standing_portrait: { kind: 'upload', asset_id: 'uploaded_matted_01' },
    })
    mockBindNpcStandingPortrait.mockResolvedValue({ ok: true })
    mockUpdateNpcVoice.mockResolvedValue({ ok: true })

    const wrapper = mount(StandingPortraitDrawer, {
      props: {
        open: true,
        gameKey: 'game_alpha',
        npcId: 'npc_lin',
        initialPrompt: 'Full body portrait',
      },
      global: { stubs: globalStubs },
    })
    await flushPromises()

    await wrapper.get('[data-testid="generate-preview-portrait-btn"]').trigger('click')
    await flushPromises()

    expect(mockGenerate).toHaveBeenCalledWith(expect.objectContaining({
      preview_only: true,
      remove_bg: false,
    }))
    expect(mockMatImageDataUrl).toHaveBeenCalled()

    // Click apply & save in PortraitMattingCanvas
    const applyBtn = wrapper.get('[data-testid="matting-apply-save-btn"]')
    await applyBtn.trigger('click')
    await flushPromises()

    expect(mockUpload).toHaveBeenCalledWith('bWF0dGVk', 'generated-portrait.png')
    expect(mockBindNpcStandingPortrait).toHaveBeenCalledWith('game_alpha', 'npc_lin', {
      standing_portrait: { kind: 'upload', asset_id: 'uploaded_matted_01' },
    })

    // Save button persists both portrait and voice
    await wrapper.get('[data-testid="save-standing-portrait-btn"]').trigger('click')
    await flushPromises()
    expect(mockUpdateNpcVoice).toHaveBeenCalledWith('game_alpha', 'npc_lin', null)
    expect(wrapper.emitted('saved')).toBeTruthy()
  })
})
