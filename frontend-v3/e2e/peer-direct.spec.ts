/**
 * Real Dual/Multi-Browser WebRTC + Trystero 0.27 + Real Backend P2P E2E Regression Suite.
 *
 * Uses a self-contained local RFC-6455 Nostr WebSocket relay (zero external network,
 * zero public relays, Hub explicitly aborted) and verifies every item from the PR #1447
 * acceptance checklist across independent Chromium browser contexts:
 * 1. Hub disabled; both automatic (DFD1-) and manual (DFM1-O-/DFM1-A-) rooms work.
 * 2. Custom relay URL never connects to default public relays; Scale switch activates cleanly.
 * 3. Existing character binds directly into /play; open seat uses character creator;
 *    subsequent guest joining does not interrupt already connected guests.
 * 4. Dual browsers see public actions, quick rolls, checks, and GM updates without reload.
 * 5. Play page reload restores automatic seat, guides manual re-pairing, revokes seats
 *    cleanly, and keeps revoked invites rejected after host page reload.
 */

import { createHash } from 'node:crypto'
import { createServer, type Server } from 'node:http'
import type { AddressInfo, Socket } from 'node:net'
import type { APIRequestContext, Browser, Page } from '@playwright/test'
import { accessToken, appPath, expect, test } from './support'

interface LocalNostrRelay {
  url: string
  close: () => Promise<void>
}

function encodeWsTextFrame(text: string): Buffer {
  const payload = Buffer.from(text, 'utf8')
  if (payload.length < 126) {
    return Buffer.concat([Buffer.from([0x81, payload.length]), payload])
  }
  if (payload.length < 65536) {
    const header = Buffer.alloc(4)
    header[0] = 0x81
    header[1] = 126
    header.writeUInt16BE(payload.length, 2)
    return Buffer.concat([header, payload])
  }
  const header = Buffer.alloc(10)
  header[0] = 0x81
  header[1] = 127
  header.writeBigUInt64BE(BigInt(payload.length), 2)
  return Buffer.concat([header, payload])
}

