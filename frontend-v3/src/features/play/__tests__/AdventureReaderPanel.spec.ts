import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '@/api/client'
import AdventureReaderPanel from '../AdventureReaderPanel.vue'

vi.mock('@/api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/client')>()
  return {
    ...actual,
    api: vi.fn(),
  }
})

const catalog = {
  sections: [
    { ref: 'source_section:ch1', id: 'ch1', title: 'Harbor Brief', path: ['Harbor Brief'], parent_ref: null, order: 1, block_count: 2 },
  ],
  blocks: [
    { ref: 'source_block:terms', id: 'terms', name: 'Commission Terms', section_ref: 'source_section:ch1', section_path: ['Harbor Brief'], order: 1, chars: 20, provenance_kind: 'authored' },
    { ref: 'source_block:oil', id: 'oil', name: 'Oil Rumor', section_ref: 'source_section:ch1', section_path: ['Harbor Brief'], order: 2, chars: 30, provenance_kind: 'extracted' },
  ],
}

const scenePayload = {
  ok: true, available: true, run_id: 'run-1',
  scene_view: { current_scene: 'scene:tavern', scene_status: 'focused' },
  progress: { focused_node_id: 'tavern_commission', active_nodes: ['tavern_commission'] },
  source_catalog: catalog,
  reveals: [
    { ref: 'handout:commission_note', name: 'Commission Note', image_url: '/api/games/web%7Cg/adventure-reveals/image?ref=handout%3Acommission_note' },
    { ref: 'handout:hidden', name: 'Hidden Letter', image_url: '' },
  ],
  shared_sources: { status: 'pending-r1-6', resolution: 'adventure-local-only' },
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

describe('AdventureReaderPanel', () => {
  it('loads current scene, reads blocks and opens revealed handout images', async () => {
    vi.mocked(api).mockImplementation(async (path: string) => {
      if (path.includes('/gm/scene')) return scenePayload
      if (path.includes('ref=source_section%3Ach1')) {
        return { ok: true, ref: 'source_section:ch1', blocks: [catalog.blocks[0]], next_cursor: 'source_block:terms' }
      }
      if (path.includes('ref=source_block%3Aterms') && path.includes('/gm/relations')) {
        return { ref: 'source_block:terms', see_also: ['source_block:oil'] }
      }
      if (path.includes('ref=source_block%3Aterms')) {
        return { ok: true, block: { ...catalog.blocks[0], text: 'FULL_COMMISSION_TEXT' } }
      }
      return { ok: true }
    })

    const wrapper = mount(AdventureReaderPanel, {
      props: { gameKey: 'web|g', runId: 'run-1', isGm: true },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('Harbor Brief')
    expect(wrapper.text()).toContain('Commission Terms')
    expect(wrapper.text()).toContain('Commission Note')
    expect(wrapper.text()).not.toContain('Hidden Letter')

    await wrapper.findAll('button').find(btn => btn.text().includes('Commission Terms'))?.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('FULL_COMMISSION_TEXT')
    expect(wrapper.text()).toContain('source_block:oil')

    await wrapper.findAll('button').find(btn => btn.text().includes('Return to current scene'))?.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('scene:tavern')
    wrapper.unmount()
  })

  it('shows GM-only hint for non-GM viewers without calling reader APIs', () => {
    const wrapper = mount(AdventureReaderPanel, {
      props: { gameKey: 'web|g', runId: 'run-1', isGm: false },
    })
    expect(wrapper.text()).toContain('The adventure reader is available to the GM only.')
    expect(api).not.toHaveBeenCalled()
  })
})
