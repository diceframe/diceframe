import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { i18n } from '@/lib/i18n'
import { catalogApi, generationApi } from '@/api/endpoints'
import type { RuleSummary } from '@/api/types'
import RuleAiStudioModal from '../RuleAiStudioModal.vue'

vi.mock('@/api/endpoints', () => ({
  catalogApi: {
    ruleCapabilities: vi.fn(),
    ruleDetail: vi.fn(),
    createRule: vi.fn(),
    updateRule: vi.fn(),
  },
  generationApi: {
    aiDraftRule: vi.fn(),
  },
}))

enableAutoUnmount(afterEach)
const catalogMock = vi.mocked(catalogApi)
const genMock = vi.mocked(generationApi)

const BASE_RULES: RuleSummary[] = [
  { rule_id: 'freeform_fantasy', rule_name: '奇幻自由规则', dice: 'd20', gm_title: 'GM' },
]

const MODAL_STUB = {
  props: ['open', 'title', 'subtitle', 'width'],
  template: '<div v-if="open" data-testid="modal-stub"><slot /><slot name="footer" /></div>',
}

describe('RuleAiStudioModal (multi-turn AI rule co-creation)', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    setActivePinia(createPinia())
    vi.resetAllMocks()
    catalogMock.ruleCapabilities.mockResolvedValue({
      ok: true,
      supported_dice_system_ids: ['d20', 'd100', 'none'],
    })
  })

  it('supports turn 1 draft -> turn 2 refine with diff -> undo/redo -> test roll -> explicit save', async () => {
    const draftV1 = {
      rule_id: 'ai_cultivation_1',
      rule_name: '青云修仙录',
      gm_title: '掌门',
      dice_system: 'd100',
      hp_formula: '10 + root * 2',
      attributes: [{ key: 'root', name: '灵根', min: 10, max: 90 }],
      special_stats: [{ key: 'qi', name: '灵力', max: 100, initial: 50 }],
      skills: [{ key: 'alchemy', name: '炼丹' }],
      gm_prompt_appendix: '重视境界突破与天劫。',
    }
    const draftV2 = {
      ...draftV1,
      hp_formula: '15 + root * 2',
      special_stats: [
        { key: 'qi', name: '灵力', max: 120, initial: 60 },
        { key: 'demon', name: '心魔值', max: 100, initial: 0 },
      ],
    }

    genMock.aiDraftRule
      .mockResolvedValueOnce({
        ok: true,
        mode: 'create',
        draft_rule: draftV1,
        assistant_reply: '已起草《青云修仙录》d100 规则。',
        changes: [{ kind: 'field', op: 'added', key: 'rule_name', label: 'rule_name' }],
      })
      .mockResolvedValueOnce({
        ok: true,
        mode: 'refine',
        draft_rule: draftV2,
        assistant_reply: '已新增心魔值资源并提升生命公式。',
        changes: [
          { kind: 'special_stat', op: 'added', key: 'demon', label: '心魔值' },
          { kind: 'field', op: 'changed', key: 'hp_formula', label: 'hp_formula' },
        ],
      })
    catalogMock.createRule.mockResolvedValueOnce({ ok: true, rule: { rule_id: 'ai_cultivation_1' } })

    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(RuleAiStudioModal, {
      props: { open: true, allRules: BASE_RULES },
      global: { plugins: [pinia, i18n], stubs: { DfModal: MODAL_STUB } },
    })
    await flushPromises()

    // Turn 1: create draft (no disk write yet!)
    await wrapper.get('[data-testid="rule-ai-prompt-input"]').setValue('做一套修仙 d100 规则')
    await wrapper.get('[data-testid="rule-ai-send-btn"]').trigger('click')
    await flushPromises()

    expect(catalogMock.createRule).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('青云修仙录')
    expect(wrapper.text()).toContain('灵力')

    // Turn 2: refine draft
    await wrapper.get('[data-testid="rule-ai-prompt-input"]').setValue('加一个心魔值资源条')
    await wrapper.get('[data-testid="rule-ai-send-btn"]').trigger('click')
    await flushPromises()

    expect(genMock.aiDraftRule).toHaveBeenNthCalledWith(2, expect.objectContaining({
      current_draft: expect.objectContaining({ rule_name: '青云修仙录' }),
      history: expect.arrayContaining([
        expect.objectContaining({ role: 'user', content: '做一套修仙 d100 规则' }),
      ]),
    }))
    expect(wrapper.text()).toContain('心魔值')

    // Undo back to v1 -> 心魔值 disappears from preview; Redo -> returns
    await wrapper.get('[data-testid="rule-ai-undo"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="rule-ai-draft-preview"]').text()).not.toContain('心魔值')

    await wrapper.get('[data-testid="rule-ai-redo"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="rule-ai-draft-preview"]').text()).toContain('心魔值')

    // Live check simulator works inside preview
    await wrapper.get('[data-testid="rule-ai-sim-roll"]').trigger('click')
    expect(wrapper.find('[data-testid="rule-ai-sim-result"]').exists()).toBe(true)

    // Explicit save writes to disk once
    await wrapper.get('[data-testid="rule-ai-save-btn"]').trigger('click')
    await flushPromises()
    expect(catalogMock.createRule).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('saved')?.[0]).toEqual(['ai_cultivation_1'])
  })

  it('loads existing custom rule for multi-turn AI refinement and saves via updateRule', async () => {
    const existing: RuleSummary = { rule_id: 'my_custom_1', rule_name: '旧规则', dice: 'd20', custom: true }
    const fullExisting = {
      rule_id: 'my_custom_1',
      rule_name: '旧规则',
      dice_system: 'd20',
      hp_formula: '10 + con',
      attributes: [{ key: 'con', name: '体质', min: 1, max: 20 }],
      special_stats: [],
      custom: true,
    }
    catalogMock.ruleDetail.mockResolvedValueOnce({ ok: true, rule: fullExisting })
    genMock.aiDraftRule.mockResolvedValueOnce({
      ok: true,
      mode: 'refine',
      draft_rule: { ...fullExisting, rule_name: '精修后规则' },
      assistant_reply: '已更名并优化结构。',
      changes: [{ kind: 'field', op: 'changed', key: 'rule_name', label: 'rule_name' }],
    })
    catalogMock.updateRule.mockResolvedValueOnce({ ok: true, rule: { rule_id: 'my_custom_1' } })

    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(RuleAiStudioModal, {
      props: { open: true, allRules: BASE_RULES, initialRule: existing },
      global: { plugins: [pinia, i18n], stubs: { DfModal: MODAL_STUB } },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('旧规则')
    await wrapper.get('[data-testid="rule-ai-prompt-input"]').setValue('把名字改成精修后规则')
    await wrapper.get('[data-testid="rule-ai-send-btn"]').trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('精修后规则')
    await wrapper.get('[data-testid="rule-ai-save-btn"]').trigger('click')
    await flushPromises()
    expect(catalogMock.updateRule).toHaveBeenCalledWith('my_custom_1', expect.objectContaining({ rule_name: '精修后规则' }))
  })
})



