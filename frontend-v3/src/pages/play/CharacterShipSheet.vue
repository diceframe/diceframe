<script setup lang="ts">
import { computed } from 'vue'
import {
  Shield,
  BookOpen,
  ChevronDown,
  Pencil,
  Plus,
} from 'lucide-vue-next'
import { useAppLocale } from '@/lib/i18n'
import type { GameDetail } from '@/api/types'

const props = defineProps<{
  /** The active player seat (used to look up ship data on the character sheet). */
  player?: { user_id?: string; character_sheet?: Record<string, unknown> } | null
  /** The game detail — ship data may live on the game via its index signature. */
  game?: GameDetail | null
  /** Whether to show the edit/add ship button. */
  editable?: boolean
}>()
const emit = defineEmits<{
  edit: []
  add: []
}>()

const { t } = useAppLocale()

/** Resolve ship data from the most likely sources. */
const ship = computed(() => {
  // 1. Game-level ship field (GameDetail has [key: string]: unknown)
  const gameShip = props.game?.ship as Record<string, unknown> | undefined
  if (gameShip && Object.keys(gameShip).length) return gameShip
  // 2. Character-sheet nested ship field
  const sheetShip = props.player?.character_sheet?.ship as
    | Record<string, unknown>
    | undefined
  if (sheetShip && Object.keys(sheetShip).length) return sheetShip
  // 3. Character-sheet index signature with common ship keys
  const sheet = props.player?.character_sheet as Record<string, unknown> | undefined
  if (sheet && (sheet.hull || sheet.shields || sheet.name)) return sheet
  return null
})

const hasShip = computed(() => ship.value !== null)

const shipName = computed(() =>
  String(ship.value?.name ?? ship.value?.class ?? t('shipUnnamed')),
)
const shipClass = computed(() => String(ship.value?.class ?? ''))
const shipHull = computed(() => ship.value?.hull ?? '—')
const shipShields = computed(() => ship.value?.shields ?? '—')
const shipSpeed = computed(() => ship.value?.speed ?? '—')
const shipArmour = computed(() => ship.value?.armour ?? '—')
const shipMan = computed(() => ship.value?.manoeuvrability ?? '—')
const shipDet = computed(() => ship.value?.detection ?? '—')
const shipCrew = computed(() => ship.value?.crew_percent ?? '—')
const shipMorale = computed(() => ship.value?.morale ?? '—')
const shipHullTotal = computed(() => ship.value?.hull_integrity_total ?? '—')
const shipHullCurrent = computed(() => ship.value?.hull_integrity_current ?? '—')
const shipHullTotalNum = computed(() => Number(ship.value?.hull_integrity_total) || 0)
const shipHullCurrentNum = computed(() => Number(ship.value?.hull_integrity_current) || 0)
const shipSpaceAvail = computed(() => ship.value?.space_available ?? '—')
const shipPowerAvail = computed(() => ship.value?.power_available ?? '—')
const shipSpaceUsed = computed(() => ship.value?.space_used ?? '—')
const shipPowerUsed = computed(() => ship.value?.power_used ?? '—')
const shipSupplemental = computed(() => String(ship.value?.supplemental_components ?? ''))
const shipComplications = computed(() => String(ship.value?.complications_past_history ?? ''))

const weaponCapacity = computed(() => {
  const raw = ship.value?.weapon_capacity as Record<string, unknown> | undefined
  if (!raw) return []
  return Object.entries(raw).map(([arc, cap]) => ({
    arc,
    current: (cap as Record<string, unknown>)?.current,
    maximum: (cap as Record<string, unknown>)?.maximum,
  }))
})

const shipWeapons = computed(() => {
  const raw = ship.value?.weapons as Array<Record<string, unknown>> | undefined
  return raw ?? []
})

</script>

