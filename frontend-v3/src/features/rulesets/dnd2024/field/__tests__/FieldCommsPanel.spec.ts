import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import FieldCommsPanel from '../FieldCommsPanel.vue'
import type {
  RulesetCommLink,
  RulesetCommSendingMessage,
  RulesetCommunications,
} from '../commContract'
import { i18n } from '@/lib/i18n'

const PARTY = [
  { actor_id: 'player:hero', name: 'Hero', self: true },
  { actor_id: 'player:ally', name: 'Ally', self: false },
  { actor_id: 'player:gm', name: 'GM', self: false },
]

function sendingMessage(overrides: Partial<RulesetCommSendingMessage> = {}): RulesetCommSendingMessage {
  return {
    id: 'cm_1',
    channel: 'sending',
    spell_ref: 'spell:sending',
    sender: 'player:hero',
    sender_name: 'Hero',
    target_label: 'Ally',
    target_actor: 'player:ally',
    target_name: 'Ally',
    status: 'delivered',
    text: 'Meet me at the old gate.',
    at_minute: 10,
    answered: false,
    reply: null,
    ...overrides,
  }
}

function comms(overrides: Partial<RulesetCommunications> = {}): RulesetCommunications {
  return {
    messages: [],
    links: [],
    party: PARTY,
    is_gm: false,
    ...overrides,
  }
}

function bondLink(overrides: Partial<RulesetCommLink> = {}): RulesetCommLink {
  return {
    id: 'lk_1',
    spell_ref: 'spell:telepathic_bond',
    caster: 'player:hero',
    members: ['player:hero', 'player:ally'],
    member_names: { 'player:hero': 'Hero', 'player:ally': 'Ally' },
    others: [],
    created_minute: 10,
    expires_at_minute: 70,
    active: true,
    ended_reason: '',
    can_send: true,
    ...overrides,
  }
}

