import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import { i18n } from '@/lib/i18n'
import CampaignOverviewCard from '../../CampaignOverviewCard.vue'
import { campaignShouldOpenCombat } from '../campaignSupport'

const defaults = {
  tone: 'Heroic adventure',
  difficulty: 'standard',
  content_rating: 'teen',
  session_length_minutes: 120,
  pvp_policy: 'consent',
  safety_tool: 'pause_and_check',
  lines: [],
  veils: [],
  table_rules: ['Share spotlight'],
  coach_enabled: true,
}

type Rec = Record<string, unknown>

function fixture(state: 'new' | 'pending' | 'tutorial' = 'new') {
  const locked = state === 'tutorial'
  const campaign: Rec = {
    automation: { mode: locked ? 'assist' : 'auto' },
    session_zero_defaults: defaults,
    session_zero: {
      status: locked ? 'locked' : state,
      revision: state === 'new' ? 0 : 1,
      agreement: locked ? defaults : null,
      pending_agreement: state === 'pending' ? defaults : null,
      responses: {},
    },
    proposals: [],
    entities: { task: [], clue: [], fact: [], item: [], relationship: [] },
    chapter_summaries: [],
    tutorial: {
      status: locked ? 'active' : 'not_started',
      coach_enabled: true,
      adventure: {
        id: 'lanterns_of_greymoor',
        name: 'Lost Lanterns',
        summary: 'Starter',
        estimated_minutes: 90,
        chapter_count: 3,
      },
      requirement_met: false,
      history: [],
      hints_used: {},
      current_step: locked
        ? {
            id: 'thorn_ambush',
            chapter_id: 'thorn_glade',
            title: 'First Encounter',
            narration: 'A goblin appears.',
            objective: 'Finish combat.',
            hint: 'Move or shoot.',
            requires: 'combat_ended',
            encounter_preset_id: 'first_skirmish',
            choices: [
              {
                id: 'secure_the_glade',
                label: 'Search',
                description: 'Search after combat.',
                next_step_id: 'restore',
              },
            ],
          }
        : null,
    },
  }
  const actions: Rec[] = state === 'new'
    ? [{ type: 'session_zero.propose', label: 'Propose', expected_version: 0, defaults }]
    : state === 'pending'
      ? [{ type: 'session_zero.respond', label: 'Respond', expected_version: 1, options: ['accept', 'request_changes'] }]
      : [
          { type: 'tutorial.choose', label: 'Choose', expected_version: 1, choice_ids: ['secure_the_glade'], requirement_met: false },
          { type: 'tutorial.hint', label: 'Hint', expected_version: 1 },
          { type: 'tutorial.coach.set', label: 'Coach', expected_version: 1 },
        ]
  return { campaign, actions }
}

function tutorialStep(campaign: Rec): Rec {
  return (campaign.tutorial as Rec).current_step as Rec
}

function tutorial(campaign: Rec): Rec {
  return campaign.tutorial as Rec
}

function mountCard(
  data: { campaign: Rec; actions: Rec[] },
  props: Record<string, unknown> = {},
) {
  return mount(CampaignOverviewCard, {
    global: { plugins: [i18n] },
    props: {
      campaign: data.campaign,
      actions: data.actions,
      isGm: true,
      ...props,
    },
  })
}

function emittedPayloads(wrapper: ReturnType<typeof mountCard>, event = 'submit'): Rec[] {
  return (wrapper.emitted(event) || []).map(call => call[0] as Rec)
}