function startLocalNostrRelay(): Promise<LocalNostrRelay> {
  return new Promise((resolveStart, rejectStart) => {
    interface ClientState {
      socket: Socket
      buffer: Buffer
      subs: Map<string, Array<{ kinds?: number[]; '#x'?: string[] }>>
    }
    const clients = new Set<ClientState>()
    const recentEvents: Array<{ id?: string; kind?: number; tags?: string[][] }> = []

    const matchesFilter = (
      event: { kind?: number; tags?: string[][] },
      filter: { kinds?: number[]; '#x'?: string[] },
    ): boolean => {
      if (filter.kinds?.length && (typeof event.kind !== 'number' || !filter.kinds.includes(event.kind))) {
        return false
      }
      if (filter['#x']?.length) {
        const eventTopics = new Set(
          (event.tags || [])
            .filter(tag => Array.isArray(tag) && tag[0] === 'x' && typeof tag[1] === 'string')
            .map(tag => tag[1]!),
        )
        if (!filter['#x'].some(topic => eventTopics.has(topic))) return false
      }
      return true
    }

    const handleNostrMessage = (client: ClientState, rawText: string) => {
      let msg: unknown
      try { msg = JSON.parse(rawText) } catch { return }
      if (!Array.isArray(msg) || !msg.length) return
      const kind = msg[0]
      if (kind === 'REQ' && typeof msg[1] === 'string') {
        const subId = msg[1]
        const filters = msg.slice(2).filter((f): f is { kinds?: number[]; '#x'?: string[] } => Boolean(f && typeof f === 'object'))
        client.subs.set(subId, filters)
        for (const ev of recentEvents) {
          if (filters.some(f => matchesFilter(ev, f))) {
            client.socket.write(encodeWsTextFrame(JSON.stringify(['EVENT', subId, ev])))
          }
        }
        client.socket.write(encodeWsTextFrame(JSON.stringify(['EOSE', subId])))
      } else if (kind === 'CLOSE' && typeof msg[1] === 'string') {
        client.subs.delete(msg[1])
      } else if (kind === 'EVENT' && msg[1] && typeof msg[1] === 'object') {
        const ev = msg[1] as { id?: string; kind?: number; tags?: string[][] }
        recentEvents.push(ev)
        if (recentEvents.length > 200) recentEvents.shift()
        if (ev.id) client.socket.write(encodeWsTextFrame(JSON.stringify(['OK', ev.id, true, ''])))
        for (const peer of clients) {
          for (const [subId, filters] of peer.subs) {
            if (filters.some(f => matchesFilter(ev, f))) {
              peer.socket.write(encodeWsTextFrame(JSON.stringify(['EVENT', subId, ev])))
              break
            }
          }
        }
      }
    }

    const server: Server = createServer((_req, res) => {
      res.writeHead(426)
      res.end('Upgrade Required')
    })

    server.on('upgrade', (req, socket) => {
      const key = req.headers['sec-websocket-key']
      if (!key) { socket.destroy(); return }
      const accept = createHash('sha1')
        .update(`${key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`)
        .digest('base64')
      socket.write(
        'HTTP/1.1 101 Switching Protocols\r\n'
        + 'Upgrade: websocket\r\n'
        + 'Connection: Upgrade\r\n'
        + `Sec-WebSocket-Accept: ${accept}\r\n\r\n`,
      )
      const client: ClientState = { socket, buffer: Buffer.alloc(0), subs: new Map() }
      clients.add(client)

      socket.on('data', (chunk: Buffer) => {
        client.buffer = Buffer.concat([client.buffer, chunk])
        while (client.buffer.length >= 2) {
          const first = client.buffer[0]!
          const second = client.buffer[1]!
          const opcode = first & 0x0f
          const masked = Boolean(second & 0x80)
          let len = second & 0x7f
          let offset = 2
          if (len === 126) {
            if (client.buffer.length < 4) return
            len = client.buffer.readUInt16BE(2)
            offset = 4
          } else if (len === 127) {
            if (client.buffer.length < 10) return
            len = Number(client.buffer.readBigUInt64BE(2))
            offset = 10
          }
          const maskBytes = masked ? 4 : 0
          if (client.buffer.length < offset + maskBytes + len) return
          const payload = Buffer.from(client.buffer.subarray(offset + maskBytes, offset + maskBytes + len))
          if (masked) {
            const mask = client.buffer.subarray(offset, offset + 4)
            for (let i = 0; i < payload.length; i += 1) payload[i] = payload[i]! ^ mask[i % 4]!
          }
          client.buffer = client.buffer.subarray(offset + maskBytes + len)
          if (opcode === 0x8) {
            socket.end()
            clients.delete(client)
            return
          }
          if (opcode === 0x9) {
            // Pong
            socket.write(Buffer.concat([Buffer.from([0x8a, payload.length]), payload]))
            continue
          }
          if (opcode === 0x1) handleNostrMessage(client, payload.toString('utf8'))
        }
      })
      socket.on('close', () => clients.delete(client))
      socket.on('error', () => clients.delete(client))
    })

    server.on('error', rejectStart)
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address() as AddressInfo
      resolveStart({
        url: `ws://127.0.0.1:${port}/nostr`,
        close: () => new Promise<void>((res) => {
          for (const c of clients) c.socket.destroy()
          clients.clear()
          server.close(() => res())
        }),
      })
    })
  })
}

