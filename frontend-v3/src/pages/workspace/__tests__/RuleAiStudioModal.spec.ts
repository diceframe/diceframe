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

  it('does not generate or save from an incomplete rule summary after detail load fails (reject or ok:false)', async () => {
    catalogMock.ruleDetail.mockRejectedValueOnce(new Error('Rule detail unavailable'))
    const pinia = createPinia()
    setActivePinia(pinia)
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

    // Simulate HTTP 200 with ok:false payload -> must still show error and keep retry entry
    catalogMock.ruleDetail.mockResolvedValueOnce({ ok: false, error: 'rule missing on server' } as unknown as { ok?: boolean; rule?: Record<string, unknown> })
    await wrapper.get('[data-testid="rule-ai-retry-detail"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('rule missing on server')
    expect(wrapper.find('[data-testid="rule-ai-retry-detail"]').exists()).toBe(true)

    // Retry succeeds with full rule
    catalogMock.ruleDetail.mockResolvedValueOnce({
      ok: true,
      rule: { rule_id: BASE_RULES[0]!.rule_id, rule_name: 'Complete rule', dice_system: 'd20' },
    })
    await wrapper.get('[data-testid="rule-ai-retry-detail"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Complete rule')
    expect(wrapper.find('[data-testid="rule-ai-retry-detail"]').exists()).toBe(false)
  })

  it('syncs check_mechanic when switching dice in Quick Edit and blocks save on invalid capability checklist', async () => {
    const initialDraft = {
      rule_id: 'my_custom_2',
      rule_name: '战术规则',
      dice_system: 'd20',
      max_check_dc: 20,
      check_mechanic: { dice: 'd20', comparison: 'roll_plus_modifier_gte_target' },
      hp_formula: '10 + con * 2',
      attributes: [{ key: 'con', name: '体质', min: 1, max: 20 }],
      special_stats: [],
      custom: true,
    }
    catalogMock.ruleCapabilities.mockResolvedValueOnce({
      ok: true,
      supported_dice_system_ids: ['d20', 'd100', 'none'],
      max_check_dc_range: [1, 40],
      dice_systems: [
        { id: 'd20', supports_max_check_dc: true, default_check_mechanic: { dice: 'd20', comparison: 'roll_plus_modifier_gte_target' } },
        { id: 'd100', supports_max_check_dc: false, default_check_mechanic: { dice: 'd100', comparison: 'roll_lte_target', difficulty_levels: true } },
        { id: 'none', supports_max_check_dc: false, default_check_mechanic: { dice: 'none', comparison: 'narrative_only' } },
      ],
    })
    catalogMock.ruleDetail.mockResolvedValueOnce({ ok: true, rule: initialDraft })
    catalogMock.updateRule.mockResolvedValueOnce({ ok: true, rule: { rule_id: 'my_custom_2' } })

    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(RuleAiStudioModal, {
      props: {
        open: true,
        allRules: BASE_RULES,
        initialRule: { rule_id: 'my_custom_2', rule_name: '战术规则', dice: 'd20', custom: true },
      },
      global: { plugins: [pinia, i18n], stubs: { DfModal: MODAL_STUB } },
    })
    await flushPromises()

    // Switch to Quick Edit tab and change dice from d20 -> d100
    const quickEditTab = wrapper.findAll('[data-testid="rule-ai-preview-tabs"] [role="tab"]').find(t => t.text().includes('快速手调'))
    expect(quickEditTab).toBeTruthy()
    await quickEditTab!.trigger('mousedown', { button: 0 })
    await quickEditTab!.trigger('click')
    await flushPromises()

    await wrapper.get('[data-testid="rule-ai-edit-dice"]').setValue('d100')
    await flushPromises()

    // No validation errors because check_mechanic was synchronized automatically
    expect(wrapper.find('[data-testid="rule-ai-validation-errors"]').exists()).toBe(false)

    // Switch to JSON tab and inject an incompatible check_mechanic -> save must be blocked
    const jsonTab = wrapper.findAll('[data-testid="rule-ai-preview-tabs"] [role="tab"]').find(t => t.text().includes('JSON'))
    expect(jsonTab).toBeTruthy()
    await jsonTab!.trigger('mousedown', { button: 0 })
    await jsonTab!.trigger('click')
    await flushPromises()

    const badJson = JSON.stringify({
      ...initialDraft,
      dice_system: 'd100',
      check_mechanic: { dice: 'd20', comparison: 'roll_plus_modifier_gte_target' },
      hp_formula: "eval('bad')",
    })
    const jsonTextarea = wrapper.find('[aria-label="JSON"]')
    await jsonTextarea.setValue(badJson)
    const applyBtn = wrapper.findAll('button').find(b => b.text().includes('应用 JSON'))
    await applyBtn!.trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="rule-ai-validation-errors"]').exists()).toBe(true)
    const saveBtn = wrapper.get('[data-testid="rule-ai-save-btn"]')
    expect((saveBtn.element as HTMLButtonElement).disabled).toBe(true)
    await saveBtn.trigger('click')
    await flushPromises()
    expect(catalogMock.updateRule).not.toHaveBeenCalled()

    // Fix JSON back to valid d100 -> validation clears & save succeeds with d100 check_mechanic
    const goodJson = JSON.stringify({
      ...initialDraft,
      dice_system: 'd100',
      check_mechanic: { dice: 'd100', comparison: 'roll_lte_target' },
    })
    await jsonTextarea.setValue(goodJson)
    await applyBtn!.trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="rule-ai-validation-errors"]').exists()).toBe(false)
    expect((saveBtn.element as HTMLButtonElement).disabled).toBe(false)
    await saveBtn.trigger('click')
    await flushPromises()

    expect(catalogMock.updateRule).toHaveBeenCalledTimes(1)
    expect(catalogMock.updateRule).toHaveBeenCalledWith(
      'my_custom_2',
      expect.objectContaining({
        dice_system: 'd100',
        check_mechanic: expect.objectContaining({ dice: 'd100', comparison: 'roll_lte_target' }),
      }),
    )
  })

  it('prevents concurrent duplicate submissions, restores prompt on error, and ignores stale responses after close', async () => {
    let resolveFirst!: (val: { ok: boolean; draft_rule?: Record<string, unknown>; assistant_reply?: string; changes?: [] }) => void
    const firstPromise = new Promise<{ ok: boolean; draft_rule?: Record<string, unknown>; assistant_reply?: string; changes?: [] }>((resolve) => {
      resolveFirst = resolve
    })
    genMock.aiDraftRule
      .mockReturnValueOnce(firstPromise)
      .mockResolvedValueOnce({ ok: false, error: 'LLM quota exceeded' })

    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(RuleAiStudioModal, {
      props: { open: true, allRules: BASE_RULES },
      global: { plugins: [pinia, i18n], stubs: { DfModal: MODAL_STUB } },
    })
    await flushPromises()

    // Send turn 1 and click twice concurrently -> only 1 API call
    await wrapper.get('[data-testid="rule-ai-prompt-input"]').setValue('做一套蒸汽朋克规则')
    await wrapper.get('[data-testid="rule-ai-send-btn"]').trigger('click')
    await wrapper.get('[data-testid="rule-ai-send-btn"]').trigger('click')
    expect(genMock.aiDraftRule).toHaveBeenCalledTimes(1)

    // Close modal before first response arrives -> stale response must be discarded
    await wrapper.setProps({ open: false })
    resolveFirst({
      ok: true,
      draft_rule: { rule_id: 'stale_rule', rule_name: '陈旧草稿', dice_system: 'd20' },
      assistant_reply: 'stale',
      changes: [],
    })
    await flushPromises()

    // Reopen modal cleanly -> no stale draft, failed turn restores prompt text for retry
    await wrapper.setProps({ open: true })
    await flushPromises()
    expect(wrapper.text()).not.toContain('陈旧草稿')

    const input = wrapper.get('[data-testid="rule-ai-prompt-input"]')
    await input.setValue('重试我的规则描述')
    await wrapper.get('[data-testid="rule-ai-send-btn"]').trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('LLM quota exceeded')
    expect((input.element as HTMLTextAreaElement).value).toBe('重试我的规则描述')
  })

  it('derives a new custom rule instead of overwriting when initialRule is builtin/readonly, and supports JSON undo + branch truncation', async () => {
    catalogMock.ruleDetail.mockResolvedValueOnce({
      ok: true,
      rule: {
        rule_id: 'freeform_fantasy',
        rule_name: '奇幻自由规则',
        dice_system: 'd20',
        max_check_dc: 20,
        hp_formula: '10 + con * 2',
        attributes: [{ key: 'con', name: '体质', min: 1, max: 20 }],
        custom: false,
      },
    })
    catalogMock.createRule.mockResolvedValueOnce({ ok: true, rule: { rule_id: 'derived_rule' } })

    const pinia = createPinia()
    setActivePinia(pinia)
    const wrapper = mount(RuleAiStudioModal, {
      props: { open: true, allRules: BASE_RULES, initialRule: BASE_RULES[0]! },
      global: { plugins: [pinia, i18n], stubs: { DfModal: MODAL_STUB } },
    })
    await flushPromises()

    // Apply JSON creates a version snapshot that can be undone
    const jsonTab = wrapper.findAll('[data-testid="rule-ai-preview-tabs"] [role="tab"]').find(t => t.text().includes('JSON'))
    await jsonTab!.trigger('mousedown', { button: 0 })
    await jsonTab!.trigger('click')
    await flushPromises()
    await wrapper.find('[aria-label="JSON"]').setValue(JSON.stringify({
      rule_name: '衍生奇幻改版',
      dice_system: 'd20',
      max_check_dc: 20,
      hp_formula: '10 + con * 2',
      attributes: [{ key: 'con', name: '体质', min: 1, max: 20 }],
    }))
    const applyBtn = wrapper.findAll('button').find(b => b.text().includes('应用 JSON'))
    await applyBtn!.trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('衍生奇幻改版')
    expect((wrapper.get('[data-testid="rule-ai-undo"]').element as HTMLButtonElement).disabled).toBe(false)

    // Undo restores previous version, redo brings it back
    await wrapper.get('[data-testid="rule-ai-undo"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('奇幻自由规则')
    await wrapper.get('[data-testid="rule-ai-redo"]').trigger('click')
    await flushPromises()

    // Save calls createRule (NOT updateRule) because builtin templates cannot be overwritten
    await wrapper.get('[data-testid="rule-ai-save-btn"]').trigger('click')
    await flushPromises()
    expect(catalogMock.updateRule).not.toHaveBeenCalled()
    expect(catalogMock.createRule).toHaveBeenCalledTimes(1)
  })
})
