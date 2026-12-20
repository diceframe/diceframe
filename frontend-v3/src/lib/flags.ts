/**
 * Minimal runtime feature flag infrastructure for frontend-v3.
 *
 * Resolution order: localStorage override -> VITE_FLAG_* env -> default (false).
 * Overrides live in a single JSON object under FLAG_STORAGE_KEY so a local
 * developer (or an E2E test) can flip a flag without rebuilding.
 */

export const FLAG_STORAGE_KEY = 'df_v3_flags'
const ENV_PREFIX = 'VITE_FLAG_'
const TRUE_VALUES = new Set(['1', 'true', 'yes'])
const FALSE_VALUES = new Set(['0', 'false', 'no'])

function readOverrides(): Record<string, boolean> {
  try {
    const raw = localStorage.getItem(FLAG_STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as unknown
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {}
    const out: Record<string, boolean> = {}
    for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
      if (typeof value === 'boolean') out[key] = value
    }
    return out
  } catch {
    return {}
  }
}

function writeOverrides(overrides: Record<string, boolean>): void {
  try {
    if (Object.keys(overrides).length === 0) localStorage.removeItem(FLAG_STORAGE_KEY)
    else localStorage.setItem(FLAG_STORAGE_KEY, JSON.stringify(overrides))
  } catch {
    /* quota / privacy mode: ignore */
  }
}

export function flagEnvName(name: string): string {
  const normalized = name.replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '').toUpperCase()
  return `${ENV_PREFIX}${normalized}`
}

function readEnvFlag(name: string): boolean | undefined {
  try {
    const raw: unknown = import.meta.env[flagEnvName(name)]
    if (raw === undefined || raw === null) return undefined
    if (typeof raw === 'boolean') return raw
    const text = String(raw).trim().toLowerCase()
    if (TRUE_VALUES.has(text)) return true
    if (FALSE_VALUES.has(text)) return false
    return undefined
  } catch {
    return undefined
  }
}

export function isFlagEnabled(name: string): boolean {
  const overrides = readOverrides()
  if (Object.prototype.hasOwnProperty.call(overrides, name)) return overrides[name]
  return readEnvFlag(name) === true
}

export function setFlagOverride(name: string, value: boolean | null): void {
  const overrides = readOverrides()
  if (value === null) delete overrides[name]
  else overrides[name] = value
  writeOverrides(overrides)
}

export function resetFlagOverrides(): void {
  try {
    localStorage.removeItem(FLAG_STORAGE_KEY)
  } catch {
    /* ignore */
  }
}

export function getFlagOverrides(): Record<string, boolean> {
  return readOverrides()
}
