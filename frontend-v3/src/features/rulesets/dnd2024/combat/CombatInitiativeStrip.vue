<script setup lang="ts">
import { Crosshair, Maximize2, Minimize2, Shield, Square, Swords, X } from 'lucide-vue-next'
import type { CharacterPortrait } from '@/api/types'
import PortraitImage from '@/components/PortraitImage.vue'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetCombatActor } from '@/features/rulesets/contracts/playContract'

withDefaults(defineProps<{
  round: number
  actors: RulesetCombatActor[]
  currentActorId: string
  selectedTargetId: string
  ruleId?: string
  fullscreen?: boolean
  canFullscreen?: boolean
  showClose?: boolean
  canEndCombat?: boolean
  busy?: boolean
  portraitFor?: (actor: RulesetCombatActor) => CharacterPortrait | null
}>(), {
  ruleId: '',
  fullscreen: false,
  canFullscreen: false,
  showClose: false,
  canEndCombat: false,
  busy: false,
})

const emit = defineEmits<{
  select: [actorId: string]
  'toggle-fullscreen': []
  'end-combat': []
  close: []
}>()

const { t } = useAppLocale()

function hpPercent(unit: RulesetCombatActor): number {
  const max = Math.max(1, Number(unit.max_hp || 1))
  const cur = Math.max(0, Number(unit.hp ?? 0))
  return Math.min(100, Math.round((cur / max) * 100))
}
</script>

