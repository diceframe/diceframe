import type { Component } from 'vue'
import type { RuleSummary } from '@/api/types'
import { BATTLEMAP_BACKDROPS } from '@/features/tactical-scene/battlemapBackdrops'

/**
 * Generic ruleset UI capability registry.
 *
 * Ruleset modules register their play UI pieces here once at startup; generic
 * play pages look entries up by server-declared ruleset identifiers (rule id
 * and/or `ruleset_runtime.id`) instead of importing ruleset modules directly.
 */
export interface RulesetPlayToolAction {
  /** Command id dispatched to the mounted playEncounterDock (e.g. 'open_combat', 'open_chase'). */
  id: string
  /** i18n key for the menu item label. */
  labelKey: string
  /** Optional icon component rendered inside PlayComposerToolsMenu. */
  icon?: Component
  /** Restrict item to GM in a writable, non-locked session. */
  gmOnly?: boolean
}

export interface RulesetUiRegistration {
  /** Rule ids and runtime ids owned by this registration. */
  ids: readonly string[]
  combatStage?: Component
  decisionBanner?: Component
  /** Encounter preparation panel shown when combat is not active (play drawer). */
  encounterPrep?: Component
  /** Out-of-combat field actions panel (play drawer). */
  fieldPanel?: Component
  /** Authoritative ruleset character builder workspace. */
  authoritativeBuilder?: Component
  /** Optional play sidebar status panel (e.g. sanity/madness/carryover). */
  sidebarStatusPanel?: Component
  /** Optional play-stage live encounter dock (rendered above PlayComposer). */
  playEncounterDock?: Component
  /** Optional ruleset-specific quick actions surfaced in PlayComposerToolsMenu. */
  playToolsActions?: readonly RulesetPlayToolAction[]
  /** Optional read-only ruleset mechanics card used inside the generic actor dossier. */
  actorDossierPanel?: Component
  /** Optional default battlemap resolver for a rule id. */
  defaultBattlemap?: (ruleId?: string) => string
}

const registrations = new Map<string, RulesetUiRegistration>()
const registrationOrder: RulesetUiRegistration[] = []

function normalizeId(id: unknown): string {
  return typeof id === 'string' ? id.trim() : ''
}

export function registerRulesetUi(registration: RulesetUiRegistration): void {
  const ids = registration.ids.map(normalizeId).filter(Boolean)
  if (!ids.length) return
  if (!registrationOrder.includes(registration)) registrationOrder.push(registration)
  for (const id of ids) registrations.set(id, registration)
}

/** Merge candidate server ids (runtime id first, then rule id) and resolve one registration. */
export function resolveRulesetUi(
  ...ids: Array<string | null | undefined>
): RulesetUiRegistration | null {
  for (const raw of ids) {
    const id = normalizeId(raw)
    if (!id) continue
    const hit = registrations.get(id)
    if (hit) return hit
  }
  return null
}

/**
 * Resolve the default board backdrop for a rule.
 *
 * A registration matching the rule/runtime id takes priority; otherwise the
 * first registered default resolver supplies the ruleset-agnostic genre
 * fallback (matching the historical `defaultBattlemapForRule` behaviour), and
 * finally the fantasy backdrop is used when nothing is registered.
 */
export function resolveDefaultBattlemap(
  ruleId?: string,
  rulesetId?: string,
): string {
  const matched = resolveRulesetUi(rulesetId, ruleId)
  if (matched?.defaultBattlemap) return matched.defaultBattlemap(ruleId)
  for (const entry of registrationOrder) {
    if (entry.defaultBattlemap) return entry.defaultBattlemap(ruleId)
  }
  return BATTLEMAP_BACKDROPS.fantasy
}

/**
 * Resolve the authoritative builder component for a rule entry from `/api/rules`,
 * using its server-declared `ruleset_runtime.id` first and the rule id second.
 */
export function resolveRulesetBuilderForRule(
  ruleId: string,
  rules: readonly RuleSummary[],
): Component | null {
  const rule = rules.find(entry => entry.rule_id === ruleId)
  return resolveRulesetUi(String(rule?.ruleset_runtime?.id || ''), ruleId)?.authoritativeBuilder || null
}

/** Test helper: clear all registrations. */
export function resetRulesetUiRegistry(): void {
  registrations.clear()
  registrationOrder.length = 0
}
