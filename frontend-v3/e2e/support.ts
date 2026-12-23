import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { expect as baseExpect, test as base } from '@playwright/test'
import type { APIRequestContext, Page, TestInfo } from '@playwright/test'

// The V3 app lazy-loads catalogues and settings; on cold/slow machines a page
// can take several seconds before its first meaningful content is visible.
export const expect = baseExpect.configure({ timeout: 15_000 })

export type E2eLocale = 'zh-CN' | 'en'

export type Translator = (key: string, params?: Record<string, string | number>) => string

/** Seeded by scripts/prepare_e2e_data.py (E2E_GAME_KEY / E2E_LORE_WORLD_ID). */
export const E2E_ROOM_GAME_KEY = 'web|e2e-room|web_bot'
export const E2E_ROOM_WORLD_NAME = 'E2E Adventure'
export const E2E_LORE_WORLD_ID = 'e2e_lore_golden'
export const E2E_LORE_WORLD_NAME = 'Golden Lore World'

/**
 * Guided-tour ids registered across V3 (useGuidedTour reads
 * `diceframe:guide:<id> === 'done'`); seeded so auto-start tours never overlay
 * the pages under test.
 */
const GUIDE_IDS = ['create', 'create-prefs', 'lorebook', 'play', 'creator', 'creator-studio']

function loadLocaleMessages(locale: E2eLocale): Record<string, string> {
  // Playwright runs from frontend-v3 (npm run test:e2e / run_v3_e2e.py).
  const file = resolve(process.cwd(), 'src', 'i18n', 'locales', `${locale}.json`)
  return JSON.parse(readFileSync(file, 'utf8')) as Record<string, string>
}

const MESSAGES: Record<E2eLocale, Record<string, string>> = {
  'zh-CN': loadLocaleMessages('zh-CN'),
  en: loadLocaleMessages('en'),
}

export function resolveProjectLocale(testInfo: TestInfo): E2eLocale {
  const raw = String(testInfo.project.use.locale || '').toLowerCase()
  return raw.startsWith('en') ? 'en' : 'zh-CN'
}

/** Resolve a vue-i18n key against the V3 locale JSON for the current project. */
export function translatorFor(locale: E2eLocale): Translator {
  const messages = MESSAGES[locale]
  const fallback = MESSAGES.en
  return (key, params) => {
    let text = messages[key] ?? fallback[key] ?? key
    if (params) {
      text = text.replace(/\{(\w+)\}/g, (match, name: string) => (name in params ? String(params[name]) : match))
    }
    return text
  }
}

/** Hash-router target for the V3 app served at `/`. */
export function appPath(route: string): string {
  return `/#${route.startsWith('/') ? route : `/${route}`}`
}

export function accessToken(): string {
  const dataDir = process.env.DICEFRAME_E2E_DATA_DIR
  if (!dataDir) throw new Error('DICEFRAME_E2E_DATA_DIR is required; run E2E through npm run test:e2e')
  return readFileSync(resolve(dataDir, 'access_token.txt'), 'utf8').trim()
}

async function announcementHash(request: APIRequestContext, lang: string): Promise<string> {
  try {
    // The server may fetch announcement content from the network on a cold
    // data dir; keep the setup bounded so an offline/slow network cannot stall
    // every test in front of the browser.
    const response = await request.get(`/api/announcements?lang=${lang}`, { timeout: 8_000 })
    if (!response.ok()) return ''
    const payload = await response.json() as { hash?: unknown }
    return typeof payload.hash === 'string' ? payload.hash : ''
  } catch {
    return ''
  }
}

async function announcementHashes(request: APIRequestContext): Promise<{ zh: string; en: string }> {
  const [zh, en] = await Promise.all([
    announcementHash(request, 'zh-CN'),
    announcementHash(request, 'en'),
  ])
  return { zh, en }
}

// The runner keeps one temp data dir for the whole Playwright process, so the
// announcement hashes are stable across tests in a worker.
let sharedHashes: Promise<{ zh: string; en: string }> | null = null
function sharedAnnouncementHashes(request: APIRequestContext): Promise<{ zh: string; en: string }> {
  if (!sharedHashes) sharedHashes = announcementHashes(request)
  return sharedHashes
}

/**
 * Keep startup update prompts out of the deterministic run: the live update
 * check talks to GitHub and may legitimately report a newer release than the
 * worktree; failing the check matches the server's offline shape.
 */
async function neutralizeUpdateChecks(page: Page): Promise<void> {
  const offline = { ok: false, update_available: false, error: 'disabled in e2e' }
  await page.route('**/api/system/update-check*', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(offline),
  }))
  await page.route('**/api/system/ui-bundle/check*', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(offline),
  }))
}

