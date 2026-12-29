/**
 * Grant record model — the shared vocabulary for inline `grants` arrays on
 * origin/career entries (see rt-grant-schema.md). Pure types + helpers, no
 * draft access, so CharacterGrants.vue and GrantResolutionPanel.vue agree.
 */

/** A grant record as authored in the rule template (see rt-grant-schema.md). */
export interface Grant {
  type: string
  params: Record<string, unknown>
  source: string
  label?: string
  options?: Grant[] // choice-of-n only (tolerated; canonical is params.options)
}

/** A grant tied to the origin entry that issues it. */
export interface GrantItem extends Grant {
  id: string // `${row}:${entryName}:${index}`
  row: string // home_worlds | birthrights | lure_of_the_void | trials_and_travails | motivations
  entry: string // the picked tile name
}

export type ResolutionKind = 'choice' | 'descriptor' | 'levelup' | 'points'

export interface Resolution {
  grant: GrantItem // the grant being resolved
  kind: ResolutionKind
  option?: Grant // chosen option (choice kind)
  family?: string
  governing?: string
  training?: string
  specialty?: string
  delta?: number
  skill?: string
}

/** choice-of-n options live in params.options (blueprint §3); tolerate top-level too. */
export const grantOptions = (g: Grant): Grant[] =>
  Array.isArray((g.params as Record<string, unknown> | undefined)?.options)
    ? ((g.params as Record<string, unknown>).options as Grant[])
    : (g.options ?? [])

export const optionLabel = (opt: Grant): string => {
  const { type, params } = opt
  switch (type) {
    case 'skill-descriptor':
      return `Add ${String((params as any).family ?? '')} specialty`
    case 'skill-level-up':
      return `Increase a ${String((params as any).family ?? '')} skill`
    case 'talent':
      return `Gain Talent: ${String((params as any).name ?? '')}`
    case 'trait':
      return `Gain Trait: ${String((params as any).name ?? '')}`
    default:
      return opt.label ?? `${type}`
  }
}

export const grantTitle = (g: GrantItem) => g.label ?? g.type
export const grantSource = (g: GrantItem) => (g.source ? `— ${g.source}` : '')
