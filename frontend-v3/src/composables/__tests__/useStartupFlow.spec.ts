import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { normalizeAnnouncementLanguage, useStartupFlow } from '../useStartupFlow'

function createMemoryStorage() {
  const map = new Map<string, string>()
  return {
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => { map.set(k, v) },
    map,
  }
}

describe('useStartupFlow', () => {
  it('normalizes announcement languages (zh* -> zh, others -> en)', () => {
    expect(normalizeAnnouncementLanguage('zh-CN')).toBe('zh')
    expect(normalizeAnnouncementLanguage('en')).toBe('en')
    expect(normalizeAnnouncementLanguage('ja')).toBe('en')
    expect(normalizeAnnouncementLanguage('de')).toBe('en')
    expect(normalizeAnnouncementLanguage('ru')).toBe('en')
  })

  it('serializes startup modals strictly: Privacy -> Update -> Announcements', async () => {
    const locale = ref('zh-CN')
    const routeName = ref('overview')
    const storage = createMemoryStorage()
    const fetchAnnouncements = vi.fn().mockResolvedValue({
      content: '## Release Notes',
      hash: 'hash-v3',
      stale: false,
    })

    const flow = useStartupFlow({ locale, routeName, fetchAnnouncements, storage })
    expect(flow.updatePromptEnabled.value).toBe(false)
    expect(flow.announcementsOpen.value).toBe(false)

    // Unread announcement fetched before privacy & update settle MUST NOT auto-open
    await flow.fetchAnnouncement(false)
    expect(flow.hasUnreadAnnouncement.value).toBe(true)
    expect(flow.announcementsOpen.value).toBe(false)

    // Settling privacy enables UpdatePromptModal, but still waits for UpdatePromptModal to settle
    flow.onPrivacySettled()
    expect(flow.updatePromptEnabled.value).toBe(true)
    expect(flow.announcementsOpen.value).toBe(false)

    // Settling update prompt finally auto-opens unread announcement
    flow.onUpdateSettled()
    expect(flow.announcementsOpen.value).toBe(true)

    // Closing marks it as read in storage
    flow.closeAnnouncements()
    expect(flow.announcementsOpen.value).toBe(false)
    expect(flow.hasUnreadAnnouncement.value).toBe(false)
    expect(storage.getItem('diceframe_announcement_read_hash:zh')).toBe('hash-v3')
  })

  it('does not auto-open announcements on quiet routes or when already read', async () => {
    const locale = ref('en')
    const routeName = ref('play')
    const storage = createMemoryStorage()
    const fetchAnnouncements = vi.fn().mockResolvedValue({
      content: 'News',
      hash: 'hash-en-1',
    })

    const flow = useStartupFlow({ locale, routeName, fetchAnnouncements, storage })
    await flow.fetchAnnouncement(false)
    flow.onPrivacySettled()
    flow.onUpdateSettled()
    expect(flow.announcementsOpen.value).toBe(false)

    // Already read hash stays closed even on overview
    storage.setItem('diceframe_announcement_read_hash:en', 'hash-en-1')
    routeName.value = 'overview'
    await flow.fetchAnnouncement(false)
    expect(flow.hasUnreadAnnouncement.value).toBe(false)
    expect(flow.announcementsOpen.value).toBe(false)
  })
})
