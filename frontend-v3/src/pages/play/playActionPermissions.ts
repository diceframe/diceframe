export interface EconomyProposalActions {
  approve: boolean
  reject: boolean
  actionable: boolean
}

export function isPayerConfirmedProposal(proposal: Record<string, unknown>): boolean {
  const policy = String(proposal.approval_policy || 'payer')
  return policy !== 'gm' && policy !== 'system' && policy !== 'payer_or_gm_legacy'
}

export function economyProposalActions(
  proposal: Record<string, unknown>,
  actorId: string,
  gmUid: string,
  isGmOverride?: boolean,
): EconomyProposalActions {
  const none = { approve: false, reject: false, actionable: false }
  if (String(proposal.status || 'pending') !== 'pending') return none
  const isGm = Boolean(isGmOverride) || (Boolean(actorId) && Boolean(gmUid) && actorId === gmUid)
  if (!actorId && !isGm) return none
  const payer = String(proposal.payer_uid || proposal.uid || '')
  const policy = String(proposal.approval_policy || 'payer')
  const isPayer = Boolean(actorId) && Boolean(payer) && actorId === payer
  if (policy === 'system') return none
  if (policy === 'gm') {
    return { approve: isGm, reject: isGm, actionable: isGm }
  }
  if (policy === 'payer_or_gm_legacy') {
    const allowed = isPayer || isGm
    return { approve: allowed, reject: allowed, actionable: allowed }
  }
  return { approve: isPayer, reject: isPayer || isGm, actionable: isPayer || isGm }
}

export interface PushDecisionPermissions {
  owner: boolean
  keeper: boolean
  canRequest: boolean
  canOffer: boolean
  canReject: boolean
  canConfirm: boolean
  canDecline: boolean
  canDraft: boolean
  canSelf: boolean
  actionable: boolean
}

export function pushDecisionPermissions(
  check: Record<string, unknown>,
  actorId: string,
  isGm: boolean,
  quickConfirm = true,
): PushDecisionPermissions {
  const rawPush = (check.push && typeof check.push === 'object' ? check.push : {}) as Record<string, unknown>
  const status = String(rawPush.status || 'pending')
  const ownerUid = String(check.actor_uid || '')
  const owner = Boolean(actorId) && Boolean(ownerUid) && actorId === ownerUid
  const keeper = Boolean(isGm)
  const open = ['pending', 'requested', 'offered'].includes(status)
  const canRequest = open && status === 'pending' && owner
  const canOffer = open && ['requested', 'offered'].includes(status) && keeper
  const canReject = canOffer
  const canConfirm = open && status === 'offered' && owner
  const canDecline = open && owner
  const canDraft = owner && status === 'pending' || keeper && ['requested', 'offered'].includes(status)
  const canSelf = open && status === 'pending' && owner && keeper && quickConfirm
  return {
    owner,
    keeper,
    canRequest,
    canOffer,
    canReject,
    canConfirm,
    canDecline,
    canDraft,
    canSelf,
    actionable: canRequest || canOffer || canReject || canConfirm || canDecline || canSelf,
  }
}

export function canDecideLuckCheck(
  check: Record<string, unknown>,
  actorId: string,
  isGm: boolean,
): boolean {
  if (isGm) return true
  const ownerUid = String(check.actor_uid || '')
  if (!ownerUid) return true
  return Boolean(actorId) && actorId === ownerUid
}

export interface ManualRollRequestView {
  target_uids?: string[]
  results?: Record<string, unknown>
}

export function manualRollTargetFor(
  request: ManualRollRequestView,
  actorId: string,
  isGm: boolean,
): string {
  const targets = Array.isArray(request.target_uids) ? request.target_uids.map(String) : []
  const results = request.results || {}
  if (actorId && targets.includes(actorId) && !results[actorId]) return actorId
  if (isGm) return targets.find(uid => !results[uid]) || targets.find(uid => !actorId || uid === actorId) || ''
  return ''
}

export function canResolveManualRoll(
  request: ManualRollRequestView,
  actorId: string,
  isGm: boolean,
): boolean {
  return Boolean(manualRollTargetFor(request, actorId, isGm))
}