describe('FieldCommsPanel', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('composes a sending message to a party member and emits cast_spell', async () => {
    const wrapper = mount(FieldCommsPanel, {
      props: {
        communications: comms(),
        playerActor: 'player:hero',
        sendingSlots: [3],
      },
    })
    expect(wrapper.find('[data-testid="comms-sending-form"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('0 / 25 词')
    const sendBtn = wrapper.find('[data-testid="comms-sending-send"]')
    expect(sendBtn.attributes('disabled')).toBeDefined()

    await wrapper.find('[data-testid="comms-sending-form"] select').setValue('player:ally')
    await wrapper.find('[data-testid="comms-sending-form"] textarea').setValue('Meet me at the old gate.')
    expect(wrapper.text()).toContain('6 / 25 词')
    await sendBtn.trigger('click')

    expect(wrapper.emitted('submit')?.[0]?.slice(0, 1)).toEqual([{
      type: 'cast_spell',
      actor_id: 'player:hero',
      spell_ref: 'spell:sending',
      slot_level: 3,
      declarations: [{ kind: 'creature', label: 'Ally', anchor: 'player:ally' }],
      message: 'Meet me at the old gate.',
    }])
  })

  it('accepts a non-PC target typed by name', async () => {
    const wrapper = mount(FieldCommsPanel, {
      props: {
        communications: comms(),
        playerActor: 'player:hero',
        sendingSlots: [3],
      },
    })
    await wrapper.find('[data-testid="comms-sending-form"] select').setValue('__other__')
    await wrapper.find('[data-testid="comms-sending-form"] input').setValue('the Archmage')
    await wrapper.find('[data-testid="comms-sending-form"] textarea').setValue('We hold the pass.')
    await wrapper.find('[data-testid="comms-sending-send"]').trigger('click')

    const payload = wrapper.emitted('submit')?.[0]?.[0] as Record<string, unknown>
    expect(payload.declarations).toEqual([{ kind: 'creature', label: 'the Archmage' }])
  })

  it('lets the recipient reply or block the sender of a delivered message', async () => {
    const wrapper = mount(FieldCommsPanel, {
      props: {
        communications: comms({
          messages: [sendingMessage({ can_reply: true, can_block: true })],
        }),
        playerActor: 'player:ally',
      },
    })
    const card = wrapper.find('[data-testid="comms-message"]')
    expect(card.attributes('data-message-id')).toBe('cm_1')
    expect(card.text()).toContain('Hero')
    expect(card.text()).toContain('Ally')
    expect(card.text()).toContain('已送达')
    expect(card.text()).toContain('Meet me at the old gate.')

    await wrapper.find('[data-testid="comms-reply-input-cm_1"]').setValue('On my way.')
    await wrapper.find('[data-testid="comms-reply-submit-cm_1"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.slice(0, 1)).toEqual([{
      type: 'comm.reply',
      actor_id: 'player:ally',
      message_id: 'cm_1',
      text: 'On my way.',
    }])

    await wrapper.find('[data-testid="comms-block-cm_1"]').trigger('click')
    expect(wrapper.emitted('submit')?.[1]).toEqual([{
      type: 'comm.block',
      actor_id: 'player:ally',
      message_id: 'cm_1',
    }])
  })

  it('lets the GM judge an awaiting message with the cross-plane roll flag', async () => {
    const wrapper = mount(FieldCommsPanel, {
      props: {
        communications: comms({
          is_gm: true,
          messages: [sendingMessage({
            status: 'awaiting_gm',
            target_actor: '',
            target_name: 'the Archmage',
            can_judge: true,
          })],
        }),
        playerActor: 'player:gm',
        isGm: true,
      },
    })
    const card = wrapper.find('[data-testid="comms-message"]')
    expect(card.text()).toContain('待 GM 裁定')
    expect(card.text()).toContain('裁定并送达')
    expect(wrapper.find('[data-testid="comms-block-cm_1"]').exists()).toBe(false)

    await wrapper.find('[data-testid="comms-reply-input-cm_1"]').setValue('The Archmage scoffs.')
    await wrapper.find('[data-testid="comms-message"] [role="switch"]').trigger('click')
    await wrapper.find('[data-testid="comms-reply-submit-cm_1"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.slice(0, 1)).toEqual([{
      type: 'comm.reply',
      actor_id: 'player:gm',
      message_id: 'cm_1',
      text: 'The Archmage scoffs.',
      cross_plane: true,
    }])
  })

  it('forges a telepathic bond with a slot or as a ritual', async () => {
    const wrapper = mount(FieldCommsPanel, {
      props: {
        communications: comms(),
        playerActor: 'player:hero',
        bondSlots: [0, 5],
      },
    })
    const form = wrapper.find('[data-testid="comms-bond-form"]')
    expect(form.exists()).toBe(true)
    expect(form.text()).toContain('拉瑞心灵联结')
    const switches = form.findAll('[role="switch"]')
    expect(switches.length).toBe(4)

    await switches[1]!.trigger('click')
    await form.find('input').setValue('the Archmage, the Sage')
    await wrapper.find('[data-testid="comms-bond-cast"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.slice(0, 1)).toEqual([{
      type: 'cast_spell',
      actor_id: 'player:hero',
      spell_ref: 'spell:telepathic_bond',
      slot_level: 5,
      declarations: [
        { kind: 'creature', label: 'Ally', anchor: 'player:ally' },
        { kind: 'creature', label: 'the Archmage' },
        { kind: 'creature', label: 'the Sage' },
      ],
    }])

    await switches[3]!.trigger('click')
    await wrapper.find('[data-testid="comms-bond-cast"]').trigger('click')
    const ritual = wrapper.emitted('submit')?.[1]?.[0] as Record<string, unknown>
    expect(ritual.slot_level).toBe(0)
    expect(ritual.ritual).toBe(true)
  })

  it('sends over an active link and lets the GM close it', async () => {
    const wrapper = mount(FieldCommsPanel, {
      props: {
        communications: comms({
          is_gm: true,
          links: [bondLink()],
          messages: [{
            id: 'bm_lk_1_0',
            channel: 'bond',
            link_id: 'lk_1',
            spell_ref: 'spell:telepathic_bond',
            sender: 'player:ally',
            sender_name: 'Ally',
            text: 'Two guards at the north door.',
            at_minute: 12,
          }],
        }),
        playerActor: 'player:gm',
        isGm: true,
      },
    })
    const link = wrapper.find('[data-testid="comms-link"]')
    expect(link.attributes('data-link-id')).toBe('lk_1')
    expect(link.text()).toContain('Hero · Ally')
    expect(link.text()).toContain('生效中')
    expect(link.text()).toContain('第 70 分钟到期')
    expect(wrapper.find('[data-testid="comms-bond-messages"]').text()).toContain('Ally: Two guards')

    await wrapper.find('[data-testid="comms-link-input-lk_1"]').setValue('I hear you.')
    await wrapper.find('[data-testid="comms-link-send-lk_1"]').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.slice(0, 1)).toEqual([{
      type: 'comm.message',
      actor_id: 'player:gm',
      link_id: 'lk_1',
      text: 'I hear you.',
    }])

    await wrapper.find('[data-testid="comms-link-close-lk_1"]').trigger('click')
    expect(wrapper.emitted('submit')?.[1]).toEqual([{
      type: 'comm.link.close',
      link_id: 'lk_1',
      reason: 'gm',
    }])
  })

  it('hides link input for non-members and close for players', () => {
    const wrapper = mount(FieldCommsPanel, {
      props: {
        communications: comms({
          links: [
            bondLink({ id: 'lk_1', can_send: false }),
            bondLink({ id: 'lk_2', active: false, can_send: false, ended_reason: 'expired' }),
          ],
        }),
        playerActor: 'player:hero',
      },
    })
    const links = wrapper.findAll('[data-testid="comms-link"]')
    expect(links.length).toBe(2)
    expect(links[0]!.find('[data-testid="comms-link-input-lk_1"]').exists()).toBe(false)
    expect(links[1]!.text()).toContain('已结束')
    expect(wrapper.find('[data-testid="comms-link-close-lk_2"]').exists()).toBe(false)
  })

  it('lets the GM toggle cross-plane marks for players and named labels', async () => {
    const wrapper = mount(FieldCommsPanel, {
      props: {
        communications: comms({ is_gm: true, planes: ['player:ally'] }),
        playerActor: 'player:gm',
        isGm: true,
      },
    })
    const allyBtn = wrapper.find('[data-testid="comms-plane-player:ally"]')
    expect(allyBtn.text()).toContain('已标记')
    await allyBtn.trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.slice(0, 1)).toEqual([{
      type: 'comm.plane.set',
      actor_id: 'player:gm',
      target: 'player:ally',
      cross_plane: false,
    }])

    await wrapper.find('[data-testid="comms-gm-planes"] input').setValue('The  Archmage')
    await wrapper.find('[data-testid="comms-plane-label-toggle"]').trigger('click')
    expect(wrapper.emitted('submit')?.[1]).toEqual([{
      type: 'comm.plane.set',
      actor_id: 'player:gm',
      target: 'The  Archmage',
      cross_plane: true,
    }])
  })

  it('shows only the empty hint when nothing applies to a player', () => {
    const wrapper = mount(FieldCommsPanel, {
      props: {
        communications: comms(),
        playerActor: 'player:hero',
      },
    })
    expect(wrapper.find('[data-testid="comms-sending-form"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="comms-bond-form"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="comms-gm-planes"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="comms-empty"]').exists()).toBe(true)
  })
})