export async function seedAuthenticatedStorage(
  page: Page,
  request: APIRequestContext,
  locale: E2eLocale,
): Promise<void> {
  const hashes = await sharedAnnouncementHashes(request)
  if (!hashes.zh && !hashes.en) {
    // Announcement content could not be resolved (offline / slow server):
    // answer the browser's announcement request with an empty payload so the
    // unread-announcement modal can never interrupt the test.
    await page.route('**/api/announcements*', (route) => route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ content: '', hash: '', stale: false }),
    }))
  }
  await page.addInitScript(({ token, locale, hashes, guides }) => {
    try {
      localStorage.setItem('trpg_access_token', token)
      localStorage.setItem('diceframe_locale', locale)
      localStorage.setItem('diceframe_locale_chosen_v1', '1')
      // Announcements are read per language: V3 uses `...:zh` / `...:en`, and
      // also honours the per-locale V2 key when present.
      if (hashes.zh) {
        localStorage.setItem('diceframe_announcement_read_hash:zh', hashes.zh)
        localStorage.setItem('diceframe_announcement_read_hash', hashes.zh)
        localStorage.setItem('trpg_announcement_read_zh-CN', hashes.zh)
      }
      if (hashes.en) {
        localStorage.setItem('diceframe_announcement_read_hash:en', hashes.en)
        localStorage.setItem('trpg_announcement_read_en', hashes.en)
      }
      // One-time V3 upgrade notice / first-run onboarding overlays.
      localStorage.setItem('df_v3_upgrade_notice_seen', '1')
      localStorage.setItem('diceframe:onboarding:setup:v1', 'dismissed')
      localStorage.setItem('diceframe:onboarding:api-guide:v1', 'collapsed')
      // Stable layout defaults for assertions and screenshots-free geometry.
      localStorage.setItem('df_v3_sidebar_collapsed', '0')
      localStorage.setItem('df_play_cinema_mode', '0')
      for (const id of guides) localStorage.setItem(`diceframe:guide:${id}`, 'done')
    } catch {
      // Opaque origins (about:blank) cannot access localStorage; ignore.
    }
  }, { token: accessToken(), locale, hashes, guides: GUIDE_IDS })
}

/**
 * Assert the document and the AppShell scroll viewport have no horizontal
 * overflow. AppShell's `<main>` is `overflow-y-auto`, which also makes it the
 * horizontal scroll container for page content.
 */
export async function expectNoHorizontalOverflow(
  page: Page,
  label = 'page',
  options: { checkMain?: boolean } = {},
): Promise<void> {
  const metrics = await page.evaluate(() => {
    const doc = document.documentElement
    const main = document.querySelector('main')
    return {
      viewport: window.innerWidth,
      documentScrollWidth: Math.max(doc.scrollWidth, document.body ? document.body.scrollWidth : 0),
      main: main ? { scrollWidth: main.scrollWidth, clientWidth: main.clientWidth } : null,
    }
  })
  expect.soft(metrics.documentScrollWidth, `${label}: document wider than viewport`).toBeLessThanOrEqual(metrics.viewport + 1)
  if (options.checkMain !== false && metrics.main) {
    expect
      .soft(metrics.main.scrollWidth, `${label}: main scroll container overflows horizontally`)
      .toBeLessThanOrEqual(metrics.main.clientWidth + 1)
  }
}

interface AppFixtures {
  appLocale: E2eLocale
  t: Translator
  pageErrors: string[]
  authenticated: void
}

/**
 * Locale-aware test with an authenticated, overlay-free browser context:
 * the access token, project locale, announcement read state and tour
 * dismissal are seeded through an init script before the app boots.
 */
export const test = base.extend<AppFixtures>({
  appLocale: async ({ page: _page }, use, testInfo) => {
    await use(resolveProjectLocale(testInfo))
  },
  t: async ({ appLocale }, use) => {
    await use(translatorFor(appLocale))
  },
  pageErrors: async ({ page }, use) => {
    const errors: string[] = []
    page.on('pageerror', (error) => { errors.push(error.message) })
    await use(errors)
  },
  authenticated: [async ({ page, request, appLocale }, use) => {
    await neutralizeUpdateChecks(page)
    await seedAuthenticatedStorage(page, request, appLocale)
    await use()
  }, { auto: true }],
})

/** Base test for specs that need an unauthenticated / unprepped page (e.g. login). */
export const anonymousTest = base

// Cold catalogue/settings loads can take several seconds; give each page smoke
// test room to wait for its real content instead of failing on the 30s default.
test.beforeEach(async ({ appLocale: _locale }, testInfo) => {
  testInfo.setTimeout(60_000)
})
