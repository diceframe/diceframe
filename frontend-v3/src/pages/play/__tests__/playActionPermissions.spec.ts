import { describe, expect, it } from 'vitest'
import {
  canDecideLuckCheck,
  canResolveManualRoll,
  economyProposalActions,
  isPayerConfirmedProposal,
  manualRollTargetFor,
  pushDecisionPermissions,
} from '../playActionPermissions'

describe('play action permissions', () => {
  it('only lets the payer or the correct keeper act on an economy proposal', () => {
    const proposal = { status: 'pending', payer_uid: 'p1', approval_policy: 'payer' }
    expect(economyProposalActions(proposal, 'p2', 'gm')).toEqual({ approve: false, reject: false, actionable: false })
    expect(economyProposalActions(proposal, 'p1', 'gm')).toEqual({ approve: true, reject: true, actionable: true })
    expect(economyProposalActions(proposal, 'gm', 'gm')).toEqual({ approve: false, reject: true, actionable: true })

    const gmProposal = { status: 'pending', payer_uid: 'p1', approval_policy: 'gm' }
    expect(economyProposalActions(gmProposal, 'p1', 'gm')).toEqual({ approve: false, reject: false, actionable: false })
    expect(economyProposalActions(gmProposal, 'gm', 'gm')).toEqual({ approve: true, reject: true, actionable: true })
    expect(economyProposalActions(gmProposal, 'owner_login', 'other_gm', true)).toEqual({ approve: true, reject: true, actionable: true })
    expect(economyProposalActions(proposal, 'owner_login', 'other_gm', true)).toEqual({ approve: false, reject: true, actionable: true })

    const systemProposal = { status: 'pending', payer_uid: 'p1', approval_policy: 'system' }
    expect(economyProposalActions(systemProposal, 'gm', 'gm').actionable).toBe(false)

    expect(isPayerConfirmedProposal(proposal)).toBe(true)
    expect(isPayerConfirmedProposal(gmProposal)).toBe(false)
    expect(isPayerConfirmedProposal(systemProposal)).toBe(false)
  })

  it('gates luck decisions to the check owner or the GM', () => {
    const check = { actor_uid: 'p1' }
    expect(canDecideLuckCheck(check, 'p1', false)).toBe(true)
    expect(canDecideLuckCheck(check, 'p2', false)).toBe(false)
    expect(canDecideLuckCheck(check, 'gm', true)).toBe(true)
    expect(canDecideLuckCheck({}, 'p2', false)).toBe(true)
  })

  it('splits push actions between the seat owner and the keeper', () => {
    const pending = { actor_uid: 'p1', push: { status: 'pending' } }
    expect(pushDecisionPermissions(pending, 'p1', false)).toMatchObject({
      canRequest: true, canDecline: true, canOffer: false, actionable: true,
    })
    expect(pushDecisionPermissions(pending, 'p2', false).actionable).toBe(false)

    const requested = { actor_uid: 'p1', push: { status: 'requested' } }
    expect(pushDecisionPermissions(requested, 'p1', false)).toMatchObject({
      canRequest: false, canConfirm: false, canDecline: true,
    })
    expect(pushDecisionPermissions(requested, 'gm', true)).toMatchObject({
      canOffer: true, canReject: true, canDraft: true, canConfirm: false,
    })

    expect(pushDecisionPermissions(pending, 'p1', true)).toMatchObject({ canSelf: true, actionable: true })
    expect(pushDecisionPermissions(pending, 'p1', true, false)).toMatchObject({ canSelf: false })
    expect(pushDecisionPermissions(pending, 'gm', true).canSelf).toBe(false)

    const offered = { actor_uid: 'p1', push: { status: 'offered' } }
    expect(pushDecisionPermissions(offered, 'p1', false)).toMatchObject({
      canConfirm: true, canDecline: true, canOffer: false,
    })
    expect(pushDecisionPermissions(offered, 'gm', true)).toMatchObject({
      canOffer: true, canReject: true, canConfirm: false,
    })
  })

  it('only allows manual roll requests for a target seat or the GM', () => {
    const request = { target_uids: ['p1', 'p2'], results: {} }
    expect(manualRollTargetFor(request, 'p1', false)).toBe('p1')
    expect(manualRollTargetFor(request, 'p2', false)).toBe('p2')
    expect(manualRollTargetFor(request, 'p3', false)).toBe('')
    expect(canResolveManualRoll(request, 'p3', false)).toBe(false)
    expect(manualRollTargetFor(request, 'gm', true)).toBe('p1')
    const payerDone = { target_uids: ['p1', 'p2'], results: { p1: { total: 10 } } }
    expect(manualRollTargetFor(payerDone, 'p1', false)).toBe('')
    expect(manualRollTargetFor(payerDone, 'gm', true)).toBe('p2')
  })
})
