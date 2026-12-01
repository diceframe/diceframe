export type ChoiceTransition = { to: string; choice_id?: string; choice_label?: string }
export type ChoiceNode = { id: string; name?: string; choice_mode?: string; transitions?: ChoiceTransition[] }
export type PendingChoice = { proposalId: string; node: ChoiceNode; reason: string; evidenceRounds: number[] }

type Projection = {
  nodes?: ChoiceNode[]
  progress?: {
    active_nodes?: string[]
    completion_suggestions?: Array<{ proposal_id: string; node_id: string; reason: string; evidence_rounds?: number[] }>
  }
}

export function isChoiceNode(node: ChoiceNode): boolean {
  return node.choice_mode === 'exclusive' && Boolean(node.transitions?.some(transition => transition.choice_id))
}

/**
 * The route a person still owes: a completion proposal waiting on an active
 * choice node. The engine never picks between open branches, so the table has
 * to, and the place people look is the story rather than the adventure panel.
 */
export function pendingAdventureChoice(projection: Projection | null | undefined): PendingChoice | null {
  const active = new Set((projection?.progress?.active_nodes || []).filter((id): id is string => typeof id === 'string'))
  const nodes = projection?.nodes || []
  for (const suggestion of projection?.progress?.completion_suggestions || []) {
    const node = nodes.find(item => item.id === suggestion.node_id)
    if (node && active.has(suggestion.node_id) && isChoiceNode(node)) {
      return { proposalId: suggestion.proposal_id, node, reason: suggestion.reason, evidenceRounds: suggestion.evidence_rounds || [] }
    }
  }
  return null
}