describe('CampaignOverviewCard', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('creates a Session 0 proposal without silently locking it', async () => {
    const wrapper = mountCard(fixture('new'))
    const textareas = wrapper.findAll('[data-testid="campaign-agreement-grid"] textarea')
    await textareas[0].setValue('Body horror\nChild harm')
    const buttons = wrapper.findAll('[data-testid="campaign-agreement-grid"] button')
    await buttons[buttons.length - 1].trigger('click')

    const payloads = emittedPayloads(wrapper)
    expect(payloads).toHaveLength(1)
    expect(payloads[0]).toMatchObject({
      type: 'session_zero.propose',
      agreement: { lines: ['Body horror', 'Child harm'] },
    })
    expect(payloads[0].type).not.toBe('session_zero.lock')
    wrapper.unmount()
  })

  it('offers a one-click recommended start for a solo beginner', async () => {
    const data = fixture('new')
    data.actions.unshift({ type: 'session_zero.quick_start', label: 'Quick start', expected_version: 0 })
    const wrapper = mountCard(data)

    expect(wrapper.get('[data-testid="campaign-quick-start"]').text()).toContain('第一次玩？一分钟开始冒险')
    await wrapper.get('[data-testid="campaign-quick-start"] button').trigger('click')

    expect(emittedPayloads(wrapper)[0]).toMatchObject({ type: 'session_zero.quick_start' })
    wrapper.unmount()
  })

  it('localizes campaign values and default table rules, then writes canonical English back', async () => {
    const data = fixture('new')
    ;(data.campaign.session_zero_defaults as Rec).table_rules = ['Share spotlight']
    const wrapper = mountCard(data)

    const selects = wrapper.findAll('[data-testid="campaign-agreement-grid"] select')
    expect(selects[0].text()).toContain('英雄冒险，保留轻松幽默')
    expect(selects[1].text()).toContain('剧情优先')
    expect(selects[1].text()).not.toContain('Story')
    expect(selects[2].text()).toContain('青少年')
    expect(selects[3].text()).toContain('仅经同意')

    const textareas = wrapper.findAll('[data-testid="campaign-agreement-grid"] textarea')
    expect((textareas[2].element as HTMLTextAreaElement).value).toBe('让每位玩家都有表现机会')

    const buttons = wrapper.findAll('[data-testid="campaign-agreement-grid"] button')
    await buttons[buttons.length - 1].trigger('click')
    expect(emittedPayloads(wrapper)[0]).toMatchObject({
      type: 'session_zero.propose',
      agreement: { table_rules: ['Share spotlight'] },
    })
    wrapper.unmount()
  })

  it('localizes tutorial chapters, records, and status labels in Chinese', async () => {
    const data = fixture('tutorial')
    data.campaign.proposals = [{
      proposal_id: 'p1', entity_id: 'task:test', kind: 'task', title: '寻找灯火',
      summary: '查清熄灯原因。', visibility: 'public', status: 'pending',
    }]
    ;(data.campaign.entities as Record<string, Rec[]>).task = [{
      id: 'task:test', kind: 'task', title: '寻找灯火', summary: '查清熄灯原因。',
      visibility: 'public', status: 'confirmed',
    }]
    const wrapper = mountCard(data)

    expect(wrapper.get('[data-testid="campaign-adventure-status"]').text()).toContain('第二章：荆棘林地')
    expect(wrapper.get('[data-testid="campaign-adventure-status"]').text()).toContain('进行中')
    await wrapper.get('[data-campaign-tab="records"]').trigger('click')
    const recordsText = wrapper.get('[data-campaign-pane="records"]').text()
    expect(recordsText).toContain('任务 · 全员可见')
    expect(recordsText).toContain('已确认')
    wrapper.unmount()
  })

  it('keeps only a collapsed GM recovery path when automation cannot advance', async () => {
    const data = fixture('tutorial')
    const wrapper = mountCard(data)

    expect(wrapper.get('[data-testid="campaign-adventure-status"]').text()).toContain('当前目标')
    expect(wrapper.get('[data-testid="campaign-gm-fallback"]').attributes('open')).toBeUndefined()
    expect(wrapper.get('[data-testid="campaign-choice-grid"] button').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).not.toContain('Move or shoot.')
    expect(wrapper.emitted('submit')).toBeUndefined()
    wrapper.unmount()
  })

  it('lets the GM choose a tutorial branch and the player open authoritative combat tools', async () => {
    const data = fixture('tutorial')
    tutorial(data.campaign).requirement_met = true
    const wrapper = mountCard(data)
    await wrapper.get('[data-testid="campaign-choice-grid"] button').trigger('click')
    expect(emittedPayloads(wrapper)[0]).toMatchObject({
      type: 'tutorial.choose',
      choice_id: 'secure_the_glade',
    })
    wrapper.unmount()

    const combat = mountCard(fixture('tutorial'), { combatActive: true })
    await combat.get('[data-testid="campaign-combat-redirect"] button').trigger('click')
    expect(combat.emitted('navigate')).toEqual([['combat']])
    combat.unmount()
  })

  it('lets a player explicitly accept the current revision', async () => {
    const wrapper = mountCard(fixture('pending'), { isGm: false })
    const buttons = wrapper.findAll('[data-testid="campaign-responses"] button')
    await buttons[0].trigger('click')

    expect(emittedPayloads(wrapper)[0]).toMatchObject({
      type: 'session_zero.respond',
      response: 'accept',
    })
    wrapper.unmount()
  })

  it('locks the agreement from the responses area when the action is available', async () => {
    const data = fixture('pending')
    data.actions.push({ type: 'session_zero.lock', label: 'Lock', expected_version: 1 })
    const wrapper = mountCard(data, { isGm: false })
    const buttons = wrapper.findAll('[data-testid="campaign-responses"] button')
    await buttons[buttons.length - 1].trigger('click')
    expect(emittedPayloads(wrapper)[0]).toMatchObject({ type: 'session_zero.lock' })
    wrapper.unmount()
  })

  it('lets the GM persist a shared AI GM automation mode only when it changes', async () => {
    const data = fixture('tutorial')
    data.actions.push({ type: 'automation.set', label: 'Set automation', expected_version: 1, options: ['auto', 'assist', 'manual'], current: 'assist' })
    const wrapper = mountCard(data)
    await wrapper.get('[data-campaign-tab="rules"]').trigger('click')

    const buttons = wrapper.findAll('[data-testid="campaign-automation-card"] button')
    expect(wrapper.get('[data-testid="campaign-automation-card"]').text()).toContain('协助')
    await buttons[1].trigger('click')
    expect(wrapper.emitted('submit')).toBeUndefined()
    await buttons[2].trigger('click')
    expect(emittedPayloads(wrapper)[0]).toMatchObject({ type: 'automation.set', mode: 'manual' })
    wrapper.unmount()
  })

  it('reviews the locked agreement summary on the rules tab', async () => {
    const wrapper = mountCard(fixture('tutorial'))
    await wrapper.get('[data-campaign-tab="rules"]').trigger('click')
    const locked = wrapper.get('[data-testid="campaign-agreement-locked"]').text()
    expect(locked).toContain('英雄冒险')
    expect(locked).toContain('标准')
    expect(locked).toContain('青少年')
    wrapper.unmount()
  })

  it('commits, proposes, and resolves campaign records from the records tab', async () => {
    const data = fixture('tutorial')
    data.actions.push({ type: 'campaign.propose', label: 'Propose record', expected_version: 1 })
    data.actions.push({ type: 'campaign.proposal.resolve', label: 'Resolve record', expected_version: 1 })
    data.campaign.proposals = [{
      proposal_id: 'p1', entity_id: 'task:test', kind: 'task', title: '寻找灯火',
      summary: '查清熄灯原因。', visibility: 'public', status: 'pending',
    }]
    const wrapper = mountCard(data)
    await wrapper.get('[data-campaign-tab="records"]').trigger('click')

    const inputs = wrapper.findAll('[data-testid="campaign-record-form"] input')
    const summary = wrapper.get('[data-testid="campaign-record-form"] textarea')
    await inputs[0].setValue('寻找灯火')
    await summary.setValue('查清熄灯原因。')
    await wrapper.get('[data-testid="campaign-record-propose"]').trigger('click')
    expect(emittedPayloads(wrapper)[0]).toMatchObject({
      type: 'campaign.propose', kind: 'task', title: '寻找灯火', summary: '查清熄灯原因。',
    })
    expect(emittedPayloads(wrapper)[0].auto_confirm).toBeUndefined()

    await inputs[0].setValue('寻找灯火')
    await summary.setValue('查清熄灯原因。')
    await wrapper.get('[data-testid="campaign-record-commit"]').trigger('click')
    expect(emittedPayloads(wrapper)[1]).toMatchObject({
      type: 'campaign.propose', kind: 'task', title: '寻找灯火', summary: '查清熄灯原因。', auto_confirm: true,
    })

    const proposals = wrapper.findAll('[data-testid="campaign-pending-proposal"] button')
    await proposals[0].trigger('click')
    expect(emittedPayloads(wrapper)[2]).toMatchObject({
      type: 'campaign.proposal.resolve', proposal_id: 'p1', option: 'confirm',
    })
    await proposals[1].trigger('click')
    expect(emittedPayloads(wrapper)[3]).toMatchObject({
      type: 'campaign.proposal.resolve', proposal_id: 'p1', option: 'reject',
    })
    wrapper.unmount()
  })

  it('starts the guided adventure from the adventure card', async () => {
    const data = fixture('tutorial')
    tutorial(data.campaign).status = 'not_started'
    tutorial(data.campaign).current_step = null
    data.actions = [{ type: 'tutorial.start', label: 'Start', expected_version: 1 }]
    const wrapper = mountCard(data)
    await wrapper.get('[data-testid="campaign-adventure-card"] button').trigger('click')
    expect(emittedPayloads(wrapper)[0]).toMatchObject({
      type: 'tutorial.start',
      adventure_id: 'lanterns_of_greymoor',
    })
    wrapper.unmount()
  })

  it('shows completion copy instead of step controls when the adventure is finished', async () => {
    const data = fixture('tutorial')
    tutorial(data.campaign).status = 'completed'
    tutorial(data.campaign).current_step = null
    const wrapper = mountCard(data)
    expect(wrapper.get('[data-testid="campaign-adventure-card"]').text()).toContain('短篇冒险已完成')
    expect(wrapper.find('[data-testid="campaign-gm-fallback"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps multiplayer branch choices out of a player toolbox', async () => {
    const data = fixture('tutorial')
    tutorial(data.campaign).requirement_met = true
    const step = tutorialStep(data.campaign)
    step.choices = [
      { id: 'inspect_cold_ash', label: 'Inspect ash', description: 'Look closer.', next_step_id: 'keepers_plea' },
      { id: 'check_wagon_tracks', label: 'Check tracks', description: 'Search the wagon.', next_step_id: 'keepers_plea' },
    ]
    data.campaign.party_decision = {
      status: 'open', step_id: 'mistbound_road', choices: step.choices,
      submitted: {}, submitted_count: 0, total_players: 2,
    }
    data.actions = [{ type: 'party_decision.submit', label: 'Submit', expected_version: 1, choice_ids: ['inspect_cold_ash', 'check_wagon_tracks'], submitted: {} }]
    const wrapper = mountCard(data, { isGm: false })
    expect(wrapper.find('[data-testid="campaign-gm-fallback"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="campaign-choice-grid"]').exists()).toBe(false)
    expect(wrapper.emitted('submit')).toBeUndefined()
    wrapper.unmount()
  })

  it('lets the GM resolve an open party decision with an explicit branch', async () => {
    const data = fixture('tutorial')
    tutorial(data.campaign).requirement_met = true
    const step = tutorialStep(data.campaign)
    step.choices = [
      { id: 'inspect_cold_ash', label: 'Inspect ash', description: 'Look closer.', next_step_id: 'keepers_plea' },
      { id: 'check_wagon_tracks', label: 'Check tracks', description: 'Search the wagon.', next_step_id: 'keepers_plea' },
    ]
    data.campaign.party_decision = {
      status: 'open', step_id: 'mistbound_road', choices: step.choices,
      submitted: { ally: 'inspect_cold_ash' }, submitted_count: 1, total_players: 2,
    }
    data.actions = [{
      type: 'party_decision.resolve', label: 'Resolve', expected_version: 1,
      choice_ids: ['inspect_cold_ash', 'check_wagon_tracks'], submitted: { ally: 'inspect_cold_ash' },
    }]
    const wrapper = mountCard(data)
    const select = wrapper.get('[data-testid="campaign-party-resolve"] select')
    await select.setValue('check_wagon_tracks')
    await wrapper.get('[data-testid="campaign-party-resolve"] button').trigger('click')
    expect(emittedPayloads(wrapper)[0]).toMatchObject({
      type: 'party_decision.resolve', choice_id: 'check_wagon_tracks',
    })
    wrapper.unmount()
  })

  it('renders standard free play without tutorial controls or shared-log intents', async () => {
    const data = fixture('tutorial')
    data.campaign.tutorial = {
      status: 'unavailable', coach_enabled: false, adventure: {},
      requirement_met: false, history: [], hints_used: {}, current_step: null,
    }
    data.actions = []
    const wrapper = mountCard(data, { worldName: 'Selected Worldbook' })

    expect(wrapper.get('[data-testid="campaign-eyebrow"]').text()).toContain('高级规则 · 标准模式')
    const sandbox = wrapper.get('[data-testid="campaign-sandbox-card"]').text()
    expect(sandbox).toContain('公共行动框')
    expect(sandbox).toContain('Selected Worldbook')
    expect(wrapper.find('[data-testid="campaign-adventure-card"]').exists()).toBe(false)
    expect(wrapper.emitted('submit')).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps the guided adventure connected to the shared scene map', async () => {
    const wrapper = mountCard(fixture('tutorial'), {
      worldName: '灰沼边境',
      sceneName: '灰沼驿道',
      map: {
        active_map: { id: 'map-1', name: '灰沼驿道地图', mode: 'graph' },
        current_location_id: 'road',
        locations: [{ id: 'road', name: '驿道入口' }],
      },
    })
    const context = wrapper.get('[data-testid="campaign-shared-context"]').text()
    expect(context).toContain('灰沼边境')
    expect(context).toContain('驿道入口')
    expect(wrapper.get('[data-testid="campaign-adventure-status"]').text()).toContain('灰沼驿道')
    await wrapper.get('[data-testid="campaign-shared-context"] button').trigger('click')
    expect(wrapper.emitted('open-map')).toEqual([[]])
    wrapper.unmount()
  })

  it('announces the latest submitted action politely', () => {
    const wrapper = mountCard(fixture('tutorial'), { latestNotice: 'session_zero.propose' })
    const notice = wrapper.get('[data-testid="campaign-notice"]')
    expect(notice.attributes('aria-live')).toBe('polite')
    expect(notice.text()).toContain('最近操作')
    expect(notice.text()).toContain('session_zero.propose')
    wrapper.unmount()
  })

  function withTableRules(mode: string, locked = false) {
    const data = fixture('tutorial')
    data.campaign.rules_options = [{
      key: 'dnd2024.combat.flanking.mode', kind: 'choice', value: mode, default: 'off',
      values: ['off', 'adjacent_ally', 'opposite_sides'], supported: ['off', 'adjacent_ally'],
      origin: 'own', degraded: false,
    }, {
      key: 'dnd2024.combat.flanking.payoff', kind: 'choice', value: 'advantage', default: 'advantage',
      values: ['advantage', 'bonus_die'], supported: ['advantage', 'bonus_die'],
      origin: 'own', degraded: false,
    }, {
      key: 'dnd2024.combat.flanking.die', kind: 'int', value: 4, default: 4,
      values: [4, 6, 8], supported: [4, 6, 8], origin: 'own', degraded: false,
    }]
    data.actions.push({ type: 'rules.option.set', label: 'Set table rules', expected_version: 1, locked })
    return data
  }

  it('leaves the payoff controls inert while the flanking rule itself is off', async () => {
    const wrapper = mountCard(withTableRules('off'))
    await wrapper.get('[data-campaign-tab="rules"]').trigger('click')

    const selects = wrapper.findAll('[data-testid="campaign-rules-card"] select')
    expect(selects).toHaveLength(3)
    expect(selects[0].attributes('disabled')).toBeUndefined()
    expect(selects[1].attributes('disabled')).toBeDefined()
    expect(selects[2].attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('enables the payoff controls once flanking is on and sends the die back as a number', async () => {
    const wrapper = mountCard(withTableRules('adjacent_ally'))
    await wrapper.get('[data-campaign-tab="rules"]').trigger('click')

    const selects = wrapper.findAll('[data-testid="campaign-rules-card"] select')
    expect(selects.map(select => select.attributes('disabled'))).toEqual([undefined, undefined, undefined])
    await selects[2].setValue('6')
    expect(emittedPayloads(wrapper)[0]).toMatchObject({
      type: 'rules.option.set', option_key: 'dnd2024.combat.flanking.die', value: 6,
    })
    wrapper.unmount()
  })

  it('names table-rule keys and values in Chinese instead of showing the raw key', async () => {
    const wrapper = mountCard(withTableRules('adjacent_ally'))
    await wrapper.get('[data-campaign-tab="rules"]').trigger('click')

    const text = wrapper.get('[data-testid="campaign-rules-card"]').text()
    expect(text).toContain('夹击')
    expect(text).toContain('夹击收益')
    expect(text).toContain('盟友相邻即可')
    expect(text).not.toContain('dnd2024.combat.flanking')
    expect(text).not.toContain('全部默认')
    wrapper.unmount()
  })

  it('treats the rules summary as all defaults when every option matches its default', async () => {
    const data = withTableRules('off')
    ;(data.campaign.rules_options as Rec[]).forEach((row) => {
      row.value = row.default
    })
    const wrapper = mountCard(data)
    await wrapper.get('[data-campaign-tab="rules"]').trigger('click')
    expect(wrapper.get('[data-testid="campaign-rules-card"]').text()).toContain('全部默认')
    wrapper.unmount()
  })

  it('detects when a tutorial branch requires entering combat tools', () => {
    const data = fixture('tutorial')
    expect(campaignShouldOpenCombat(data.campaign)).toBe(true)
    tutorial(data.campaign).requirement_met = true
    expect(campaignShouldOpenCombat(data.campaign)).toBe(false)
    expect(campaignShouldOpenCombat(undefined)).toBe(false)
  })
})
