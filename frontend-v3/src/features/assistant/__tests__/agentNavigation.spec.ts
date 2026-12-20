import { describe, expect, it, vi } from 'vitest'
import {
  AGENT_DOMAIN_REFRESH_EVENT,
  dispatchAgentDomainRefresh,
  isApprovalExpired,
  isMutatingTool,
  normalizeApproval,
  safeAgentNavigation,
  toRouterLocation,
} from '../agentNavigation'

describe('agentNavigation and approval normalization', () => {
  it('preserves whitelisted query params and rejects unsafe routes or non-whitelisted keys', () => {
    const nav = safeAgentNavigation({
      route: '/settings',
      query: { section: 'models', game: 'g1', world: 'w1', intent: 'edit' },
    })
    expect(nav).toEqual({
      route: 'settings',
      query: { section: 'models', game: 'g1', world: 'w1', intent: 'edit' },
    })
    expect(toRouterLocation(nav!)).toEqual({
      path: '/settings',
      query: { section: 'models', game: 'g1', world: 'w1', intent: 'edit' },
    })

    // Non-whitelisted or secret query keys fail closed
    expect(safeAgentNavigation({ route: 'settings', query: { access_token: 'abc' } })).toBeNull()
    expect(safeAgentNavigation({ route: 'javascript:alert(1)' })).toBeNull()
    expect(safeAgentNavigation({ route: 'settings', url: 'https://evil.example' })).toBeNull()
  })

  it('normalizes approval expiry and respects resumable vs recovery_required', () => {
    const now = 2_000_000_000_000
    const expired = normalizeApproval({
      approval_id: 'ap1',
      plan_digest: 'dg1',
      tool: 'update_world',
      expires_at: 1_900_000_000, // seconds in the past
    }, now)
    expect(expired?.expired).toBe(true)

    const resumable = normalizeApproval({
      approval_id: 'ap2',
      plan_digest: 'dg2',
      tool: 'batch_update',
      resumable: true,
      expires_at: 1_900_000_000,
    }, now)
    expect(resumable?.expired).toBeUndefined()
    expect(isApprovalExpired(resumable!, now)).toBe(false)

    const recovery = normalizeApproval({
      approval_id: 'ap3',
      plan_digest: 'dg3',
      tool: 'batch_update',
      resumable: true,
      recovery_required: true,
    }, now)
    expect(recovery?.expired).toBe(true)
  })

  it('dispatches global domain refresh custom event for mutating tools', () => {
    expect(isMutatingTool('list_worlds')).toBe(false)
    expect(isMutatingTool('navigate')).toBe(false)
    expect(isMutatingTool('update_character')).toBe(true)

    const spy = vi.fn()
    window.addEventListener(AGENT_DOMAIN_REFRESH_EVENT, spy)
    dispatchAgentDomainRefresh({ tool: 'update_character', domains: ['characters'] })
    window.removeEventListener(AGENT_DOMAIN_REFRESH_EVENT, spy)

    expect(spy).toHaveBeenCalledTimes(1)
    const ev = spy.mock.calls[0][0] as CustomEvent
    expect(ev.detail.tool).toBe('update_character')
    expect(ev.detail.domains).toEqual(['characters'])
  })
})
