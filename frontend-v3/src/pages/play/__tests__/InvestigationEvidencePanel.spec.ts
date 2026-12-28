import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import InvestigationEvidencePanel from '../InvestigationEvidencePanel.vue'
import InvestigationRoundStrip from '../InvestigationRoundStrip.vue'
import { investigationApi } from '@/api/modules/investigation'

vi.mock('@/api/modules/investigation', () => ({
  investigationApi: {
    get: vi.fn(),
    addNote: vi.fn(),
    addHypothesis: vi.fn(),
    previewShare: vi.fn(),
    commitShare: vi.fn(),
  },
}))

enableAutoUnmount(afterEach)
const apiMock = vi.mocked(investigationApi)

beforeEach(() => {
  vi.resetAllMocks()
})

describe('InvestigationEvidencePanel (04-UX.md UX-01 / UX-03 / UX-06)', () => {
  it('renders nothing when this seat has no authorized evidence items (UX-01)', async () => {
    apiMock.get.mockResolvedValueOnce({
      ok: true,
      investigation: {
        schema_version: 1,
        viewer_uid: 'player_b',
        character_id: 'char_beta',
        branch_epoch: 0,
        items: [],
        hypotheses: [],
      },
      share_recipients: [],
    })
    const wrapper = mount(InvestigationEvidencePanel, {
      props: { gameKey: 'ferry', activeUserId: 'player_b' },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="investigation-evidence-panel"]').exists()).toBe(false)
  })

  it('supports single-view front-only share preview and commit without exposing back or private notes (UX-03)', async () => {
    apiMock.get.mockResolvedValue({
      ok: true,
      investigation: {
        schema_version: 1,
        viewer_uid: 'player_a',
        character_id: 'char_alpha',
        branch_epoch: 0,
        items: [
          {
            item_id: 'ticket_stub_17',
            title: 'Ticket Stub #17',
            source_location: 'ticket_office',
            source_round: 4,
            visibility: 'recipient_only',
            facets: [
              {
                grant_id: 'g-front',
                facet_id: 'front',
                version: 1,
                label: 'Ticket Front',
                text: 'Blue departure stamp #17.',
                source_round: 4,
                acquisition_mode: 'discovery',
                delivered_by_uid: '',
              },
              {
                grant_id: 'g-back',
                facet_id: 'back',
                version: 1,
                label: 'Ticket Back',
                text: 'Indented cargo bay B7 [CANARY-B7].',
                source_round: 4,
                acquisition_mode: 'discovery',
                delivered_by_uid: '',
              },
            ],
            private_notes: [
              {
                note_id: 'n1',
                operator_uid: 'player_a',
                item_id: 'ticket_stub_17',
                text: 'My private guess about B7.',
                created_at: '2026-12-27T00:00:00Z',
              },
            ],
          },
        ],
        hypotheses: [],
      },
      share_recipients: [
        { uid: 'player_b', character_id: 'char_beta', character_name: 'Investigator B' },
      ],
    })
    apiMock.previewShare.mockResolvedValue({
      ok: true,
      item_id: 'ticket_stub_17',
      title: 'Ticket Stub #17',
      recipient_uid: 'player_b',
      recipient_name: 'Investigator B',
      copy_only: true,
      includes_private_notes: false,
      facets: [
        {
          facet_id: 'front',
          version: 1,
          label: 'Ticket Front',
          text: 'Blue departure stamp #17.',
          source_grant_id: 'g-front',
        },
      ],
    })
    apiMock.commitShare.mockResolvedValueOnce({
      ok: true,
      delivered: true,
      already_delivered: false,
      copy_only: true,
    })

    const wrapper = mount(InvestigationEvidencePanel, {
      props: { gameKey: 'ferry', activeUserId: 'player_a' },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()

    // Expand ticket stub -> both front & back visible to A, plus private note.
    await wrapper.get('[data-testid="evidence-item-ticket_stub_17"] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="evidence-facet-front"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="evidence-facet-back"]').exists()).toBe(true)

    // Start share, pick recipient B and ONLY front facet.
    await wrapper.get('[data-testid="evidence-share-start"]').trigger('click')
    await flushPromises()
    const select = wrapper.findComponent({ name: 'DfSelect' })
    select.vm.$emit('update:modelValue', 'player_b')
    await wrapper.get('[data-testid="share-facet-toggle-front"]').trigger('change')
    await flushPromises()

    // A late preview for front must not enable a commit after adding the back.
    const first = apiMock.previewShare.getMockImplementation()!
    let release!: () => void
    const hold = new Promise<void>(resolve => { release = resolve })
    apiMock.previewShare.mockImplementation(async (...args) => {
      await hold
      return first(...args)
    })
    await wrapper.get('[data-testid="evidence-share-preview-btn"]').trigger('click')
    await wrapper.get('[data-testid="share-facet-toggle-back"]').trigger('change')
    release()
    await flushPromises()
    expect(wrapper.find('[data-testid="evidence-share-confirm-btn"]').exists()).toBe(false)
    await wrapper.get('[data-testid="share-facet-toggle-back"]').trigger('change')

    // Request preview -> preview shows front only and excludes CANARY-B7 & private note.
    await wrapper.get('[data-testid="evidence-share-preview-btn"]').trigger('click')
    await flushPromises()
    const previewEl = wrapper.get('[data-testid="evidence-share-preview"]')
    expect(previewEl.text()).toContain('Blue departure stamp #17.')
    expect(previewEl.text()).not.toContain('CANARY-B7')
    expect(previewEl.text()).not.toContain('My private guess')

    // Confirm send -> passes expected_recipient_character_id and shows in-place sent status.
    await wrapper.get('[data-testid="evidence-share-confirm-btn"]').trigger('click')
    await flushPromises()
    expect(apiMock.commitShare).toHaveBeenCalledWith(
      'ferry',
      {
        recipient_uid: 'player_b',
        expected_recipient_character_id: 'char_beta',
        item_id: 'ticket_stub_17',
        facet_ids: ['front'],
      },
      undefined,
    )
    expect(wrapper.find('[data-testid="evidence-share-sent"]').exists()).toBe(true)
    apiMock.addNote.mockResolvedValue({ ok: true, note: { note_id: 'n', operator_uid: 'player_a', item_id: 'ticket_stub_17', text: 'one', created_at: '' } })
    for (const text of ['one', 'two']) {
      await wrapper.get('form input').setValue(text)
      await wrapper.get('form').trigger('submit')
      await flushPromises()
    }
    expect(apiMock.addNote).toHaveBeenCalledTimes(2)
  })

  it('invalidates stale share preview immediately when switching recipient (P0-1)', async () => {
    apiMock.get.mockResolvedValueOnce({
      ok: true,
      investigation: {
        schema_version: 1,
        viewer_uid: 'player_a',
        character_id: 'char_alpha',
        branch_epoch: 0,
        items: [
          {
            item_id: 'ticket_stub_17',
            title: 'Ticket Stub #17',
            source_location: 'ticket_office',
            source_round: 4,
            visibility: 'recipient_only',
            facets: [
              {
                grant_id: 'g-front',
                facet_id: 'front',
                version: 1,
                label: 'Ticket Front',
                text: 'Blue departure stamp #17.',
                source_round: 4,
                acquisition_mode: 'discovery',
                delivered_by_uid: '',
              },
            ],
            private_notes: [],
          },
        ],
        hypotheses: [],
      },
      share_recipients: [
        { uid: 'player_b', character_id: 'char_beta', character_name: 'Investigator B' },
        { uid: 'player_c', character_id: 'char_gamma', character_name: 'Investigator C' },
      ],
    })
    apiMock.previewShare.mockResolvedValueOnce({
      ok: true,
      item_id: 'ticket_stub_17',
      title: 'Ticket Stub #17',
      recipient_uid: 'player_b',
      recipient_name: 'Investigator B',
      copy_only: true,
      includes_private_notes: false,
      facets: [{ facet_id: 'front', version: 1, label: 'Ticket Front', text: 'Blue departure stamp #17.', source_grant_id: 'g-front' }],
    })
    const wrapper = mount(InvestigationEvidencePanel, {
      props: { gameKey: 'ferry', activeUserId: 'player_a' },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    await wrapper.get('[data-testid="evidence-item-ticket_stub_17"] button').trigger('click')
    await wrapper.get('[data-testid="evidence-share-start"]').trigger('click')
    const select = wrapper.findComponent({ name: 'DfSelect' })
    select.vm.$emit('update:modelValue', 'player_b')
    await flushPromises()
    await wrapper.get('[data-testid="evidence-share-preview-btn"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="evidence-share-preview"]').exists()).toBe(true)

    // Switch recipient to C -> old preview for B must vanish immediately and send button must hide.
    select.vm.$emit('update:modelValue', 'player_c')
    await flushPromises()
    expect(wrapper.find('[data-testid="evidence-share-preview"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="evidence-share-confirm-btn"]').exists()).toBe(false)
    expect(apiMock.commitShare).not.toHaveBeenCalled()
  })

  it('shows recipient view with zero hidden placeholders and handles seat-change conflict (UX-03 / UX-06)', async () => {
    // 1) Recipient B only received front copy -> DOM has no back facet or locked placeholder.
    apiMock.get.mockResolvedValueOnce({
      ok: true,
      investigation: {
        schema_version: 1,
        viewer_uid: 'player_b',
        character_id: 'char_beta',
        branch_epoch: 0,
        items: [
          {
            item_id: 'ticket_stub_17',
            title: 'Ticket Stub #17',
            source_location: '',
            source_round: 4,
            visibility: 'recipient_only',
            facets: [
              {
                grant_id: 'g-copy-front',
                facet_id: 'front',
                version: 1,
                label: 'Ticket Front',
                text: 'Blue departure stamp #17.',
                source_round: 4,
                acquisition_mode: 'shared_copy',
                delivered_by_uid: 'player_a',
              },
            ],
            private_notes: [],
          },
        ],
        hypotheses: [],
      },
      share_recipients: [
        { uid: 'player_a', character_id: 'char_alpha', character_name: 'Investigator A' },
      ],
    })
    const wrapper = mount(InvestigationEvidencePanel, {
      props: { gameKey: 'ferry', activeUserId: 'player_b' },
      global: { plugins: [createPinia()] },
    })
    await flushPromises()
    await wrapper.get('[data-testid="evidence-item-ticket_stub_17"] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="evidence-facet-front"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="evidence-facet-back"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('CANARY-B7')

    // 2) Seat-change conflict on share returns explicit warning that stays visible even after refresh empties list (P1-7).
    apiMock.previewShare.mockResolvedValueOnce({
      ok: true,
      recipient_uid: 'player_a',
      recipient_name: 'Investigator A',
      facets: [{ facet_id: 'front', version: 1, label: 'Ticket Front', text: 'Blue departure stamp #17.', source_grant_id: 'g-copy-front' }],
    })
    apiMock.commitShare.mockResolvedValueOnce({ ok: false, reason: 'recipient_seat_changed' })
    apiMock.get.mockResolvedValueOnce({
      ok: true,
      investigation: { schema_version: 1, viewer_uid: 'player_b', character_id: 'char_beta', branch_epoch: 0, items: [], hypotheses: [] },
      share_recipients: [],
    })
    await wrapper.get('[data-testid="evidence-share-start"]').trigger('click')
    const select = wrapper.findComponent({ name: 'DfSelect' })
    select.vm.$emit('update:modelValue', 'player_a')
    await flushPromises()
    await wrapper.get('[data-testid="evidence-share-preview-btn"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-testid="evidence-share-confirm-btn"]').trigger('click')
    await flushPromises()
    expect(apiMock.commitShare).toHaveBeenCalledOnce()
    expect(wrapper.find('[data-testid="evidence-share-seat-changed"]').exists()).toBe(true)
  })
})

describe('InvestigationRoundStrip (04-UX.md §2A inline round discovery)', () => {
  it('renders nothing when a round has no authorized items', () => {
    const wrapper = mount(InvestigationRoundStrip, {
      props: { items: [] },
      global: { plugins: [createPinia()] },
    })
    expect(wrapper.find('[data-testid="investigation-round-strip"]').exists()).toBe(false)
  })

  it('renders a compact single-line summary and expands authorized facets inline without hidden placeholders', async () => {
    const wrapper = mount(InvestigationRoundStrip, {
      props: {
        items: [
          {
            item_id: 'ticket_stub_17',
            title: 'Ticket Stub #17',
            source_location: 'Ticket Office',
            source_round: 4,
            visibility: 'recipient_only',
            facets: [
              {
                grant_id: 'g-front',
                facet_id: 'front',
                version: 1,
                label: 'Ticket Front',
                text: 'Blue departure stamp #17.',
                source_round: 4,
                acquisition_mode: 'shared_copy',
                delivered_by_uid: 'player_a',
              },
            ],
            private_notes: [],
          },
        ],
      },
      global: { plugins: [createPinia()] },
    })

    // Collapsed by default: title and source location shown, facet body hidden.
    expect(wrapper.find('[data-testid="round-evidence-ticket_stub_17"]').text()).toContain('Ticket Stub #17')
    expect(wrapper.find('[data-testid="round-evidence-ticket_stub_17"]').text()).toContain('Ticket Office')
    expect(wrapper.find('[data-testid="round-evidence-body-ticket_stub_17"]').exists()).toBe(false)

    // Expand inline: shows only authorized front facet, no locked back placeholder.
    await wrapper.get('[data-testid="round-evidence-toggle-ticket_stub_17"]').trigger('click')
    expect(wrapper.find('[data-testid="round-evidence-body-ticket_stub_17"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="round-evidence-facet-front"]').text()).toContain('Blue departure stamp #17.')
    expect(wrapper.find('[data-testid="round-evidence-facet-back"]').exists()).toBe(false)

    // Collapse again cleanly.
    await wrapper.get('[data-testid="round-evidence-toggle-ticket_stub_17"]').trigger('click')
    expect(wrapper.find('[data-testid="round-evidence-body-ticket_stub_17"]').exists()).toBe(false)
  })
})
