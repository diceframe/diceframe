/* eslint-disable vue/one-component-per-file */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { defineComponent } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { i18n } from '@/lib/i18n'

const mocks = vi.hoisted(() => ({
  getView: vi.fn(),
  markRead: vi.fn(),
  sendDm: vi.fn(),
  createMoment: vi.fn(),
  generateNpcMoment: vi.fn(),
  toggleLike: vi.fn(),
  addComment: vi.fn(),
  generateMomentPhoto: vi.fn(),
  generateSchedule: vi.fn(),
  resolveAuthBlobUrl: vi.fn(),
  resolveStandingPortraitUrl: vi.fn(),
}))

vi.mock('@/api/modules/socialPhone', () => ({
  socialPhoneApi: {
    getView: mocks.getView,
    markRead: mocks.markRead,
    sendDm: mocks.sendDm,
    createMoment: mocks.createMoment,
    generateNpcMoment: mocks.generateNpcMoment,
    toggleLike: mocks.toggleLike,
    addComment: mocks.addComment,
    generateMomentPhoto: mocks.generateMomentPhoto,
    generateSchedule: mocks.generateSchedule,
  },
}))

vi.mock('@/api/sceneImages', () => ({
  resolveAuthBlobUrl: mocks.resolveAuthBlobUrl,
}))

vi.mock('@/api/modules/standingPortraits', () => ({
  resolveStandingPortraitUrl: mocks.resolveStandingPortraitUrl,
}))

import SocialPhoneDrawer from '../SocialPhoneDrawer.vue'
import PhoneAvatar from '../PhoneAvatar.vue'
import type { SocialPhoneView } from '@/api/modules/socialPhone'

const ModalStub = defineComponent({
  name: 'DfModal',
  props: {
    open: { type: Boolean, default: false },
    title: { type: String, default: '' },
    subtitle: { type: String, default: '' },
  },
  emits: ['update:open', 'close'],
  template: `
    <div v-if="open" data-testid="df-modal-stub">
      <slot />
      <slot name="footer" />
    </div>
  `,
})

const TabsStub = defineComponent({
  name: 'DfTabs',
  props: {
    modelValue: { type: String, required: true },
    items: { type: Array, required: true },
  },
  emits: ['update:modelValue'],
  template: `
    <div role="tablist">
      <button
        v-for="item in items"
        :key="item.id"
        type="button"
        role="tab"
        :data-testid="'tab-' + item.id"
        :aria-selected="modelValue === item.id"
        @click="$emit('update:modelValue', item.id)"
      >
        {{ item.label }}
      </button>
    </div>
  `,
})

const PortraitStub = defineComponent({
  name: 'PortraitImage',
  props: { name: { type: String, default: '' } },
  template: `<span data-testid="portrait-stub">{{ name }}</span>`,
})

function makeView(): SocialPhoneView {
  return {
    ok: true,
    enabled: true,
    unread_count: 3,
    contacts: [
      {
        npc_key: 'alice',
        name: 'Alice',
        persona: 'Archivist',
        affection: 35,
        message_count: 1,
        last_message: {
          id: 'msg_1',
          sender: 'npc',
          text: 'Did you check the harbor log?',
          emotion: 'happy',
          voice_asset_id: null,
          image_asset_id: null,
          in_game_time: 'R2',
          created_at: '2027-01-01T12:00:00Z',
        },
      },
    ],
    threads: {
      alice: [
        {
          id: 'msg_1',
          sender: 'npc',
          text: 'Did you check the harbor log?',
          emotion: 'happy',
          voice_asset_id: null,
          image_asset_id: null,
          in_game_time: 'R2',
          created_at: '2027-01-01T12:00:00Z',
        },
      ],
    },
    moments: [
      {
        id: 'mom_1',
        author_type: 'npc',
        author_id: 'alice',
        author_name: 'Alice',
        content: 'Found an old bookmark on the shelf.',
        location: 'Old Library',
        photo_description: 'Sunlight on wooden shelves',
        photo_asset_id: null,
        photo_use_reference: true,
        likes: [],
        comments: [
          {
            id: 'cmt_1',
            author_type: 'npc',
            author_id: 'alice',
            author_name: 'Alice',
            content: 'Still smells like cedar.',
            reply_to_id: null,
            created_at: '2027-01-01T12:05:00Z',
          },
        ],
        round_created: 2,
        created_at: '2027-01-01T12:00:00Z',
      },
    ],
    schedule: {
      alice: [
        {
          id: 'sch_1',
          day_label: 'Sat',
          start_time: '19:00',
          end_time: '21:00',
          location: 'Breakwater',
          emoji: '',
          title: 'Evening Walk',
          manual_locked: true,
        },
      ],
    },
  }
}

