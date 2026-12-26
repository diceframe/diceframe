import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import CreatorOverviewDashboard from '../CreatorOverviewDashboard.vue'
import type { ProjectBlueprintSummary } from '@/features/creator/blueprintNav'

function makeBlueprint(withEntity = false): ProjectBlueprintSummary {
  return {
    name: 'Harbor Mystery',
    id: 'harbor-mystery',
    version: '1.0.0',
    description: 'Foggy harbor',
    groups: [],
    stats: { scenes: 1, chapters: 1, npcs: withEntity ? 1 : 0, lorebooks: 0, rules: 0, assets: 0, tools: 0 },
    readiness: [
      {
        id: 'depth',
        labelKey: 'creatorCheckDepthLabel',
        hintKey: 'creatorCheckDepthHint',
        done: withEntity,
        targetView: withEntity ? 'entity' : 'overview',
        targetPath: withEntity ? 'content/npcs/ferryman.json' : undefined,
        aiPromptKey: 'creatorAiPromptAdvNpcs',
      },
    ],
    readinessDoneCount: withEntity ? 1 : 0,
    suite: {
      mode: 'single_content_pack',
      primaryType: 'content-pack',
      hasStaticContent: true,
      hasExecutableCode: false,
      hasThemeOrVoice: false,
      detectedModules: ['adventure'],
      companionPackages: [],
    },
  }
}

describe('CreatorOverviewDashboard readiness actions', () => {
  it('opens add/import module modal when clicking depth checklist before any entity/lorebook exists', async () => {
    const wrapper = mount(CreatorOverviewDashboard, {
      props: { blueprint: makeBlueprint(false) },
    })
    const liButtons = wrapper.findAll('ul li button')
    const goEditBtn = liButtons[liButtons.length - 1]
    expect(goEditBtn).toBeTruthy()
    await goEditBtn!.trigger('click')
    expect(wrapper.emitted('open-add-modal')).toHaveLength(1)
    expect(wrapper.emitted('navigate')).toBeFalsy()
  })

  it('navigates directly to entity editor when an entity file already exists', async () => {
    const wrapper = mount(CreatorOverviewDashboard, {
      props: { blueprint: makeBlueprint(true) },
    })
    const liButtons = wrapper.findAll('ul li button')
    const goEditBtn = liButtons[liButtons.length - 1]
    expect(goEditBtn).toBeTruthy()
    await goEditBtn!.trigger('click')
    expect(wrapper.emitted('navigate')?.[0]).toEqual(['entity', 'content/npcs/ferryman.json'])
    expect(wrapper.emitted('open-add-modal')).toBeFalsy()
  })
})