async function createIsolatedMultiplayerGame(
  request: APIRequestContext,
  label: string,
): Promise<{ gameKey: string; existingActorId: string; existingActorName: string }> {
  const headers = {
    Authorization: `Bearer ${accessToken()}`,
    'Content-Type': 'application/json',
  }
  const createRes = await request.post('/api/games/create', {
    headers,
    data: {
      world_id: 'default_fantasy',
      game_name: `P2P ${label}`,
      solo: false,
      room_password: '',
      players: [
        { character_name: 'Host Warden', race: 'Human', class: 'Fighter' },
        { character_name: 'Aria Existing', race: 'Elf', class: 'Ranger' },
      ],
    },
  })
  expect(createRes.ok(), await createRes.text()).toBeTruthy()
  const created = await createRes.json() as { game_key?: string }
  const gameKey = String(created.game_key || '')
  expect(gameKey).toBeTruthy()

  // Ensure the created room has an open multiplayer state and find Aria's uid
  const charsRes = await request.get(`/api/games/${encodeURIComponent(gameKey)}/characters`, { headers })
  expect(charsRes.ok(), await charsRes.text()).toBeTruthy()
  const chars = await charsRes.json() as { players?: Array<{ user_id?: string; character_name?: string }> }
  const aria = (chars.players || []).find(p => p.character_name === 'Aria Existing')
  const existingActorId = String(aria?.user_id || '')
  expect(existingActorId).toBeTruthy()

  return { gameKey, existingActorId, existingActorName: 'Aria Existing' }
}

async function createIsolatedGuestPage(browser: Browser): Promise<{
  page: Page
  wsUrls: string[]
  close: () => Promise<void>
}> {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: 'zh-CN' })
  const page = await context.newPage()
  const wsUrls: string[] = []
  page.on('websocket', ws => wsUrls.push(ws.url()))
  await page.addInitScript((token) => {
    try {
      // Guest runs their own local DiceFrame UI; game API calls are aborted below
      // to guarantee 100% of gameplay traffic goes over WebRTC P2P.
      localStorage.setItem('trpg_access_token', token)
      localStorage.setItem('diceframe_locale', 'zh-CN')
      localStorage.setItem('diceframe_locale_chosen_v1', '1')
      localStorage.setItem('df_v3_upgrade_notice_seen', '1')
      localStorage.setItem('diceframe:onboarding:setup:v1', 'dismissed')
      localStorage.setItem('diceframe:onboarding:api-guide:v1', 'collapsed')
      for (const id of ['create', 'create-prefs', 'lorebook', 'play', 'creator', 'creator-studio']) {
        localStorage.setItem(`diceframe:guide:${id}`, 'done')
      }
    } catch { /* ignore */ }
  }, accessToken())

  // Block Hub AND block direct HTTP access to `/api/games/**` on the guest side!
  await page.route('**/api/rendezvous/**', route => route.abort())
  await page.route('**/api/games/**', route => route.abort())
  await page.route('**/api/system/update-check*', route => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({ ok: false, update_available: false }),
  }))
  await page.route('**/api/system/ui-bundle/check*', route => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({ ok: false, update_available: false }),
  }))
  await page.route('**/api/announcements*', route => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({ content: '', hash: '', stale: false }),
  }))

  return { page, wsUrls, close: () => context.close() }
}

const SHOT_DIR = process.env.DICEFRAME_PEER_SHOT_DIR || ''

async function maybeShot(page: Page, filename: string): Promise<void> {
  if (!SHOT_DIR) return
  await page.screenshot({ path: `${SHOT_DIR}/${filename}` })
}

async function openHostInviteModal(page: Page, t: (k: string) => string, shotDefaultWebLink = false): Promise<void> {
  const inviteBtn = page.getByRole('button', { name: t('multiplayerInvite') }).first()
  if (!(await inviteBtn.isVisible().catch(() => false))) {
    const gmTab = page.getByRole('button', { name: t('gmWorkbenchTab') }).first()
    await expect(gmTab).toBeVisible()
    await gmTab.click()
  }
  await expect(inviteBtn).toBeVisible()
  await inviteBtn.click()
  const webTab = page.getByRole('tab', { name: t('inviteTabWebLink') })
  await expect(webTab).toBeVisible()
  await expect(webTab).toHaveAttribute('aria-selected', 'true')
  if (shotDefaultWebLink) {
    await maybeShot(page, '00_host_invite_default_weblink.png')
  }
  await page.getByRole('tab', { name: t('inviteTabDirectConnect') }).click()
  await expect(page.locator('[data-testid="direct-connect-advanced"]')).toBeVisible()
}