<template>
  <div
    class="rounded-2xl border border-[var(--border-default)] bg-[var(--glass-bg-strong)] backdrop-blur-xl px-2 sm:px-3 py-1.5 sm:py-2 flex items-center gap-1.5 sm:gap-2.5 shadow-[0_12px_32px_rgba(0,0,0,0.42)]"
    data-testid="combat-initiative-strip"
  >
    <!-- Round Pill -->
    <div class="shrink-0 flex items-center gap-1.5 sm:gap-2 pr-2 sm:pr-2.5 border-r border-[var(--border-subtle)]">
      <span class="h-7 w-7 sm:h-8 sm:w-8 rounded-xl bg-[var(--accent-soft)] border border-[var(--accent-border)] grid place-items-center text-[var(--accent-strong)]">
        <Swords class="h-3.5 w-3.5 sm:h-4 sm:w-4" />
      </span>
      <div class="leading-tight">
        <div class="hidden sm:block text-[10px] font-bold uppercase tracking-wider text-[var(--accent-strong)]">
          {{ t('rulesetTabCombat') }}
        </div>
        <div class="df-display text-[11px] sm:text-xs font-bold text-[var(--text-primary)] whitespace-nowrap">
          {{ t('roundLabel', { round }) }}
        </div>
      </div>
    </div>

    <!-- Scrollable Initiative Portraits -->
    <div class="flex-1 min-w-0 flex items-center gap-1.5 overflow-x-auto py-0.5">
      <button
        v-for="unit in actors"
        :key="unit.actor_id"
        type="button"
        class="group relative shrink-0 min-w-[118px] max-w-[164px] rounded-xl border px-2 py-1.5 text-left transition-all cursor-pointer flex items-center gap-2"
        :class="[
          unit.is_dead ? 'opacity-45 grayscale' : '',
          unit.actor_id === currentActorId
            ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] shadow-[0_0_0_1px_var(--accent-border)]'
            : unit.actor_id === selectedTargetId
              ? 'border-[var(--danger)]/75 bg-[var(--danger-soft)]/50'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/85 hover:border-[var(--accent-border)]',
        ]"
        @click="emit('select', unit.actor_id)"
      >
        <div class="relative shrink-0">
          <PortraitImage
            :portrait="portraitFor ? portraitFor(unit) : null"
            :rule-id="ruleId"
            :seed="unit.actor_id || unit.name"
            :name="unit.name"
            :fallback-mode="unit.kind === 'enemy' ? 'hostile' : 'builtin'"
            :size="30"
            :class="unit.kind === 'enemy' ? 'ring-1 ring-[var(--danger)]/70' : 'ring-1 ring-[var(--accent-border)]'"
          />
          <span
            v-if="unit.actor_id === selectedTargetId"
            class="absolute -top-1 -right-1 h-4 w-4 rounded-full bg-[var(--danger)] text-white grid place-items-center shadow"
          >
            <Crosshair class="h-2.5 w-2.5" />
          </span>
        </div>

        <div class="min-w-0 flex-1 space-y-0.5">
          <div class="flex items-center justify-between gap-1">
            <span class="text-[11.5px] font-semibold text-[var(--text-primary)] truncate">
              {{ unit.name }}
            </span>
            <span
              v-if="(unit.armor_class ?? unit.ac) !== undefined"
              class="shrink-0 inline-flex items-center gap-0.5 text-[10px] font-mono text-[var(--text-muted)]"
            >
              <Shield class="h-2.5 w-2.5 opacity-75" />
              {{ unit.armor_class ?? unit.ac }}
            </span>
          </div>
          <div class="flex items-center gap-1.5">
            <div class="flex-1 h-1.5 rounded-full bg-[var(--bg-surface-3)] overflow-hidden">
              <div
                class="h-full rounded-full transition-all"
                :class="unit.kind === 'enemy' ? 'bg-[var(--danger)]' : 'bg-[var(--success)]'"
                :style="{ width: `${hpPercent(unit)}%` }"
              />
            </div>
            <span class="text-[10px] font-mono text-[var(--text-secondary)] tabular-nums shrink-0">
              {{ unit.hp ?? '?' }}/{{ unit.max_hp ?? '?' }}
            </span>
          </div>
        </div>
      </button>
    </div>

    <!-- Stage Viewport & GM Controls -->
    <div v-if="canEndCombat || canFullscreen || showClose" class="shrink-0 flex items-center gap-1 pl-1.5 sm:pl-2 border-l border-[var(--border-subtle)]">
      <button
        v-if="canEndCombat"
        type="button"
        :disabled="busy"
        class="h-8 px-2 sm:px-2.5 rounded-xl border border-[var(--danger)]/50 bg-[var(--danger-soft)]/70 text-xs font-semibold text-[var(--danger)] hover:bg-[var(--danger)] hover:text-white inline-flex items-center gap-1.5 cursor-pointer transition-colors disabled:opacity-50"
        :title="t('combatEndBattle')"
        :aria-label="t('combatEndBattle')"
        data-testid="combat-strip-end-btn"
        @click="emit('end-combat')"
      >
        <Square class="h-3 w-3 fill-current" />
        <span class="hidden sm:inline">{{ t('combatEndBattle') }}</span>
      </button>
      <button
        v-if="canFullscreen"
        type="button"
        class="h-8 px-2 sm:px-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--accent-strong)] hover:border-[var(--accent-border)] inline-flex items-center gap-1.5 cursor-pointer"
        :title="fullscreen ? t('combatExitFullscreen') : t('combatEnterFullscreen')"
        :aria-label="fullscreen ? t('combatExitFullscreen') : t('combatEnterFullscreen')"
        data-testid="combat-fullscreen-toggle"
        @click="emit('toggle-fullscreen')"
      >
        <Minimize2 v-if="fullscreen" class="h-3.5 w-3.5" />
        <Maximize2 v-else class="h-3.5 w-3.5" />
        <span class="hidden sm:inline">{{ fullscreen ? t('combatExitFullscreen') : t('combatEnterFullscreen') }}</span>
      </button>
      <button
        v-if="showClose"
        type="button"
        class="h-8 w-8 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)] hover:text-[var(--text-primary)] grid place-items-center cursor-pointer"
        :title="t('combatExitSplit')"
        :aria-label="t('combatExitSplit')"
        @click="emit('close')"
      >
        <X class="h-4 w-4" />
      </button>
    </div>
  </div>
</template>
