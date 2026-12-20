import { computed, ref, watch, type Ref } from 'vue'
import { systemApi } from '@/api/endpoints'

export type AnnouncementLanguage = 'zh' | 'en'

const LEGACY_READ_HASH_KEY = 'diceframe_announcement_read_hash'
const QUIET_ANNOUNCEMENT_ROUTES = new Set(['login', 'join', 'create', 'play', 'town-play'])

export function normalizeAnnouncementLanguage(locale: string): AnnouncementLanguage {
  return String(locale || '').toLowerCase().startsWith('zh') ? 'zh' : 'en'
}

export function announcementReadKey(language: AnnouncementLanguage): string {
  return `diceframe_announcement_read_hash:${language}`
}

export function readStoredAnnouncementHash(
  language: AnnouncementLanguage,
  locale: string,
  storage: Pick<Storage, 'getItem'> | undefined = typeof localStorage !== 'undefined' ? localStorage : undefined,
): string {
  if (!storage) return ''
  try {
    return storage.getItem(announcementReadKey(language))
      || storage.getItem(`trpg_announcement_read_${locale}`)
      || (language === 'zh' ? storage.getItem(LEGACY_READ_HASH_KEY) : '')
      || ''
  } catch {
    return ''
  }
}

export function writeStoredAnnouncementHash(
  language: AnnouncementLanguage,
  locale: string,
  hash: string,
  storage: Pick<Storage, 'setItem'> | undefined = typeof localStorage !== 'undefined' ? localStorage : undefined,
): void {
  if (!storage || !hash) return
  try {
    storage.setItem(announcementReadKey(language), hash)
    storage.setItem(`trpg_announcement_read_${locale}`, hash)
  } catch { /* ignore */ }
}

export interface StartupFlowOptions {
  locale: Ref<string>
  routeName: Ref<string>
  fetchAnnouncements?: (lang: string) => Promise<{ content?: string; hash?: string; stale?: boolean }>
  storage?: Pick<Storage, 'getItem' | 'setItem'>
}

/**
 * Serializes startup dialogs strictly in order:
 * 1. StartupPrivacyModal (`privacySettled`)
 * 2. UpdatePromptModal (`updateSettled`)
 * 3. Unread Announcements auto-open (`announcementsOpen`)
 */
export function useStartupFlow(options: StartupFlowOptions) {
  const fetcher = options.fetchAnnouncements ?? ((lang: string) => systemApi.announcements(lang))
  const privacySettled = ref(false)
  const updateSettled = ref(false)

  const announcementsOpen = ref(false)
  const announcementMarkdown = ref('')
  const announcementHash = ref('')
  const announcementStale = ref(false)
  const hasUnreadAnnouncement = ref(false)
  const autoOpenedHashes = new Set<string>()
  let requestEpoch = 0

  const isQuietRoute = computed(() => QUIET_ANNOUNCEMENT_ROUTES.has(options.routeName.value))
  const updatePromptEnabled = computed(() => privacySettled.value)

  watch(isQuietRoute, (quiet) => {
    if (!quiet) tryAutoOpenAnnouncement()
  })

  function tryAutoOpenAnnouncement() {
    if (!privacySettled.value || !updateSettled.value) return false
    if (isQuietRoute.value) return false
    if (!hasUnreadAnnouncement.value || !announcementMarkdown.value || !announcementHash.value) return false
    const loc = options.locale.value
    const lang = normalizeAnnouncementLanguage(loc)
    if (readStoredAnnouncementHash(lang, loc, options.storage) === announcementHash.value) {
      hasUnreadAnnouncement.value = false
      return false
    }
    if (autoOpenedHashes.has(announcementHash.value)) return false
    autoOpenedHashes.add(announcementHash.value)
    announcementsOpen.value = true
    return true
  }

  function markAnnouncementRead() {
    if (!announcementHash.value) return
    const lang = normalizeAnnouncementLanguage(options.locale.value)
    writeStoredAnnouncementHash(lang, options.locale.value, announcementHash.value, options.storage)
    hasUnreadAnnouncement.value = false
  }

  async function fetchAnnouncement(markRead = false) {
    const epoch = ++requestEpoch
    const loc = options.locale.value
    const lang = normalizeAnnouncementLanguage(loc)
    const apiLang = lang === 'en' ? 'en' : 'zh-CN'
    try {
      const res = await fetcher(apiLang)
      if (epoch !== requestEpoch) return
      const md = String(res?.content || '').trim()
      const hash = String(res?.hash || '')
      announcementMarkdown.value = md
      announcementHash.value = hash
      announcementStale.value = Boolean(res?.stale)
      if (markRead && hash) {
        markAnnouncementRead()
      } else if (md && hash) {
        const stored = readStoredAnnouncementHash(lang, loc, options.storage)
        hasUnreadAnnouncement.value = stored !== hash
        tryAutoOpenAnnouncement()
      } else {
        hasUnreadAnnouncement.value = false
      }
    } catch {
      if (epoch !== requestEpoch) return
      announcementMarkdown.value = ''
      announcementHash.value = ''
      hasUnreadAnnouncement.value = false
    }
  }

  function onPrivacySettled() {
    privacySettled.value = true
  }

  function onUpdateSettled() {
    updateSettled.value = true
    tryAutoOpenAnnouncement()
  }

  async function openAnnouncements() {
    announcementsOpen.value = true
    await fetchAnnouncement(true)
  }

  function closeAnnouncements() {
    announcementsOpen.value = false
    markAnnouncementRead()
  }

  return {
    privacySettled,
    updateSettled,
    updatePromptEnabled,
    announcementsOpen,
    announcementMarkdown,
    announcementHash,
    announcementStale,
    hasUnreadAnnouncement,
    onPrivacySettled,
    onUpdateSettled,
    fetchAnnouncement,
    openAnnouncements,
    closeAnnouncements,
    markAnnouncementRead,
    tryAutoOpenAnnouncement,
  }
}
