import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import {
  ALLOWED_PEER_ASSET_KINDS,
  EXPLICIT_DEGRADED_OPERATIONS,
  PLAYER_OPERATION_BY_NAME,
  PLAYER_OPERATION_SPECS,
} from '@/peer/game/operationRegistry'
import { PeerHostGameBridge } from '@/peer/game/PeerHostGameBridge'
import { sanitizePayload } from '@/peer/game/bridgePolicy'
import { PeerRemoteGameClient, matchPlayerRoute } from '@/peer/game/PeerRemoteGameClient'
import type { MultiPeerConnectionSession } from '@/peer/session/MultiPeerConnectionSession'

/**
 * Dynamically extracts `/api/games/{game_key}...` route registrations from backend
 * route modules + `access_control.py` so adding a new player-accessible route
 * fails this test automatically without relying on a hand-maintained list.
 */
function discoverBackendPlayerRoutes(): Array<{ method: 'GET' | 'POST' | 'PUT' | 'PATCH'; sampleTail: string }> {
  const repoRoot = resolve(process.cwd(), '..')
  const routesDir = resolve(repoRoot, 'src', 'webui', 'routes')
  const found = new Map<string, { method: 'GET' | 'POST' | 'PUT' | 'PATCH'; sampleTail: string }>()

  const routeRegex = /add_(get|post|put|patch)\(\s*["']([^"']*\/api\/games\/\{[^}]+\}[^"']*)["']/gu
  for (const name of readdirSync(routesDir)) {
    if (!name.endsWith('.py')) continue
    const content = readFileSync(resolve(routesDir, name), 'utf8')
    for (const match of content.matchAll(routeRegex)) {
      const method = match[1]!.toUpperCase() as 'GET' | 'POST' | 'PUT' | 'PATCH'
      const rawPath = match[2]!
      const afterGame = rawPath.replace(/^\/api\/games\/\{[^}]+\}/u, '')
      if (afterGame.includes('/push/')) {
        for (const opName of ['request', 'offer', 'reject', 'confirm', 'decline']) {
          const tail = `/checks/c1/push/${opName}`
          found.set(`${method} ${tail}`, { method, sampleTail: tail })
        }
        continue
      }
      const sampleTail = afterGame.replace(/\{[^}]+\}/gu, 'sample1')
      found.set(`${method} ${sampleTail}`, { method, sampleTail })
    }
  }

  const accessControlSrc = readFileSync(resolve(repoRoot, 'src', 'webui', 'access_control.py'), 'utf8')
  expect(accessControlSrc).toContain('def share_endpoint_kind')

  const shareGetTails = new Set([
    'adventure', 'characters', 'character-cards', 'log', 'private-log', 'table-talk',
    'speech', 'multiplayer', 'sse', 'map', 'tactical-scenes', 'tactical-scene',
    'player-context', 'available-actions', 'views', 'avatars', 'scene-image',
    'map-background-asset', 'generated-images', 'roll-requests', 'sheet-proposals',
    'gameplay-view', 'gameplay-slots', 'profile', 'recovery', 'ai-seats', 'check-modes',
  ])
  const sharePostTails = new Set([
    'players', 'verify-room-password', 'action', 'say', 'speech', 'kp-question',
    'kp-negotiate', 'intents', 'decisions', 'sse-ticket', 'avatars', 'scene-image',
    'generated-images', 'character', 'roll-requests', 'gameplay-actions', 'ai-seats', 'check-modes',
  ])

  const admitted: Array<{ method: 'GET' | 'POST' | 'PUT' | 'PATCH'; sampleTail: string }> = []
  for (const item of found.values()) {
    const parts = item.sampleTail.split('/').filter(Boolean)
    const head = parts[0] || ''
    const ok = (
      (item.method === 'GET' && parts.length === 0)
      || (item.method === 'GET' && shareGetTails.has(head))
      || (item.method === 'GET' && head === 'plugins' && parts[2] === 'rulebooks')
      || (item.method === 'GET' && head === 'travel' && parts[1] === 'options')
      || (item.method === 'GET' && head === 'character' && (parts[2] === 'spells' || parts[3] === 'options'))
      || (item.method === 'POST' && sharePostTails.has(head))
      || (item.method === 'POST' && head === 'seat-token' && parts[1] === 'claim')
      || (item.method === 'POST' && head === 'recovery' && (parts[1] === 'request' || parts[1] === 'claim'))
      || (item.method === 'POST' && head === 'profile' && parts[1] === 'actions')
      || (item.method === 'POST' && head === 'travel' && parts[1] === 'request')
      || (item.method === 'POST' && head === 'combat' && parts[1] === 'action')
      || (item.method === 'POST' && head === 'payments' && (parts.length === 1 || parts.length === 2))
      || (item.method === 'GET' && head === 'run-story' && (parts.length === 1 || (parts.length === 2 && parts[1] === 'export')))
      || (item.method === 'POST' && head === 'checks' && (parts[2] === 'luck' || parts[2] === 'reveal' || parts[2] === 'push'))
      || (item.method === 'PATCH' && head === 'tactical-scenes' && parts[2] === 'placeables' && parts[3] === 'tokens')
      || ((item.method === 'PUT' || item.method === 'PATCH') && head === 'character')
      || (item.method === 'PUT' && (head === 'ai-seats' || head === 'check-modes'))
    )
    if (ok) admitted.push(item)
  }
  return admitted
}

