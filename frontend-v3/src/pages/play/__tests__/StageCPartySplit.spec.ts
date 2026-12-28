import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import PartySplitPanel from '../PartySplitPanel.vue'
import { partySplitsApi } from '@/api/modules/partySplits'

vi.mock('@/api/modules/partySplits', () => ({
  partySplitsApi: {
    get: vi.fn(),
    sendMessage: vi.fn(),
  },
}))

enableAutoUnmount(afterEach)
const apiMock = vi.mocked(partySplitsApi)

beforeEach(() => {
  vi.resetAllMocks()
})

describe('PartySplitPanel (Stage C split-party clocks & remote messaging)', () => {
  it('renders nothing when party is not split and has no messages', async () => {
    apiMock.get.mockResolvedValueOnce({
      ok: true,
      party_splits: { schema_version: 1, split_active: false, fact_epoch: 0, groups: {}, messages: [] },
    })
    const wrapper = mount(PartySplitPanel, {
      props: { gameKey: 'ferry', players: [], activeUserId: 'player_a' },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="party-split-panel"]').exists()).toBe(false)
  })

  it('displays active subgroup clock, delivered message, and sends remote message', async () => {
    apiMock.get.mockResolvedValue({
      ok: true,
      party_splits: {
        schema_version: 1,
        split_active: true,
        fact_epoch: 2,
        groups: {
          dock_team: { group_id: 'dock_team', location: 'Harbor Dock', member_uids: ['player_a'], clock_minute: 1075 },
        },
        messages: [
          {
            message_id: 'm1',
            sender_uid: 'player_b',
            recipient_uid: 'player_a',
            channel: 'telegram',
            text: 'Check cargo bay B7',
            sent_minute: 1070,
            deliver_at_minute: 1075,
            delivered: true,
          },
        ],
      },
    })
    apiMock.sendMessage.mockResolvedValueOnce({
      ok: true,
      message: {
        message_id: 'm2',
        sender_uid: 'player_a',
        recipient_uid: 'player_b',
        channel: 'telegram',
        text: 'Copy that',
        sent_minute: 1075,
        deliver_at_minute: 1080,
        delivered: false,
      },
    })

    const wrapper = mount(PartySplitPanel, {
      props: {
        gameKey: 'ferry',
        activeUserId: 'player_a',
        players: [
          { user_id: 'player_a', character_name: 'Alpha' } as never,
          { user_id: 'player_b', character_name: 'Beta' } as never,
        ],
      },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="party-subgroup-dock_team"]').text()).toContain('Harbor Dock')
    expect(wrapper.find('[data-testid="party-subgroup-dock_team"]').text()).toContain('17:55')
    expect(wrapper.find('[data-testid="remote-msg-m1"]').text()).toContain('Check cargo bay B7')
    expect(wrapper.text()).not.toContain('telegram')

    // Review P0-1: sending two consecutive messages must NOT deadlock busy=true.
    apiMock.sendMessage.mockResolvedValueOnce({
      ok: true,
      message: {
        message_id: 'm3',
        sender_uid: 'player_a',
        recipient_uid: 'player_b',
        channel: 'telegram',
        text: 'Second note',
        sent_minute: 1075,
        deliver_at_minute: 1080,
        delivered: false,
      },
    })
    const select = wrapper.findComponent({ name: 'DfSelect' })
    const input = wrapper.findComponent({ name: 'DfInput' })
    select.vm.$emit('update:modelValue', 'player_b')
    input.vm.$emit('update:modelValue', 'Copy that')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(apiMock.sendMessage).toHaveBeenCalledTimes(1)

    input.vm.$emit('update:modelValue', 'Second note')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(apiMock.sendMessage).toHaveBeenCalledTimes(2)
  })

  it('hides remote message send form for unseated GM viewers (review P1-7)', async () => {
    apiMock.get.mockResolvedValueOnce({
      ok: true,
      party_splits: {
        schema_version: 1,
        split_active: true,
        fact_epoch: 1,
        groups: {
          dock_team: { group_id: 'dock_team', location: 'Dock', member_uids: ['player_a'], clock_minute: 60 },
        },
        messages: [],
      },
    })
    const wrapper = mount(PartySplitPanel, {
      props: {
        gameKey: 'ferry',
        activeUserId: 'gm_owner',
        players: [{ user_id: 'player_a', character_name: 'Alpha' } as never],
      },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    expect(wrapper.find('form').exists()).toBe(false)
  })
})