<template>
  <!-- Ship sheet section (RT Core Rulebook p.400) -->
  <section
    v-if="hasShip"
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 overflow-hidden"
  >
    <button
      type="button"
      class="w-full h-9 px-3 flex items-center justify-between text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer"
      @click="editable ? emit('edit') : () => {}"
    >
      <span class="inline-flex items-center gap-2">
        <Shield class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('ship') }}</span>
      </span>
      <span class="inline-flex items-center gap-1.5 text-[var(--text-muted)]">
        <span class="px-1.5 rounded-full bg-[var(--bg-surface-3)] text-[10.5px] tabular-nums">
          {{ shipName }}
        </span>
        <Pencil v-if="editable" class="h-3.5 w-3.5" />
        <ChevronDown class="h-3.5 w-3.5 transition-transform" />
      </span>
    </button>

    <div class="px-3 pb-2.5 pt-1.5 border-t border-[var(--border-subtle)] space-y-2">
      <!-- Ship header: name + class -->
      <div class="flex items-start justify-between gap-2 mb-1">
        <h4 class="text-xs font-semibold text-[var(--text-primary)] truncate">
          {{ shipName }}
        </h4>
        <span v-if="shipClass" class="text-[10px] text-[var(--text-muted)] truncate">
          {{ shipClass }}
        </span>
      </div>

      <!-- Core stats grid -->
      <div class="grid grid-cols-2 gap-1.5 text-[10px]">
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipHull') }}</span>
          <span class="text-[var(--text-primary)] font-mono">{{ shipHull }}</span>
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipShields') }}</span>
          <span class="text-[var(--text-primary)] font-mono">{{ shipShields }}</span>
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipSpeed') }}</span>
          <span class="text-[var(--text-primary)] font-mono">{{ shipSpeed }}</span>
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipArmour') }}</span>
          <span class="text-[var(--text-primary)] font-mono">{{ shipArmour }}</span>
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipManoeuvrability') }}</span>
          <span class="text-[var(--text-primary)] font-mono">{{ shipMan }}</span>
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipDetection') }}</span>
          <span class="text-[var(--text-primary)] font-mono">{{ shipDet }}</span>
        </div>
      </div>

      <!-- Hull Integrity -->
      <div class="border-t border-[var(--border-subtle)]/50 pt-1.5 space-y-1">
        <div class="flex items-center justify-between text-[10px]">
          <span class="text-[var(--text-muted)]">{{ t('shipHullIntegrity') }}</span>
          <span class="text-[var(--text-primary)] font-mono tabular-nums">
            {{ shipHullCurrent }} / {{ shipHullTotal }}
          </span>
        </div>
        <div class="h-1.5 rounded-full bg-[var(--bg-canvas)] overflow-hidden">
          <div
            class="h-full rounded-full"
            :class="
              shipHullCurrentNum <= shipHullTotalNum * 0.25
                ? 'bg-[var(--danger)]'
                : shipHullCurrentNum <= shipHullTotalNum * 0.5
                ? 'bg-[var(--warning)]'
                : 'bg-[var(--accent)]'
            "
            :style="{
              width:
                shipHullTotalNum > 0
                  ? `${Math.min(100, Math.max(0, (shipHullCurrentNum / shipHullTotalNum) * 100))}%`
                  : '0%',
            }"
          />
        </div>
      </div>

      <!-- Crew & Morale -->
      <div class="border-t border-[var(--border-subtle)]/50 pt-1.5 space-y-1">
        <div class="flex items-center justify-between text-[10px]">
          <span class="text-[var(--text-muted)]">{{ t('shipCrew') }}</span>
          <span class="text-[var(--text-primary)] font-mono">{{ shipCrew }}%</span>
        </div>
        <div class="flex items-center justify-between text-[10px]">
          <span class="text-[var(--text-muted)]">{{ t('shipMorale') }}</span>
          <span class="text-[var(--text-primary)] font-mono">{{ shipMorale }}</span>
        </div>
      </div>

      <!-- Essential Components -->
      <div
        v-if="
          shipSpaceAvail !== '—' ||
          shipPowerAvail !== '—' ||
          shipSpaceUsed !== '—' ||
          shipPowerUsed !== '—'
        "
        class="border-t border-[var(--border-subtle)]/50 pt-1.5 space-y-1"
      >
        <span class="text-[10px] font-semibold text-[var(--text-secondary)] uppercase tracking-wider">
          Essential Components
        </span>
        <div class="grid grid-cols-2 gap-1 text-[10px]">
          <div class="flex flex-col gap-0.5">
            <span class="text-[var(--text-muted)]">{{ t('shipSpaceAvailable') }}</span>
            <span class="text-[var(--text-primary)] font-mono">{{ shipSpaceAvail }}</span>
          </div>
          <div class="flex flex-col gap-0.5">
            <span class="text-[var(--text-muted)]">{{ t('shipPowerAvailable') }}</span>
            <span class="text-[var(--text-primary)] font-mono">{{ shipPowerAvail }}</span>
          </div>
          <div class="flex flex-col gap-0.5">
            <span class="text-[var(--text-muted)]">{{ t('shipSpaceUsed') }}</span>
            <span class="text-[var(--text-primary)] font-mono">{{ shipSpaceUsed }}</span>
          </div>
          <div class="flex flex-col gap-0.5">
            <span class="text-[var(--text-muted)]">{{ t('shipPowerUsed') }}</span>
            <span class="text-[var(--text-primary)] font-mono">{{ shipPowerUsed }}</span>
          </div>
        </div>
      </div>

      <!-- Weapon Capacity -->
      <div v-if="weaponCapacity.length" class="border-t border-[var(--border-subtle)]/50 pt-1.5 space-y-1">
        <span class="text-[10px] font-semibold text-[var(--text-secondary)] uppercase tracking-wider">
          {{ t('shipWeaponCapacity') }}
        </span>
        <div class="grid grid-cols-2 gap-1 text-[10px]">
          <div
            v-for="cap in weaponCapacity"
            :key="cap.arc"
            class="flex flex-col gap-0.5"
          >
            <span class="text-[var(--text-muted)] capitalize">{{ cap.arc }}</span>
            <span class="text-[var(--text-primary)] font-mono tabular-nums">
              {{ cap.current ?? '—' }} / {{ cap.maximum ?? '—' }}
            </span>
          </div>
        </div>
      </div>

      <!-- Weapons table -->
      <div v-if="shipWeapons.length" class="border-t border-[var(--border-subtle)]/50 pt-1.5 space-y-1">
        <span class="text-[10px] font-semibold text-[var(--text-secondary)] uppercase tracking-wider">
          Weapons
        </span>
        <table class="w-full text-[9px] border-collapse">
          <thead>
            <tr>
              <th class="text-left text-[var(--text-muted)] pb-1">Type</th>
              <th class="text-left text-[var(--text-muted)] pb-1">Strength</th>
              <th class="text-left text-[var(--text-muted)] pb-1">Rating</th>
              <th class="text-left text-[var(--text-muted)] pb-1">Damage</th>
              <th class="text-left text-[var(--text-muted)] pb-1">Range</th>
              <th class="text-left text-[var(--text-muted)] pb-1">Arc</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(w, i) in shipWeapons" :key="i" class="border-t border-[var(--border-subtle)]/30">
              <td class="py-0.5 text-[var(--text-primary)]">{{ w.type ?? '—' }}</td>
              <td class="py-0.5 font-mono">{{ w.strength ?? '—' }}</td>
              <td class="py-0.5 font-mono">{{ w.rating ?? '—' }}</td>
              <td class="py-0.5 font-mono">{{ w.damage ?? '—' }}</td>
              <td class="py-0.5 font-mono">{{ w.range ?? '—' }}</td>
              <td class="py-0.5 font-mono text-[var(--text-muted)]">
                {{ [w.dorsal, w.prow, w.keel, w.port, w.starboard]
                  .filter(Boolean)
                  .map((a) => String(a).toUpperCase())
                  .join(', ') || '—' }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Supplemental Components -->
      <div v-if="shipSupplemental" class="border-t border-[var(--border-subtle)]/50 pt-1.5 space-y-1">
        <span class="text-[10px] font-semibold text-[var(--text-secondary)] uppercase tracking-wider">
          {{ t('shipSupplementalComponents') }}
        </span>
        <p class="text-[10px] text-[var(--text-secondary)] leading-relaxed whitespace-pre-wrap">
          {{ shipSupplemental }}
        </p>
      </div>

      <!-- Complications / Past History -->
      <div v-if="shipComplications" class="border-t border-[var(--border-subtle)]/50 pt-1.5 space-y-1">
        <span class="text-[10px] font-semibold text-[var(--text-secondary)] uppercase tracking-wider">
          {{ t('shipComplications') }}
        </span>
        <p class="text-[10px] text-[var(--text-secondary)] leading-relaxed whitespace-pre-wrap">
          {{ shipComplications }}
        </p>
      </div>
    </div>
  </section>

  <!-- Empty state: no ship data yet -->
  <section v-else class="rounded-xl border border-[var(--border-subtle)]/50 bg-[var(--bg-surface-2)]/30 px-3 py-2.5 text-[10px] text-[var(--text-muted)]">
    <span class="inline-flex items-center gap-1.5">
      <BookOpen class="h-3.5 w-3.5" />
      {{ t('shipNoShip') }}
    </span>
    <button
      v-if="editable"
      type="button"
      class="mt-2 h-7 px-2.5 rounded-lg border border-[var(--border-subtle)] text-[10px] text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer flex items-center gap-1.5"
      @click="emit('add')"
    >
      <Plus class="h-3.5 w-3.5" />
      <span>{{ t('addShip') }}</span>
    </button>
  </section>
</template>
