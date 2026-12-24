import type { ActionRecoveryIdentity } from '@/features/play/recovery/useActionRecovery'

export function composerIdentityKey(identity: ActionRecoveryIdentity): string {
  return `${identity.gameKey}\u0000${identity.runId}\u0000${identity.actorId}\u0000${identity.round}`
}

// Unsubmitted drafts are isolated per game + run + actor. Round is left out so
// typed text survives turn changes, but switching seats never inherits another
// actor's draft.
export function composerDraftKey(identity: ActionRecoveryIdentity): string {
  if (!identity.gameKey) return ''
  return `df_v3_action_draft_${encodeURIComponent(identity.gameKey)}:${encodeURIComponent(identity.runId)}:${encodeURIComponent(identity.actorId)}`
}