function mountDrawer(props: Record<string, unknown> = {}) {
  const pinia = createPinia()
  setActivePinia(pinia)
  return mount(SocialPhoneDrawer, {
    props: {
      open: true,
      gameKey: 'game-1',
      actorUid: 'player-1',
      ...props,
    },
    global: {
      plugins: [i18n, pinia],
      stubs: {
        DfModal: ModalStub,
        DfTabs: TabsStub,
        PortraitImage: PortraitStub,
      },
    },
  })
}

describe('SocialPhoneDrawer', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    i18n.global.locale.value = 'en'
    mocks.getView.mockResolvedValue(makeView())
    mocks.markRead.mockResolvedValue({ ok: true, unread_count: 0 })
    mocks.resolveAuthBlobUrl.mockResolvedValue('blob:mock-photo-url')
    mocks.resolveStandingPortraitUrl.mockResolvedValue('blob:mock-standing-url')
  })

  it('loads view and marks read when opened', async () => {
    const wrapper = mountDrawer()
    await flushPromises()

    expect(mocks.getView).toHaveBeenCalledWith('game-1')
    expect(mocks.markRead).toHaveBeenCalledWith('game-1')
    expect(wrapper.emitted('unread-change')).toEqual([[3], [0]])
    expect(wrapper.text()).toContain('Did you check the harbor log?')
  })

  it('sends a 1v1 DM and emits speak, refresh-game, and open-stage', async () => {
    mocks.sendDm.mockResolvedValue({
      ok: true,
      player_message: {
        id: 'msg_2',
        sender: 'player',
        text: 'Yes, heading over now',
        emotion: 'neutral',
        voice_asset_id: null,
        image_asset_id: null,
        in_game_time: 'R2',
        created_at: '2027-01-01T12:01:00Z',
      },
      replies: [
        {
          id: 'msg_3',
          sender: 'npc',
          text: 'Great, I will wait by the door!',
          emotion: 'shy',
          voice_asset_id: null,
          image_asset_id: null,
          in_game_time: 'R2',
          created_at: '2027-01-01T12:01:05Z',
        },
      ],
      affection_changes: [{ subject: 'alice', delta: 2 }],
      unread_count: 1,
    })

    const wrapper = mountDrawer()
    await flushPromises()

    const input = wrapper.find('[data-testid="phone-dm-input"]')
    await input.setValue('Yes, heading over now')
    await wrapper.find('form').trigger('submit')
    await flushPromises()

    expect(mocks.sendDm).toHaveBeenCalledWith('game-1', 'alice', 'Yes, heading over now', 'player-1')
    expect(wrapper.text()).toContain('Yes, heading over now')
    expect(wrapper.text()).toContain('Great, I will wait by the door!')
    expect(wrapper.emitted('refresh-game')).toHaveLength(1)

    await wrapper.find('[data-testid="phone-speak-msg_3"]').trigger('click')
    expect(wrapper.emitted('speak')?.[0]).toEqual([
      {
        text: 'Great, I will wait by the door!',
        speakerName: 'Alice',
        npcKey: 'alice',
        emotion: 'shy',
      },
    ])

    await wrapper.find('[data-testid="phone-open-stage-btn"]').trigger('click')
    expect(wrapper.emitted('open-stage')?.[0]).toEqual(['alice'])
    expect(wrapper.emitted('update:open')?.at(-1)).toEqual([false])
  })

  it('handles moments like, comment reply, and on-demand photo generation', async () => {
    const basePost = makeView().moments[0]!
    const likedPost = {
      ...basePost,
      likes: [{ author_type: 'player', author_id: 'player-1', author_name: 'Hero' }],
    }
    const commentedPost = {
      ...likedPost,
      comments: [
        ...likedPost.comments,
        {
          id: 'cmt_2',
          author_type: 'player',
          author_id: 'player-1',
          author_name: 'Hero',
          content: 'Save it for me!',
          reply_to_id: 'cmt_1',
          created_at: '2027-01-01T12:10:00Z',
        },
      ],
    }
    const assetId = 'a'.repeat(64)
    const photoPost = { ...commentedPost, photo_asset_id: assetId }

    mocks.toggleLike.mockResolvedValue({ ok: true, post: likedPost, liked: true })
    mocks.addComment.mockResolvedValue({
      ok: true,
      comment: commentedPost.comments[1],
      reply: null,
      post: commentedPost,
      unread_count: 0,
    })
    mocks.generateMomentPhoto.mockResolvedValue({
      ok: true,
      post: photoPost,
      photo_asset_id: assetId,
    })

    const wrapper = mountDrawer({ initialTab: 'moments' })
    await flushPromises()

    await wrapper.find('[data-testid="phone-like-mom_1"]').trigger('click')
    await flushPromises()
    expect(mocks.toggleLike).toHaveBeenCalledWith('game-1', 'mom_1', 'player-1')
    expect(wrapper.text()).toContain('Hero')

    await wrapper.find('[data-testid="phone-reply-cmt_1"]').trigger('click')
    await wrapper.find('[data-testid="phone-comment-input-mom_1"]').setValue('Save it for me!')
    await wrapper.find('[data-testid="phone-moment-mom_1"] form').trigger('submit')
    await flushPromises()
    expect(mocks.addComment).toHaveBeenCalledWith('game-1', 'mom_1', 'Save it for me!', 'cmt_1', 'player-1')
    expect(wrapper.text()).toContain('Save it for me!')

    await wrapper.find('[data-testid="phone-photo-gen-mom_1"]').trigger('click')
    await flushPromises()
    expect(mocks.generateMomentPhoto).toHaveBeenCalledWith('game-1', 'mom_1')
    expect(mocks.resolveAuthBlobUrl).toHaveBeenCalledWith(`/games/game-1/generated-images/${assetId}`)
    expect(wrapper.find('img[src="blob:mock-photo-url"]').exists()).toBe(true)
  })

  it('handles schedule generation and meet-character emit', async () => {
    mocks.generateSchedule.mockResolvedValue({
      ok: true,
      npc_key: 'alice',
      items: [
        {
          id: 'sch_2',
          day_label: 'Sun',
          start_time: '14:00',
          end_time: '16:00',
          location: 'Cafe',
          emoji: '',
          title: 'Afternoon Tea',
          manual_locked: false,
        },
      ],
    })

    const wrapper = mountDrawer({ initialTab: 'schedule' })
    await flushPromises()

    expect(wrapper.text()).toContain('Evening Walk')
    await wrapper.find('[data-testid="phone-meet-sch_1"]').trigger('click')
    expect(wrapper.emitted('meet-character')?.[0]).toEqual([
      {
        npcKey: 'alice',
        npcName: 'Alice',
        location: 'Breakwater',
        title: 'Evening Walk',
      },
    ])
    expect(wrapper.emitted('update:open')?.at(-1)).toEqual([false])

    await wrapper.find('[data-testid="phone-schedule-generate-btn"]').trigger('click')
    await flushPromises()
    expect(mocks.generateSchedule).toHaveBeenCalledWith('game-1', 'alice')
    expect(wrapper.text()).toContain('Afternoon Tea')
  })

  it('PhoneAvatar prefers standing_portrait, falls back to explicit portrait, then monogram without builtin warrior', async () => {
    const standingWrapper = mount(PhoneAvatar, {
      props: {
        standingPortrait: { kind: 'upload', asset_id: 'b'.repeat(64) },
        portrait: { kind: 'upload', asset_id: 'c'.repeat(64) },
        gameKey: 'game-1',
        name: '林晚晴',
        size: 38,
      },
      global: { stubs: { PortraitImage: PortraitStub } },
    })
    await flushPromises()
    expect(mocks.resolveStandingPortraitUrl).toHaveBeenCalledWith({ kind: 'upload', asset_id: 'b'.repeat(64) })
    const img = standingWrapper.find('[data-testid="phone-avatar-standing"] img')
    expect(img.exists()).toBe(true)
    expect(img.attributes('src')).toBe('blob:mock-standing-url')
    expect(img.classes()).toContain('object-cover')
    expect(img.classes()).toContain('object-top')

    const explicitWrapper = mount(PhoneAvatar, {
      props: {
        standingPortrait: null,
        portrait: { kind: 'upload', asset_id: 'c'.repeat(64) },
        gameKey: 'game-1',
        name: 'Alice',
        size: 38,
      },
      global: { stubs: { PortraitImage: PortraitStub } },
    })
    await flushPromises()
    expect(explicitWrapper.find('[data-testid="phone-avatar-portrait"]').exists()).toBe(true)

    const monogramWrapper = mount(PhoneAvatar, {
      props: {
        standingPortrait: null,
        portrait: null,
        gameKey: 'game-1',
        name: '林晚晴',
        size: 38,
      },
      global: { stubs: { PortraitImage: PortraitStub } },
    })
    await flushPromises()
    expect(monogramWrapper.find('[data-testid="phone-avatar-monogram"]').exists()).toBe(true)
    expect(monogramWrapper.find('[data-testid="phone-avatar-portrait"]').exists()).toBe(false)
    expect(monogramWrapper.text()).toBe('林')
  })

  it('uses contact standing_portrait for post author and comment author in moments', async () => {
    const viewWithStanding = makeView()
    viewWithStanding.contacts[0]!.standing_portrait = { kind: 'upload', asset_id: 'd'.repeat(64) }
    mocks.getView.mockResolvedValue(viewWithStanding)

    const wrapper = mountDrawer({ initialTab: 'moments' })
    await flushPromises()

    expect(mocks.resolveStandingPortraitUrl).toHaveBeenCalledWith({ kind: 'upload', asset_id: 'd'.repeat(64) })
    const standingAvatars = wrapper.findAll('[data-testid="phone-avatar-standing"]')
    expect(standingAvatars.length).toBeGreaterThanOrEqual(2)
    expect(wrapper.findAll('[data-testid="phone-avatar-portrait"]')).toHaveLength(0)
  })
})