async function checkPartyUpdates(
  request: APIRequestContext,
  gameKey: string,
  existingActorId: string,
  t: (key: string) => string,
  roller: Page,
  viewers: Page[],
): Promise<void> {
  const g1Composer = roller.locator('[data-guide-target="play-composer"]')
  // Guest 1 rolls a public die (free roll) -> BOTH browsers see the roll card live without reloading
  await g1Composer.getByRole('button', { name: t('freeRoll') }).click()
  const freeRollDialog = roller.getByRole('dialog')
  await expect(freeRollDialog).toBeVisible()
  await freeRollDialog.getByPlaceholder(t('optional')).fill('Lantern Perception')
  await freeRollDialog.getByRole('button', { name: t('rollAction'), exact: true }).click()
  for (const viewer of viewers) {
    await expect(viewer.locator('[data-testid="manual-roll-timeline-card"]')).toContainText('Lantern Perception', { timeout: 15_000 })
  }
  await roller.keyboard.press('Escape')

  // Host creates a DC check request for Aria -> Guest 1 resolves it over WebRTC -> BOTH see the verdict live!
  const hostHeaders = {
    Authorization: `Bearer ${accessToken()}`,
    'Content-Type': 'application/json',
  }
  const detailRes = await request.get(`/api/games/${encodeURIComponent(gameKey)}`, { headers: hostHeaders })
  expect(detailRes.ok(), await detailRes.text()).toBeTruthy()
  const detailBody = await detailRes.json() as { run_id?: string }
  const reqRes = await request.post(`/api/games/${encodeURIComponent(gameKey)}/roll-requests`, {
    headers: hostHeaders,
    data: {
      operation_id: `e2e_chk_${Date.now()}`,
      run_id: String(detailBody.run_id || ''),
      formula: '1d20',
      label: 'Bridge Balance Check',
      purpose: 'check',
      target: 10,
      comparison: 'at_least',
      target_uids: [existingActorId],
      visibility: 'party',
    },
  })
  expect(reqRes.ok(), await reqRes.text()).toBeTruthy()

  // Guest 1 opens Dice modal, sees the pending DC 10 check request, resolves it over WebRTC -> BOTH see the check verdict live!
  await g1Composer.getByRole('button', { name: t('freeRoll') }).click()
  const checkDialog = roller.getByRole('dialog')
  await expect(checkDialog).toContainText('Bridge Balance Check', { timeout: 15_000 })
  await checkDialog.getByRole('button', { name: t('rollAction'), exact: true }).first().click()
  await roller.keyboard.press('Escape')
  for (const viewer of viewers) {
    await expect(viewer.locator('[data-testid="manual-roll-timeline-card"]').filter({ hasText: 'Bridge Balance Check' })).toContainText(/Aria Existing/u, { timeout: 15_000 })
  }

  // Host publishes a GM narration reply -> Guest 1 sees GM reply live without reloading!
  const gmNarration = 'GM confirms the lantern reveals ancient runes along the bridge.'
  const editRes = await request.patch(`/api/games/${encodeURIComponent(gameKey)}/rounds/0/narration`, {
    headers: hostHeaders,
    data: { text: gmNarration },
  })
  expect(editRes.ok(), await editRes.text()).toBeTruthy()
  for (const viewer of viewers) {
    await expect(viewer.locator('[data-guide-target="play-chronicle"]')).toContainText(gmNarration, { timeout: 15_000 })
  }
}