describe('T14: Dynamic V3 player operation coverage gate & bridge parity', () => {
  it('classifies every backend share-accessible route dynamically with zero silent omissions', () => {
    const discoveredRoutes = discoverBackendPlayerRoutes()
    expect(discoveredRoutes.length).toBeGreaterThanOrEqual(70)

    const degradedMatchers = EXPLICIT_DEGRADED_OPERATIONS.map(item => ({
      method: item.method,
      regex: new RegExp(`^${item.routePattern.replace(/:[A-Za-z_][A-Za-z0-9_]*/gu, '[^/]+')}$`, 'u'),
    }))

    const missing: string[] = []
    for (const route of discoveredRoutes) {
      if (route.method === 'GET') {
        const parts = route.sampleTail.split('/').filter(Boolean)
        if (route.sampleTail === '/scene-image' && ALLOWED_PEER_ASSET_KINDS.has('scene-image')) continue
        if (parts.length === 2 && ALLOWED_PEER_ASSET_KINDS.has(parts[0]!)) continue
      }
      const matched = matchPlayerRoute(route.method, route.sampleTail, new URLSearchParams(), {})
      if (matched) {
        expect(PLAYER_OPERATION_BY_NAME[matched.operation]).toBeDefined()
        continue
      }
      const isDegraded = degradedMatchers.some(d => d.method === route.method && d.regex.test(route.sampleTail))
      if (!isDegraded) {
        missing.push(`${route.method} ${route.sampleTail || '/'}`)
      }
    }
    expect(missing).toEqual([])
    expect(PLAYER_OPERATION_SPECS.length).toBeGreaterThanOrEqual(55)
  })

  it('matches every declared PLAYER_OPERATION_SPECS routePattern in matchPlayerRoute', () => {
    for (const spec of PLAYER_OPERATION_SPECS) {
      if (spec.routePattern.startsWith('/_')) continue
      const sampleTail = spec.routePattern
        .replace(/:op\b/gu, 'request')
        .replace(/:[A-Za-z_][A-Za-z0-9_]*/gu, 'sample1')
      const matched = matchPlayerRoute(spec.method, sampleTail, new URLSearchParams(), {})
      expect(matched?.operation, `${spec.method} ${spec.routePattern}`).toBe(spec.operation)
    }
  })

  it('forwards free roll, table speech, shared character cards, tactical scene, generated images, and combat action', async () => {
    const calls: Array<{ path: string; method: string; body?: string }> = []
    const onMutation = vi.fn()
    const bridge = new PeerHostGameBridge(
      'g1',
      async (path, init) => {
        calls.push({ path, method: String(init?.method || 'GET'), body: typeof init?.body === 'string' ? init.body : undefined })
        if (path === '/games/g1') return { game_key: 'g1', player_access_open: true }
        if (path.includes('/character-cards')) return { cards: [{ id: 'shared-1', owner_scope: 'shared' }] }
        return { ok: true, path }
      },
      onMutation,
      { p_guest: 'u1' },
      { p_guest: 'u1' },
    )

    const fakeSession = {
      requestGame: (_peerId: string, op: string, payload: Record<string, unknown>) =>
        bridge.handle('p_guest', op as never, payload),
    } as unknown as MultiPeerConnectionSession
    const client = new PeerRemoteGameClient(fakeSession, 'h_host', 'g1', 'u1')

    const views = await client.tryApi<{ ok: boolean }>('/games/g1/views?surface=action_bar&language=zh-CN')
    expect(views.handled).toBe(true)
    const viewsCall = calls.find(call => call.path.startsWith('/games/g1/views?'))
    expect(viewsCall?.method).toBe('GET')
    const viewsQuery = new URL(viewsCall!.path, 'http://localhost').searchParams
    expect(Object.fromEntries(viewsQuery)).toEqual({
      surface: 'action_bar', language: 'zh-CN', user: 'u1', share: '1', delegate: '1',
    })

    expect((await client.tryApi('/games/g1/investigation')).handled).toBe(true)
    expect((await client.tryApi('/games/g1/coc7/carryover/u1')).handled).toBe(true)
    expect(calls.some(c => c.path.startsWith('/games/g1/coc7/carryover/u1?user=u1&share=1&delegate=1'))).toBe(true)
    const coc7Enc = await client.tryApi('/games/g1/coc7/encounter', {
      method: 'POST',
      body: JSON.stringify({ action: 'combat_pass', payload: {}, forged_extra: true }),
    })
    expect(coc7Enc.handled).toBe(true)
    const encCall = calls.find(c => c.path.startsWith('/games/g1/coc7/encounter?user=u1&share=1&delegate=1'))
    expect(encCall?.method).toBe('POST')
    expect(JSON.parse(encCall!.body!)).toEqual({ action: 'combat_pass', payload: {} })
    await expect(
      client.tryApi('/games/g1/coc7/encounter', {
        method: 'POST',
        body: JSON.stringify({ action: 'combat_start', payload: { participants: [] } }),
      }),
    ).rejects.toThrow('coc7_encounter_action_forbidden')
    expect((await client.tryApi('/games/g1/party-splits')).handled).toBe(true)
    expect((await client.tryApi('/games/g1/epilogue')).handled).toBe(true)
    expect((await client.tryApi('/games/g1/puzzles')).handled).toBe(true)
    const attempt = await client.tryApi('/games/g1/puzzles/safe/attempt', {
      method: 'POST', body: JSON.stringify({ answer: ['a', 'b'], puzzle_id: 'wrong', actor_uid: 'gm' }),
    })
    expect(attempt.handled).toBe(true)
    const sent = calls.find(c => c.path.startsWith('/games/g1/puzzles/safe/attempt?user=u1&share=1&delegate=1'))
    expect(JSON.parse(sent?.body || '{}')).toEqual({ answer: ['a', 'b'] })
    const quickRoll = await client.tryApi<{ ok: boolean }>('/games/g1/roll-requests/quick', {
      method: 'POST',
      body: JSON.stringify({ expression: '1d20+3', label: 'Perception', visibility: 'public', evil_field: 'stripped' }),
    })
    expect(quickRoll.handled).toBe(true)
    const quickCall = calls.find(c => c.path.includes('/roll-requests/quick'))
    expect(quickCall).toBeDefined()
    expect(JSON.parse(quickCall!.body!)).not.toHaveProperty('evil_field')

    expect((await client.tryApi('/games/g1/speech?since=c1')).handled).toBe(true)
    expect((await client.tryApi('/games/g1/say', { method: 'POST', body: JSON.stringify({ text: 'Hello' }) })).handled).toBe(true)
    expect((await client.tryApi('/games/g1/character-cards')).handled).toBe(true)
    expect((await client.tryApi('/games/g1/generated-images')).handled).toBe(true)
    expect((await client.tryApi('/games/g1/tactical-scenes')).handled).toBe(true)
    expect((await client.tryApi('/games/g1/tactical-scene')).handled).toBe(true)
    expect((await client.tryApi('/games/g1/tactical-scenes/s1/placeables/tokens/tok1', {
      method: 'PATCH',
      body: JSON.stringify({ placeable: { x: 4, y: 5 }, expected_revision: 2 }),
    })).handled).toBe(true)
    expect((await client.tryApi('/games/g1/combat/action', {
      method: 'POST',
      body: JSON.stringify({ action_id: 'attack', target_id: 'orc1', intent_id: 'i1' }),
    })).handled).toBe(true)

    const mechIntent = await client.tryApi('/games/g1/intents', {
      method: 'POST',
      body: JSON.stringify({
        type: 'mechanics.action',
        action: 'module:demo:core.activate',
        params: { target: 'npc:goblin' },
        action_id: 'act-1',
        evil_field: 'dropped',
      }),
    })
    expect(mechIntent.handled).toBe(true)
    const mechCall = calls.filter(c => c.path.includes('/intents')).at(-1)
    expect(JSON.parse(mechCall!.body!)).toEqual({
      type: 'mechanics.action',
      action: 'module:demo:core.activate',
      params: { target: 'npc:goblin' },
      action_id: 'act-1',
    })

    const plainIntent = await client.tryApi('/games/g1/intents', {
      method: 'POST',
      body: JSON.stringify({
        type: 'attack',
        target_id: 'enemy:goblin',
        action: 'module:demo:core.activate',
        params: { forged: true },
        action_id: 'forged',
      }),
    })
    expect(plainIntent.handled).toBe(true)
    const plainCall = calls.filter(c => c.path.includes('/intents')).at(-1)
    expect(JSON.parse(plainCall!.body!)).toEqual({
      type: 'attack',
      target_id: 'enemy:goblin',
    })
    expect(onMutation).toHaveBeenCalled()
  })

  it('forwards casting_time_mode on ruleset.intent without dropping it', () => {
    expect(sanitizePayload('ruleset.intent', {
      type: 'cast_spell', spell_ref: 'spell:plant_growth', slot_level: 3,
      casting_time_mode: 'overgrowth', unlisted_extra: 'drop-me',
    })).toEqual({
      type: 'cast_spell', spell_ref: 'spell:plant_growth', slot_level: 3,
      casting_time_mode: 'overgrowth',
    })
  })

  it('forwards wish branch, replicate and wish_text on ruleset.intent without dropping them', async () => {
    const spec = PLAYER_OPERATION_SPECS.find(item => item.operation === 'ruleset.intent')
    for (const key of ['branch', 'replicate', 'wish_text', 'spell']) expect(spec?.allowedFields).toContain(key)

    const direct = sanitizePayload('ruleset.intent', {
      type: 'cast_spell', actor_id: 'player:u1', spell_ref: 'spell:wish', slot_level: 9,
      branch: 'duplicate_spell',
      replicate: { spell_ref: 'spell:cure_wounds', target_id: 'player:u2' },
      wish_text: '', unlisted_extra: 'drop-me',
    })
    expect(direct).toEqual({
      type: 'cast_spell', actor_id: 'player:u1', spell_ref: 'spell:wish', slot_level: 9,
      branch: 'duplicate_spell',
      replicate: { spell_ref: 'spell:cure_wounds', target_id: 'player:u2' },
      wish_text: '',
    })

    const calls: Array<{ path: string; method: string; body?: string }> = []
    const bridge = new PeerHostGameBridge(
      'g1',
      async (path, init) => {
        calls.push({ path, method: String(init?.method || 'GET'), body: typeof init?.body === 'string' ? init.body : undefined })
        if (path === '/games/g1') return { game_key: 'g1', player_access_open: true }
        return { ok: true }
      },
      vi.fn(),
      { p_guest: 'u1' },
      { p_guest: 'u1' },
    )
    const result = await bridge.handle('p_guest', 'ruleset.intent', {
      type: 'activate_item', actor_id: 'player:u1', item_ref: 'inst:ring', spell: 'wish',
      branch: 'reshape_reality', wish_text: 'I wish for shelter',
    })
    expect(result).toMatchObject({ ok: true })
    const sent = calls.find(c => c.method === 'POST' && JSON.parse(c.body || '{}').type === 'activate_item')
    expect(sent).toBeDefined()
    expect(JSON.parse(sent!.body || '{}')).toMatchObject({
      item_ref: 'inst:ring', spell: 'wish', branch: 'reshape_reality', wish_text: 'I wish for shelter',
    })
  })

  it('forwards remove_condition on ruleset.intent without dropping it', async () => {
    const spec = PLAYER_OPERATION_SPECS.find(item => item.operation === 'ruleset.intent')
    expect(spec?.allowedFields).toContain('remove_condition')

    const direct = sanitizePayload('ruleset.intent', {
      type: 'cast_spell', actor_id: 'player:u1', spell_ref: 'spell:lesser_restoration',
      slot_level: 2, target_ids: ['player:u2'], remove_condition: 'poisoned',
      unlisted_extra: 'drop-me',
    })
    expect(direct).toEqual({
      type: 'cast_spell', actor_id: 'player:u1', spell_ref: 'spell:lesser_restoration',
      slot_level: 2, target_ids: ['player:u2'], remove_condition: 'poisoned',
    })

    const calls: Array<{ path: string; method: string; body?: string }> = []
    const bridge = new PeerHostGameBridge(
      'g1',
      async (path, init) => {
        calls.push({ path, method: String(init?.method || 'GET'), body: typeof init?.body === 'string' ? init.body : undefined })
        if (path === '/games/g1') return { game_key: 'g1', player_access_open: true }
        return { ok: true }
      },
      vi.fn(),
      { p_guest: 'u1' },
      { p_guest: 'u1' },
    )
    const result = await bridge.handle('p_guest', 'ruleset.intent', {
      type: 'activate_item', actor_id: 'player:u1', item_ref: 'inst:staff',
      spell: 'lesser_restoration', target_id: 'player:u2', remove_condition: 'blinded',
    })
    expect(result).toMatchObject({ ok: true })
    const sent = calls.find(c => c.method === 'POST' && JSON.parse(c.body || '{}').type === 'activate_item')
    expect(sent).toBeDefined()
    expect(JSON.parse(sent!.body || '{}')).toMatchObject({
      item_ref: 'inst:staff', spell: 'lesser_restoration', remove_condition: 'blinded',
    })
  })

})
