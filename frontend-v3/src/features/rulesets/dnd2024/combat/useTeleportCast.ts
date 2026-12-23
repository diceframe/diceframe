import { computed, reactive, ref } from 'vue'
import { gridCellKey, type GridCell } from './battleView'
import { castRangeScope } from './spellPayload'
import type { RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'

/** One chosen teleport companion; a grid cast also needs its landing cell. */
export interface TeleportPassenger {
  actorId: string
  cell: GridCell | null
}

/** Read-side source: turns accept both `ref` and `computed`. */
type Source<T> = { readonly value: T }

export interface TeleportCastOptions {
  spell: Source<RulesetCombatSpell | null | undefined>
  grid: Source<boolean>
  rangeBase: Source<number>
  /** Borrowed cast origin (Gaze of Two Minds); empty = the caster's own scope. */
  originActorId?: Source<string>
}

/**
 * Form state for one placement spell card (teleport / summon / construct; S0-MV S3-FE).
 *
 * A placement cast takes several clicks (destination, companions, each
 * companion's landing cell). Between any two of them a poll, a peer push or a
 * mode flip may replace the spell row. The state machine therefore keeps raw
 * selections and exposes sanitized read values (`usableCell`,
 * `usablePassengers`, `armed`) computed against the current server row:
 * payload, preview, board markers and the confirm gate only read those, so a
 * selection invalidated by a refresh can never be sent even before a watcher
 * gets to run.
 *
 * The stage still calls `reset()` on card/mode/board flips; `reset` only
 * clears the raw selections. The server stays the single judge of range,
 * occupancy and passenger acceptance; `pick` only consumes the click and gates
 * the destination by the projected `range_scope.cells`.
 */
export function useTeleportCast(options: TeleportCastOptions) {
  const isTeleport = computed(() => options.spell.value?.mode === 'teleport')
  const isSummon = computed(() => options.spell.value?.mode === 'summon')
  const isConstruct = computed(() => options.spell.value?.mode === 'construct')
  const armedState = ref<'caster' | string>('caster')
  const cell = ref<GridCell | null>(null)
  const distance = ref<number | string>('')
  const passengers = ref<TeleportPassenger[]>([])

  const rangeCells = computed<Set<string> | null>(() => {
    const spell = options.spell.value
    if (!spell) return null
    // The landing scope follows a borrowed cast origin just like an area card:
    // the row's own scope is measured from the caster, not the linked creature.
    const scope = castRangeScope(spell, options.originActorId?.value || '')
    if (!scope || scope.kind !== 'cells' || !Array.isArray(scope.cells)) return null
    if (!scope.cells.every(key => typeof key === 'string')) return null
    return new Set(scope.cells.map(String))
  })
  const candidates = computed<string[]>(() => {
    const declared = options.spell.value?.teleport_companions
    return Array.isArray(declared)
      ? declared.filter((id): id is string => typeof id === 'string' && id.length > 0)
      : []
  })
  const maxPassengers = computed(() => (
    Math.max(0, Number(options.spell.value?.companions?.max ?? 0) || 0)
  ))
  const usablePassengers = computed<TeleportPassenger[]>(() => {
    const allowed = new Set(candidates.value)
    const maximum = maxPassengers.value
    const seen = new Set<string>()
    const out: TeleportPassenger[] = []
    for (const item of passengers.value) {
      if (!item?.actorId || seen.has(item.actorId) || !allowed.has(item.actorId)) continue
      if (out.length >= maximum) break
      seen.add(item.actorId)
      out.push(item)
    }
    return out
  })
  const usableCell = computed<GridCell | null>(() => {
    const current = cell.value
    if (!current) return null
    const allowed = rangeCells.value
    if (allowed === null) return current
    return allowed.has(gridCellKey(current.x, current.y)) ? current : null
  })
  const armed = computed<'caster' | string>(() => {
    const current = armedState.value
    if (current === 'caster') return 'caster'
    return usablePassengers.value.some(item => item.actorId === current) ? current : 'caster'
  })
  const valid = computed(() => {
    if (!isTeleport.value && !isSummon.value && !isConstruct.value) return false
    if (options.grid.value) {
      return usableCell.value !== null
        && usablePassengers.value.every(item => item.cell !== null)
    }
    const value = Number(distance.value)
    return Number.isInteger(value) && value !== 0
      && Math.abs(value) <= Math.max(0, Number(options.rangeBase.value) || 0)
  })

  function pick(target: GridCell): boolean {
    if ((!isTeleport.value && !isSummon.value && !isConstruct.value) || !options.grid.value) return false
    const key = gridCellKey(target.x, target.y)
    if (armed.value === 'caster') {
      const allowed = rangeCells.value
      if (allowed !== null && !allowed.has(key)) return true
      cell.value = { x: target.x, y: target.y }
      armedState.value = 'caster'
      return true
    }
    const targetId = armed.value
    let matched = false
    passengers.value = passengers.value.map(item => {
      if (item.actorId !== targetId) return item
      matched = true
      return { ...item, cell: { x: target.x, y: target.y } }
    })
    if (matched) armedState.value = 'caster'
    return true
  }

  function setDistance(value: number | string): void {
    distance.value = value
  }
  function armCaster(): void {
    armedState.value = 'caster'
  }
  function armPassenger(actorId: string): void {
    if (!options.grid.value) return
    if (usablePassengers.value.some(item => item.actorId === actorId)) {
      armedState.value = actorId
    }
  }
  function addPassenger(actorId: string): void {
    const base = usablePassengers.value
    if (!candidates.value.includes(actorId)) return
    if (base.some(item => item.actorId === actorId)) return
    if (base.length >= maxPassengers.value) return
    passengers.value = [...base, { actorId, cell: null }]
  }
  function removePassenger(actorId: string): void {
    passengers.value = passengers.value.filter(item => item.actorId !== actorId)
    if (armedState.value === actorId) armedState.value = 'caster'
  }
  function clearCell(): void {
    cell.value = null
    armedState.value = 'caster'
  }
  function reset(): void {
    armedState.value = 'caster'
    cell.value = null
    distance.value = ''
    passengers.value = []
  }

  // Same shape as `useGridCombat` (reactive object of refs): the card reads
  // `teleport.usableCell` directly in script and template without `.value`.
  return reactive({
    isTeleport,
    isSummon,
    isConstruct,
    armed,
    cell,
    distance,
    passengers,
    rangeCells,
    candidates,
    maxPassengers,
    usablePassengers,
    usableCell,
    valid,
    pick,
    setDistance,
    armCaster,
    armPassenger,
    addPassenger,
    removePassenger,
    clearCell,
    reset,
  })
}

export type TeleportCast = ReturnType<typeof useTeleportCast>