test.describe('V3 P2P Dual-Browser Real WebRTC Regression', () => {
  test('Hubless automatic (DFD1-): custom relay + scale, existing & open seats, live sync, reload, revoke + host reload', async ({
    page, request, browser, appLocale, t, pageErrors,
  }) => {
    test.skip(appLocale !== 'zh-CN', 'Run dual-browser WebRTC regression once per CI run')
    test.setTimeout(120_000)

    const relay = await startLocalNostrRelay()
    const hostWsUrls: string[] = []
    page.on('websocket', ws => hostWsUrls.push(ws.url()))
    await page.route('**/api/rendezvous/**', route => route.abort())

    const guest1 = await createIsolatedGuestPage(browser)
    const guest2 = await createIsolatedGuestPage(browser)

    try {
      const { gameKey, existingActorId } = await createIsolatedMultiplayerGame(request, 'Hubless')

      // Host enters PlayPage and creates a Hubless room pinned to ONLY our local Nostr relay + Scale ON
      await page.goto(appPath(`/play?game=${encodeURIComponent(gameKey)}`))
      await expect(page.locator('[data-guide-target="play-composer"] textarea')).toBeVisible()
      await openHostInviteModal(page, t, true)

      const advanced = page.locator('[data-testid="direct-connect-advanced"]')
      await advanced.locator('summary').click()
      await page.locator('[data-testid="direct-connect-custom-relays"]').fill(relay.url)
      await page.locator('[data-testid="direct-connect-scale-switch"]').click()
      await page.locator('[data-testid="direct-connect-privacy-check"]').click()
      await page.locator('[data-testid="direct-connect-create-btn"]').click()

      const cards = page.locator('[data-testid="direct-connect-invite-card"]')
      await expect(cards.first()).toBeVisible({ timeout: 15_000 })

      // Verify ONLY our custom local relay was opened (ZERO public relays!)
      await expect.poll(() => hostWsUrls.length, { timeout: 10_000 }).toBeGreaterThan(0)
      expect(hostWsUrls.every(u => u.startsWith(relay.url))).toBe(true)

      const existingCard = cards.filter({ has: page.locator(`[data-actor-id="${existingActorId}"]`) }).first()
      const existingInviteCode = (await page.locator(`[data-testid="direct-connect-invite-card"][data-actor-id="${existingActorId}"] [data-testid="direct-connect-invite-code"]`).textContent())!.trim()
      const openInviteCode = (await page.locator('[data-testid="direct-connect-invite-card"][data-actor-id=""] [data-testid="direct-connect-invite-code"]').first().textContent())!.trim()
      expect(existingInviteCode.startsWith('DFD1-')).toBe(true)
      expect(openInviteCode.startsWith('DFD1-')).toBe(true)
      expect(existingCard).toBeDefined()

      // Guest 1 joins with EXISTING character invite -> binds identity and enters /play directly (NO character creator!)
      await guest1.page.goto(appPath(`/overview?open_invite=${encodeURIComponent(existingInviteCode)}`))
      await expect(guest1.page.locator('[data-testid="friend-join-hubless"]')).toBeVisible()
      await maybeShot(guest1.page, '03_guest_join_hubless_modal.png')
      await guest1.page.locator('[data-testid="friend-join-hubless"]').click()

      await expect(guest1.page.locator('[data-guide-target="play-composer"] textarea')).toBeVisible({ timeout: 25_000 })
      expect(guest1.wsUrls.length).toBeGreaterThan(0)
      expect(guest1.wsUrls.every(u => u.startsWith(relay.url))).toBe(true)
      await maybeShot(page, '01_host_direct_connect_hubless.png')

      // Guest 1 submits a public action -> succeeds without player_identity_required and Host sees it LIVE without reload
      const g1Composer = guest1.page.locator('[data-guide-target="play-composer"]')
      await g1Composer.locator('textarea').fill('Aria checks the lantern oil')
      await g1Composer.getByRole('button', { name: t('actAction'), exact: true }).click()
      await expect(guest1.page.locator('[data-guide-target="play-chronicle"]')).toContainText('Aria checks the lantern oil', { timeout: 15_000 })

      // Close host invite modal and verify Host sees Guest 1's action without reloading
      await page.keyboard.press('Escape')
      await expect(page.locator('[data-guide-target="play-chronicle"]')).toContainText('Aria checks the lantern oil', { timeout: 15_000 })

      await checkPartyUpdates(request, gameKey, existingActorId, t, guest1.page, [page, guest1.page])

      // Guest 2 joins an OPEN SEAT -> sees character creator form, creates new hero, enters /play without breaking Guest 1
      await guest2.page.goto(appPath(`/overview?open_invite=${encodeURIComponent(openInviteCode)}`))
      await expect(guest2.page.locator('[data-testid="friend-join-hubless"]')).toBeVisible()
      await guest2.page.locator('[data-testid="friend-join-hubless"]').click()

      await expect(guest2.page).toHaveURL(/#\/join/u, { timeout: 25_000 })
      await expect(guest2.page.locator('[data-testid="join-enter-btn"]')).toBeVisible({ timeout: 25_000 })
      await guest2.page.getByPlaceholder(t('characterNamePlaceholder')).fill('Lyra Newcomer')
      await guest2.page.locator('[data-testid="join-enter-btn"]').click()
      await expect(guest2.page.locator('[data-guide-target="play-composer"] textarea')).toBeVisible({ timeout: 20_000 })

      // Guest 2 submits action -> Guest 1 (still connected!) sees it live without reload
      const g2Composer = guest2.page.locator('[data-guide-target="play-composer"]')
      await g2Composer.locator('textarea').fill('Lyra scans the eastern ridge')
      await g2Composer.getByRole('button', { name: t('actAction'), exact: true }).click()
      await expect(guest1.page.locator('[data-guide-target="play-chronicle"]')).toContainText('Lyra scans the eastern ridge', { timeout: 20_000 })

      // Host submits an action -> Guest 1 sees Host's update live without reload
      const hostComposer = page.locator('[data-guide-target="play-composer"]')
      await hostComposer.locator('textarea').fill('Host signals the party forward')
      await hostComposer.getByRole('button', { name: t('actAction'), exact: true }).click()
      await expect(guest1.page.locator('[data-guide-target="play-chronicle"]')).toContainText('Host signals the party forward', { timeout: 20_000 })
      await maybeShot(guest1.page, '04_guest_play_live_p2p.png')

      // Play page direct refresh on Guest 1 (automatic mode) -> auto-restores session and original seat!
      await guest1.page.reload()
      await expect(guest1.page.locator('[data-guide-target="play-composer"] textarea')).toBeVisible({ timeout: 25_000 })
      await expect(guest1.page.locator('[data-guide-target="play-chronicle"]')).toContainText('Host signals the party forward')

      // Host revokes Guest 1's seat -> Guest 1 is cut off, Guest 2 rebinds/reloads without resurrecting Guest 1,
      // AND after Host reloads /play, old invite still cannot rejoin!
      await openHostInviteModal(page, t)
      await page.locator(`[data-testid="direct-connect-invite-card"][data-actor-id="${existingActorId}"] [data-testid="direct-connect-revoke-btn"]`).click()
      await expect(page.locator(`[data-testid="direct-connect-invite-card"][data-actor-id="${existingActorId}"]`)).toHaveCount(0)

      // Remaining Guest 2 reloads and rebinds seat on Host -> MUST NOT write revoked Guest 1 back into Host persistence!
      await guest2.page.reload()
      await expect(guest2.page.locator('[data-guide-target="play-composer"] textarea')).toBeVisible({ timeout: 25_000 })

      // Host reloads /play -> restores only remaining non-revoked seats
      await page.reload()
      await expect(page.locator('[data-guide-target="play-composer"] textarea')).toBeVisible({ timeout: 15_000 })

      // Revoked Guest 1 attempts to rejoin using the old DFD1- invite -> MUST fail, never reach /play composer
      await guest1.page.goto(appPath(`/overview?open_invite=${encodeURIComponent(existingInviteCode)}`))
      await guest1.page.locator('[data-testid="friend-join-hubless"]').click()
      await expect(guest1.page.locator('[data-guide-target="play-composer"] textarea')).toHaveCount(0)
      await expect(guest1.page.getByText(/invalid_seat_proof|seat_revoked|连接失败|已关闭/u).first()).toBeVisible({ timeout: 20_000 })

      expect(pageErrors).toEqual([])
    } finally {
      await guest1.close()
      await guest2.close()
      await relay.close()
    }
  })

  test('Manual pairing (DFM1-O-/DFM1-A-): zero relays/Hub, existing seat binds directly, 2nd peer preserves 1st, reload guides re-pairing', async ({
    page, request, browser, appLocale, t, pageErrors,
  }) => {
    test.skip(appLocale !== 'zh-CN', 'Run dual-browser WebRTC regression once per CI run')
    test.setTimeout(120_000)

    const hostWsUrls: string[] = []
    page.on('websocket', ws => hostWsUrls.push(ws.url()))
    await page.route('**/api/rendezvous/**', route => route.abort())

    const guest1 = await createIsolatedGuestPage(browser)
    const guest2 = await createIsolatedGuestPage(browser)

    try {
      const { gameKey, existingActorId } = await createIsolatedMultiplayerGame(request, 'Manual')
      const subscribedActors = new Set<string>()
      page.on('response', response => {
        const url = new URL(response.url())
        const user = url.searchParams.get('user')
        if (response.ok() && url.pathname.endsWith('/sse-ticket') && url.searchParams.get('delegate') === '1' && user) {
          subscribedActors.add(user)
        }
      })

      await page.goto(appPath(`/play?game=${encodeURIComponent(gameKey)}`))
      await expect(page.locator('[data-guide-target="play-composer"] textarea')).toBeVisible()
      await openHostInviteModal(page, t)

      const manualSection = page.locator('[data-testid="direct-connect-manual-section"]')
      await manualSection.locator('summary').click()

      // Select seat 0 (the pre-existing player 'Aria Existing') and generate Manual Offer
      await page.locator('[data-testid="direct-connect-manual-offer-btn"]').click()
      const offerInput = page.locator('[data-testid="direct-connect-manual-offer-code"]')
      await expect(offerInput).toBeVisible({ timeout: 15_000 })
      const offer1 = await offerInput.inputValue()
      expect(offer1.startsWith('DFM1-O-')).toBe(true)

      // Guest 1 accepts manual offer -> produces DFM1-A- answer
      await guest1.page.goto(appPath(`/overview?open_invite=${encodeURIComponent(offer1)}`))
      await expect(guest1.page.locator('[data-testid="friend-join-manual-accept"]')).toBeVisible()
      await guest1.page.locator('[data-testid="friend-join-manual-accept"]').click()
      const answerInput = guest1.page.locator('[data-testid="friend-join-manual-answer-code"]')
      await expect(answerInput).toBeVisible({ timeout: 15_000 })
      const answer1 = await answerInput.inputValue()
      expect(answer1.startsWith('DFM1-A-')).toBe(true)

      // Host pastes Answer 1 -> Guest 1 connects, binds existing role directly, and lands on /play (NO character creator!)
      await page.locator('[data-testid="direct-connect-manual-answer-input"]').fill(answer1)
      await page.locator('[data-testid="direct-connect-manual-connect-btn"]').click()

      await expect(guest1.page.locator('[data-guide-target="play-composer"] textarea')).toBeVisible({ timeout: 25_000 })
      // Prove ZERO WebSocket relays were touched in manual mode!
      expect(hostWsUrls).toEqual([])
      expect(guest1.wsUrls).toEqual([])

      // Guest 1 submits action -> succeeds without player_identity_required!
      const g1Composer = guest1.page.locator('[data-guide-target="play-composer"]')
      await g1Composer.locator('textarea').fill('Aria manual direct action')
      await g1Composer.getByRole('button', { name: t('actAction'), exact: true }).click()
      await expect(guest1.page.locator('[data-guide-target="play-chronicle"]')).toContainText('Aria manual direct action', { timeout: 15_000 })

      // Host generates a 2nd manual offer for an open seat -> Guest 1 must NOT be interrupted!
      const seatSelect = page.locator('[data-testid="direct-connect-manual-seat"]')
      if (await seatSelect.isVisible().catch(() => false)) {
        await seatSelect.selectOption('1')
      }
      await page.locator('[data-testid="direct-connect-manual-offer-btn"]').click()
      await expect.poll(async () => await offerInput.inputValue(), { timeout: 15_000 }).not.toBe(offer1)
      const offer2 = await offerInput.inputValue()

      await guest2.page.goto(appPath(`/overview?open_invite=${encodeURIComponent(offer2)}`))
      await guest2.page.locator('[data-testid="friend-join-manual-accept"]').click()
      const answer2Input = guest2.page.locator('[data-testid="friend-join-manual-answer-code"]')
      await expect(answer2Input).toBeVisible({ timeout: 15_000 })
      const answer2 = await answer2Input.inputValue()

      await page.locator('[data-testid="direct-connect-manual-answer-input"]').fill(answer2)
      await page.locator('[data-testid="direct-connect-manual-connect-btn"]').click()
      await expect(guest2.page).toHaveURL(/#\/join/u, { timeout: 25_000 })
      await expect(guest2.page.locator('[data-testid="join-enter-btn"]')).toBeVisible({ timeout: 25_000 })
      await expect(page.locator('[data-testid="direct-connect-manual-seat-row"]').first()).toContainText(t('directConnectSeatConnected'), { timeout: 10_000 })
      await maybeShot(page, '02_host_manual_pairing.png')

      await guest2.page.getByPlaceholder(t('characterNamePlaceholder')).fill('Lyra Newcomer')
      await guest2.page.locator('[data-testid="join-enter-btn"]').click()
      await expect(guest2.page.locator('[data-guide-target="play-composer"] textarea')).toBeVisible({ timeout: 20_000 })
      await expect.poll(() => subscribedActors.size).toBe(2)

      // Verify Guest 1 is STILL connected and can still act!
      await g1Composer.locator('textarea').fill('Aria still connected after peer 2')
      await g1Composer.getByRole('button', { name: t('actAction'), exact: true }).click()
      await page.keyboard.press('Escape')
      await expect(page.locator('[data-guide-target="play-chronicle"]')).toContainText('Aria still connected after peer 2', { timeout: 15_000 })

      await expect(guest2.page.locator('[data-guide-target="play-chronicle"]')).toContainText('Aria still connected after peer 2', { timeout: 15_000 })
      const g2Composer = guest2.page.locator('[data-guide-target="play-composer"]')
      await g2Composer.locator('textarea').fill('Lyra searches the bridge')
      await g2Composer.getByRole('button', { name: t('actAction'), exact: true }).click()
      await expect(guest1.page.locator('[data-guide-target="play-chronicle"]')).toContainText('Lyra searches the bridge', { timeout: 15_000 })
      await checkPartyUpdates(request, gameKey, existingActorId, t, guest1.page, [page, guest1.page, guest2.page])

      // Guest 1 reloads /play in manual mode -> MUST show clear re-pairing guidance instead of crashing
      await guest1.page.reload()
      await expect(guest1.page.locator('[data-testid="play-peer-repair-btn"]')).toBeVisible({ timeout: 15_000 })
      await expect(guest1.page.getByText(t('directConnectManualRepairTitle'))).toBeVisible()
      await maybeShot(guest1.page, '05_guest_manual_reload_repair.png')

      expect(pageErrors).toEqual([])
    } finally {
      await guest1.close()
      await guest2.close()
    }
  })
})