it('does not generate or save from an incomplete rule summary after detail load fails', async () => {
  catalogMock.ruleDetail.mockRejectedValueOnce(new Error('Rule detail unavailable'))
  const pinia = createPinia()
  const wrapper = mount(RuleAiStudioModal, {
    props: { open: true, allRules: BASE_RULES, initialRule: BASE_RULES[0]! },
    global: { plugins: [pinia, i18n], stubs: { DfModal: MODAL_STUB } },
  })
  await flushPromises()

  expect(wrapper.text()).toContain('Rule detail unavailable')
  await wrapper.get('[data-testid="rule-ai-prompt-input"]').setValue('Change rule')
  await wrapper.get('[data-testid="rule-ai-send-btn"]').trigger('click')
  await wrapper.get('[data-testid="rule-ai-save-btn"]').trigger('click')
  await flushPromises()
  expect(genMock.aiDraftRule).not.toHaveBeenCalled()
  expect(catalogMock.updateRule).not.toHaveBeenCalled()

  catalogMock.ruleDetail.mockResolvedValueOnce({
    ok: true,
    rule: { rule_id: BASE_RULES[0]!.rule_id, rule_name: 'Complete rule', dice_system: 'd20' },
  })
  await wrapper.get('[data-testid="rule-ai-retry-detail"]').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('Complete rule')
})
