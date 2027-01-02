import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, ref } from 'vue'
import type { VnBeatItem } from '../engine/types'
import { useVnStageState, type UseVnStageStateOptions } from '../composables/useVnStageState'

vi.mock('@/api/client', () => ({
  apiBlob: vi.fn(async () => new Response(new Blob(['img'], { type: 'image/png' }))),
}))

function mountStageState(options: UseVnStageStateOptions) {
  let result!: ReturnType<typeof useVnStageState>
  const wrapper = mount(defineComponent({
    setup() {
      result = useVnStageState(options)
      return () => null
    },
  }))
  return { result, unmount: () => wrapper.unmount() }
}

function makeBeat(index: number, speakerId: string, speakerName: string): VnBeatItem {
  return {
    id: `b${index}`,
    round: 1,
    index,
    kind: 'dialogue',
    text: 'Line',
    speakerId,
    speakerName,
    emotion: 'neutral',
  }
}

describe('useVnStageState visual filtering', () => {
  it('omits text-only and builtin-placeholder NPCs from actors while keeping visibleSpeakers and activeSpeakerNpcId', () => {
    const { result, unmount } = mountStageState({
      gameKey: ref('g-trpg'),
      ruleId: ref('dnd5e'),
      npcs: ref([
        { npc_id: 'old_man', name: '老村长' },
        { npc_id: 'guard', name: '守卫', portrait: { kind: 'builtin', id: 'mystery' } },
        { npc_id: 'mage', name: '法师', standing_portrait: { url: 'https://example.com/mage.png' } },
      ]),
      beats: ref([
        makeBeat(0, 'old_man', '老村长'),
        makeBeat(1, 'guard', '守卫'),
        makeBeat(2, 'mage', '法师'),
      ]),
      currentIndex: ref(2),
    })

    // All three remain tracked for Scene/Guide UI
    expect(result.visibleSpeakers.value.map((s) => s.actorId)).toEqual(['old_man', 'guard', 'mage'])
    expect(result.activeSpeakerNpcId.value).toBe('mage')

    // Only the NPC with a real visual appears on the PixiJS stage, centered cleanly
    expect(result.actors.value).toHaveLength(1)
    expect(result.actors.value[0]).toMatchObject({
      actorId: 'mage',
      modelKind: 'standing_portrait',
      baseUrl: 'https://example.com/mage.png',
      slot: 'center',
      isSpeaking: true,
    })

    unmount()
  })

  it('includes explicit custom avatar URLs and assigns balanced slots strictly from visual actors count', () => {
    const { result, unmount } = mountStageState({
      gameKey: ref('g-trpg-2'),
      npcs: ref([
        { npc_id: 'a', name: '甲' },
        { npc_id: 'b', name: '乙', portrait: { url: 'https://example.com/b.png' } },
        { npc_id: 'c', name: '丙', standing_portrait: { url: 'https://example.com/c.png' } },
      ]),
      beats: ref([
        makeBeat(0, 'a', '甲'),
        makeBeat(1, 'b', '乙'),
        makeBeat(2, 'c', '丙'),
      ]),
      currentIndex: ref(2),
    })

    expect(result.actors.value).toHaveLength(2)
    expect(result.actors.value.map((a) => ({ id: a.actorId, kind: a.modelKind, slot: a.slot }))).toEqual([
      { id: 'b', kind: 'avatar_card', slot: 'left13' },
      { id: 'c', kind: 'standing_portrait', slot: 'right13' },
    ])

    unmount()
  })
})
