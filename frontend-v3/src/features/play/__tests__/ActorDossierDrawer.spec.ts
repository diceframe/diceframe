import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { api } from '@/api/client'
import { registerRulesetUi, resetRulesetUiRegistry } from '@/features/rulesets/uiRegistry'
import { useActorDossier } from '@/composables/useActorDossier'
import ActorDossierDrawer from '../ActorDossierDrawer.vue'

vi.mock('@/api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/client')>()
  return { ...actual, api: vi.fn() }
})

vi.mock('@/components/ui/DfDrawer.vue', () => ({
  default: defineComponent({
    name: 'DfDrawerStub',
    props: { open: { type: Boolean, default: false }, title: String, subtitle: String },
    setup(props, { slots }) {
      return () => props.open ? h('section', [
        h('h2', props.title || ''),
        slots.default?.(),
      ]) : null
    },
  }),
}))

const dossierPayload = {
  ok: true,
  ref: 'npc:keeper',
  name: 'Keeper Marrow',
  permissions: { gm_only: true, run_id: 'run-1', player_has_secret_access: false },
  roleplay: {
    actor_view_declared: true,
    truth: [{ ref: 'source_block:truth', name: 'Keeper Truth', role: 'gm_guidance', section_path: ['Records'], text: 'SECRET_TRUTH' }],
    knowledge: [{ ref: 'source_block:truth', name: 'Keeper Truth', text: 'SECRET_TRUTH' }],
    dialogue: [{ ref: 'source_block:lines', name: 'Keeper Lines', text: 'SPEAKABLE_LINES' }],
    exposure: [{ ref: 'source_block:lines', usage_hint: 'When questioned' }],
    description: 'Keeper',
  },
  mechanics: { available: false, statblock: null, template_ref: 'npc:keeper' },
  run: { known_refs: [], revealed: ['handout:note'], active_nodes: ['opening'], closed_nodes: [], focused_node_id: 'opening', scene_anchor: '' },
  source: { source_refs: [{ ref: 'source_block:truth', role: 'gm_guidance' }], actor_view: { dialogue_refs: ['source_block:lines'] }, provenance: [], see_also_refs: [] },
}

const MockMechanicsCard = defineComponent({
  name: 'MockMechanicsCard',
  props: { statblock: { type: Object, default: null }, available: { type: Boolean, default: false } },
  setup(props) {
    return () => h('div', props.available ? 'MOCK_MECHANICS_CARD' : 'MOCK_NO_STATBLOCK')
  },
})

async function clickTab(wrapper: ReturnType<typeof mount>, label: string) {
  const btn = wrapper.findAll('button').find(item => item.text().includes(label))
  if (!btn) throw new Error(`tab not found: ${label}`)
  await btn.trigger('pointerdown')
  await btn.trigger('mousedown')
  await btn.trigger('click')
}

beforeEach(() => {
  setActivePinia(createPinia())
  resetRulesetUiRegistry()
  vi.clearAllMocks()
  vi.mocked(api).mockResolvedValue(dossierPayload)
})

describe('ActorDossierDrawer', () => {
  it('shares one identity across four entry points and shows truth plus speakable lines to GM', async () => {
    const Spy = defineComponent({
      setup() {
        const entries = [useActorDossier(), useActorDossier(), useActorDossier(), useActorDossier()]
        return () => h('div', entries.map(entry => h('button', {
          type: 'button',
          onClick: () => { void entry.openActor('web|g', 'run-1', 'npc:keeper') },
        }, 'open')))
      },
    })
    const spyWrapper = mount(Spy)
    for (const btn of spyWrapper.findAll('button')) await btn.trigger('click')
    await flushPromises()
    expect(vi.mocked(api)).toHaveBeenCalledTimes(4)
    expect(new Set(vi.mocked(api).mock.calls.map(call => String(call[0]))).size).toBe(1)
    expect(String(vi.mocked(api).mock.calls[0][0])).toContain('/gm/actor?run_id=run-1&ref=npc%3Akeeper')
    spyWrapper.unmount()

    const wrapper = mount(ActorDossierDrawer, { props: { gameKey: 'web|g', runId: 'run-1' } })
    await flushPromises()
    expect(wrapper.text()).toContain('SECRET_TRUTH')
    expect(wrapper.text()).toContain('SPEAKABLE_LINES')
    expect(wrapper.text()).toContain('When questioned')
    wrapper.unmount()
  })

  it('resolves mechanics card via registry and shows explicit empty for mock runtimes', async () => {
    const wrapper = mount(ActorDossierDrawer, { props: { gameKey: 'web|g', runId: 'run-1', ruleId: 'mock:runtime' } })
    await flushPromises()
    await clickTab(wrapper, 'Mechanics')
    expect(wrapper.text()).toContain('No statblock declared.')
    wrapper.unmount()

    registerRulesetUi({ ids: ['mock:runtime'], actorDossierPanel: MockMechanicsCard })
    const registered = mount(ActorDossierDrawer, { props: { gameKey: 'web|g', runId: 'run-1', ruleId: 'mock:runtime' } })
    await flushPromises()
    await clickTab(registered, 'Mechanics')
    expect(registered.text()).toContain('MOCK_NO_STATBLOCK')
    registered.unmount()
  })
})
