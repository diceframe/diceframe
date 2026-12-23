/** Client-generated unique id attached to authoritative ruleset intents. */
export function intentId(): string {
  return globalThis.crypto?.randomUUID?.() || `intent-${Date.now()}-${Math.random().toString(16).slice(2)}`
}
