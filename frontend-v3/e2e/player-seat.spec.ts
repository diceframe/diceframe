import type { APIRequestContext, Page } from '@playwright/test'
import { appPath, accessToken, E2E_ROOM_GAME_KEY, E2E_ROOM_WORLD_NAME, expect, test } from './support'

async function requestSeatToken(request: APIRequestContext, uid: string, rotate: boolean) {
  return request.post(
    `/api/games/${encodeURIComponent(E2E_ROOM_GAME_KEY)}/players/${encodeURIComponent(uid)}/seat-token`,
    {
      headers: {
        Authorization: `Bearer ${accessToken()}`,
        'X-TRPG-Confirm': 'true',
        'Content-Type': 'application/json',
      },
      data: rotate ? { rotate: true } : {},
    },
  )
}

async function issueSeatToken(request: APIRequestContext, uid: string): Promise<string> {
  let res = await requestSeatToken(request, uid, false)
  if (!res.ok()) {
    const failed = await res.json() as { error_code?: string }
    if (failed.error_code === 'SEAT_TOKEN_EXISTS') res = await requestSeatToken(request, uid, true)
  }
  expect(res.ok()).toBeTruthy()
  const body = await res.json() as { ok?: boolean; token?: string; seat_token?: string }
  expect(body.ok).toBe(true)
  return String(body.token || body.seat_token || '')
}

async function prepareGuestPage(page: Page): Promise<void> {
  await page.addInitScript(() => {
    try {
      localStorage.setItem('diceframe_locale', 'zh-CN')
      localStorage.setItem('diceframe_locale_chosen_v1', '1')
      localStorage.setItem('df_v3_upgrade_notice_seen', '1')
      localStorage.setItem('diceframe:onboarding:setup:v1', 'dismissed')
      localStorage.setItem('diceframe:onboarding:api-guide:v1', 'collapsed')
      for (const id of ['create', 'create-prefs', 'lorebook', 'play', 'creator', 'creator-studio']) {
        localStorage.setItem(`diceframe:guide:${id}`, 'done')
      }
    } catch { /* ignore */ }
  })
  await page.route('**/api/system/update-check*', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ ok: false, update_available: false, error: 'disabled in e2e' }),
  }))
  await page.route('**/api/system/ui-bundle/check*', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ ok: false, update_available: false, error: 'disabled in e2e' }),
  }))
  await page.route('**/api/announcements*', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ content: '', hash: '', stale: false }),
  }))
}

test('ordinary player seat catches up with the host action without reloading', async ({ page, request, browser, t, pageErrors }) => {
  const token = await issueSeatToken(request, 'e2e-player')
  const base = `http://127.0.0.1:${process.env.TRPG_E2E_PORT || '18000'}`

  const friendContext = await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: 'zh-CN' })
  const friend = await friendContext.newPage()
  await prepareGuestPage(friend)

  // Hold the SSE subscription until after the host action lands, reproducing
  // the snapshot -> subscribe gap where the server suppresses missed state as
  // the fresh-connection baseline.
  let releaseSse!: () => void
  const sseGate = new Promise<void>((resolve) => { releaseSse = resolve })
  let sseHeld = false
  await friend.route((url) => url.pathname.endsWith('/sse'), async (route) => {
    if (!sseHeld) {
      sseHeld = true
      await sseGate
    }
    await route.continue()
  })

  await friend.goto(`${base}/#/join?game=${encodeURIComponent(E2E_ROOM_GAME_KEY)}&share=1&seat=${encodeURIComponent(token)}`)
  await expect(friend.locator('[data-guide-target="play-composer"] textarea')).toBeVisible()
  await expect(friend.getByRole('heading', { level: 1, name: E2E_ROOM_WORLD_NAME, exact: true })).toBeVisible()
  await expect.poll(() => sseHeld, { timeout: 10_000 }).toBe(true)

  // Host opens the same room as the GM seat and submits an action.
  await page.goto(appPath(`/play?game=${encodeURIComponent(E2E_ROOM_GAME_KEY)}&share=1&user=e2e-gm&delegate=1`))
  const hostComposer = page.locator('[data-guide-target="play-composer"]')
  await expect(hostComposer.locator('textarea')).toBeVisible()
  await hostComposer.locator('textarea').fill('Host inspection action')
  const hostSend = hostComposer.getByRole('button', { name: t('actAction'), exact: true })
  await expect(hostSend).toBeEnabled()
  await hostSend.click()
  await expect(page.locator('[data-guide-target="play-chronicle"]')).toContainText('Host inspection action')
  expect(pageErrors).toEqual([])

  // The player page must reconcile from the baseline once the stream connects,
  // without a reload.
  releaseSse()
  await expect(friend.locator('[data-guide-target="play-chronicle"]')).toContainText('Host inspection action', { timeout: 20_000 })
  await friendContext.close()
})
