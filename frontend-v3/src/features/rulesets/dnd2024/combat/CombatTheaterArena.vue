<script setup lang="ts">
import { computed } from 'vue'
import { Crosshair, Footprints, Shield, Skull, Swords } from 'lucide-vue-next'
import type { CharacterPortrait } from '@/api/types'
import PortraitImage from '@/components/PortraitImage.vue'
import { useAppLocale } from '@/lib/i18n'
import { defaultBattlemapForRule } from './battlemapAssets'
import { actorConditionKeys, localizeCombatTerm } from './combatSupport'
import type { Floater } from './feedback'
import type { RulesetCombatActor } from '@/features/rulesets/contracts/playContract'

const props = withDefaults(defineProps<{
  actors: RulesetCombatActor[]
  currentActorId: string
  selectedTargetId: string
  ruleId?: string
  fullscreen?: boolean
  floaters?: Floater[]
  portraitFor?: (actor: RulesetCombatActor) => CharacterPortrait | null
}>(), {
  ruleId: '',
  fullscreen: false,
})

const emit = defineEmits<{
  select: [actorId: string]
}>()

const { t } = useAppLocale()

const backdropUrl = computed(() => defaultBattlemapForRule(props.ruleId))
const allies = computed(() => props.actors.filter(a => a.kind !== 'enemy'))
const enemies = computed(() => props.actors.filter(a => a.kind === 'enemy'))

function hpPercent(unit: RulesetCombatActor): number {
  const max = Math.max(1, Number(unit.max_hp || 1))
  const cur = Math.max(0, Number(unit.hp ?? 0))
  return Math.min(100, Math.round((cur / max) * 100))
}

function floatersFor(id: string): Floater[] {
  return (props.floaters || []).filter(item => item.targetId === id)
}

function struck(id: string): boolean {
  return (props.floaters || []).some(
    item => item.targetId === id && (item.kind === 'damage' || item.kind === 'crit'),
  )
}
</script>

<template>
  <div
    class="relative overflow-hidden border border-[var(--border-default)]"
    :class="fullscreen ? 'w-full h-full border-0 rounded-none' : 'rounded-2xl min-h-[260px]'"
    data-testid="combat-theater-arena"
  >
    <!-- Atmospheric Top-Down Battlemap Backdrop -->
    <div
      class="pointer-events-none absolute inset-0 bg-cover bg-center scale-[1.02]"
      :style="{ backgroundImage: `url('${backdropUrl}')` }"
    />
    <div
      class="pointer-events-none absolute inset-0"
      style="background: radial-gradient(circle at 50% 45%, rgba(8,12,22,0.42) 0%, rgba(7,10,18,0.84) 100%);"
    />

    <!-- Opposing Sides Stage: the outer scroll wrapper owns overflow so the
         centered inner column can never clip its top when the roster overflows. -->
    <div
      class="relative z-10 h-full"
      :class="fullscreen ? 'overflow-y-auto' : ''"
      data-testid="combat-theater-scroll"
    >
      <div
        class="flex flex-col gap-4 p-4 sm:p-6"
        :class="fullscreen
          ? 'min-h-full justify-center pt-28 px-6 sm:px-10 max-w-6xl mx-auto'
          : 'h-full justify-center'"
        :style="fullscreen ? { paddingBottom: 'var(--combat-dock-safe-bottom, 176px)' } : undefined"
      >
        <div class="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
          <!-- Allies Column -->
          <div class="space-y-2.5">
            <div class="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-amber-200/90 px-1">
              <Shield class="h-3.5 w-3.5 text-amber-300" />
              <span>{{ t('combatSideAllies') }} ({{ allies.length }})</span>
            </div>
            <div class="space-y-2">
              <button
                v-for="unit in allies"
                :key="unit.actor_id"
                type="button"
                class="relative w-full rounded-xl border p-3 text-left backdrop-blur-md transition-all cursor-pointer flex items-center gap-3"
                :class="[
                  unit.is_dead ? 'opacity-50 grayscale' : '',
                  struck(unit.actor_id) ? 'combat-token-struck' : '',
                  unit.actor_id === currentActorId
                    ? 'border-amber-400/90 bg-slate-950/82 shadow-[0_0_24px_rgba(245,190,90,0.28)]'
                    : unit.actor_id === selectedTargetId
                      ? 'border-sky-400/85 bg-slate-950/80'
                      : 'border-white/15 bg-slate-950/68 hover:border-amber-300/60',
                ]"
                @click="emit('select', unit.actor_id)"
              >
                <PortraitImage
                  :rule-id="ruleId"
                  :seed="unit.actor_id || unit.name"
                  :name="unit.name"
                  :portrait="portraitFor ? portraitFor(unit) : null"
                  :size="42"
                  class="ring-2 ring-amber-300/55 shrink-0"
                />
                <div class="min-w-0 flex-1 space-y-1.5">
                  <div class="flex items-center justify-between gap-2">
                    <div class="flex items-center gap-1.5 min-w-0">
                      <strong class="text-sm font-bold text-slate-50 truncate">{{ unit.name }}</strong>
                      <span
                        v-if="unit.actor_id === currentActorId"
                        class="shrink-0 px-1.5 py-0.5 rounded bg-amber-400/20 border border-amber-300/45 text-[10px] font-semibold text-amber-200"
                      >
                        {{ t('combatActiveTurnTag') }}
                      </span>
                    </div>
                    <span v-if="(unit.armor_class ?? unit.ac) !== undefined" class="shrink-0 px-1.5 py-0.5 rounded bg-white/10 text-[10.5px] font-mono text-slate-200">
                      AC {{ unit.armor_class ?? unit.ac }}
                    </span>
                  </div>
                  <div class="flex items-center gap-2">
                    <div class="flex-1 h-2 rounded-full bg-slate-800 overflow-hidden">
                      <div class="h-full rounded-full bg-emerald-400 transition-all" :style="{ width: `${hpPercent(unit)}%` }" />
                    </div>
                    <span class="text-xs font-mono text-slate-200 tabular-nums shrink-0">
                      {{ unit.hp ?? '?' }}/{{ unit.max_hp ?? '?' }}
                    </span>
                  </div>
                  <div v-if="unit.position !== undefined || actorConditionKeys(unit.conditions).length" class="flex flex-wrap items-center gap-1.5 text-[10.5px]">
                    <span v-if="unit.position !== undefined" class="inline-flex items-center gap-1 text-slate-300 font-mono">
                      <Footprints class="h-3 w-3 opacity-75" />{{ unit.position }} {{ t('combatFeetUnit') }}
                    </span>
                    <span
                      v-for="cond in actorConditionKeys(unit.conditions)"
                      :key="cond"
                      class="px-1.5 py-0.5 rounded bg-amber-500/20 border border-amber-400/35 text-amber-200"
                    >
                      {{ localizeCombatTerm(cond, t) }}
                    </span>
                  </div>
                </div>
                <span
                  v-for="item in floatersFor(unit.actor_id)"
                  :key="item.key"
                  :class="['combat-floater', item.kind]"
                  :style="{ animationDelay: `${item.delay}s`, '--slot': item.slot }"
                  aria-hidden="true"
                >{{ item.text }}</span>
              </button>
            </div>
          </div>

          <!-- Enemies Column -->
          <div class="space-y-2.5">
            <div class="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-rose-200/90 px-1">
              <Swords class="h-3.5 w-3.5 text-rose-400" />
              <span>{{ t('combatSideEnemies') }} ({{ enemies.length }})</span>
            </div>
            <div class="space-y-2">
              <button
                v-for="unit in enemies"
                :key="unit.actor_id"
                type="button"
                class="relative w-full rounded-xl border p-3 text-left backdrop-blur-md transition-all cursor-pointer flex items-center gap-3"
                :class="[
                  unit.is_dead ? 'opacity-45 grayscale' : '',
                  struck(unit.actor_id) ? 'combat-token-struck' : '',
                  unit.actor_id === selectedTargetId
                    ? 'border-rose-400 bg-rose-950/65 shadow-[0_0_24px_rgba(248,113,113,0.3)]'
                    : unit.actor_id === currentActorId
                      ? 'border-amber-400/85 bg-slate-950/82'
                      : 'border-white/15 bg-slate-950/68 hover:border-rose-400/60',
                ]"
                @click="emit('select', unit.actor_id)"
              >
                <div class="relative shrink-0">
                  <PortraitImage
                    :rule-id="ruleId"
                    :seed="unit.actor_id || unit.name"
                    :name="unit.name"
                    :portrait="portraitFor ? portraitFor(unit) : null"
                    fallback-mode="hostile"
                    :size="42"
                    class="ring-2 ring-rose-400/60"
                  />
                  <span
                    v-if="unit.actor_id === selectedTargetId"
                    class="absolute -top-1 -right-1 h-4 w-4 rounded-full bg-rose-500 text-white grid place-items-center shadow"
                  >
                    <Crosshair class="h-2.5 w-2.5" />
                  </span>
                </div>
                <div class="min-w-0 flex-1 space-y-1.5">
                  <div class="flex items-center justify-between gap-2">
                    <div class="flex items-center gap-1.5 min-w-0">
                      <Skull v-if="unit.is_dead" class="h-3.5 w-3.5 text-slate-400 shrink-0" />
                      <strong class="text-sm font-bold text-slate-50 truncate">{{ unit.name }}</strong>
                    </div>
                    <span v-if="(unit.armor_class ?? unit.ac) !== undefined" class="shrink-0 px-1.5 py-0.5 rounded bg-white/10 text-[10.5px] font-mono text-slate-200">
                      AC {{ unit.armor_class ?? unit.ac }}
                    </span>
                  </div>
                  <div class="flex items-center gap-2">
                    <div class="flex-1 h-2 rounded-full bg-slate-800 overflow-hidden">
                      <div class="h-full rounded-full bg-rose-500 transition-all" :style="{ width: `${hpPercent(unit)}%` }" />
                    </div>
                    <span class="text-xs font-mono text-slate-200 tabular-nums shrink-0">
                      {{ unit.hp ?? '?' }}/{{ unit.max_hp ?? '?' }}
                    </span>
                  </div>
                  <div v-if="unit.position !== undefined || actorConditionKeys(unit.conditions).length" class="flex flex-wrap items-center gap-1.5 text-[10.5px]">
                    <span v-if="unit.position !== undefined" class="inline-flex items-center gap-1 text-slate-300 font-mono">
                      <Footprints class="h-3 w-3 opacity-75" />{{ unit.position }} {{ t('combatFeetUnit') }}
                    </span>
                    <span
                      v-for="cond in actorConditionKeys(unit.conditions)"
                      :key="cond"
                      class="px-1.5 py-0.5 rounded bg-rose-500/20 border border-rose-400/35 text-rose-200"
                    >
                      {{ localizeCombatTerm(cond, t) }}
                    </span>
                  </div>
                </div>
                <span
                  v-for="item in floatersFor(unit.actor_id)"
                  :key="item.key"
                  :class="['combat-floater', item.kind]"
                  :style="{ animationDelay: `${item.delay}s`, '--slot': item.slot }"
                  aria-hidden="true"
                >{{ item.text }}</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.combat-floater {
  position: absolute;
  top: calc(8px + var(--slot, 0) * 22px);
  left: 50%;
  z-index: 3;
  padding: 1px 8px;
  border-radius: 999px;
  background: rgb(8 13 20 / 82%);
  font: 800 20px/1.2 Georgia, serif;
  white-space: nowrap;
  pointer-events: none;
  opacity: 0;
  transform: translate(-50%, 0);
  animation: combatFloaterRise 1.5s cubic-bezier(0.2, 0.7, 0.3, 1) both;
  text-shadow: 0 2px 0 rgb(0 0 0 / 70%);
}
.combat-floater.damage { color: #ff6b6b; }
.combat-floater.crit { color: #ffd166; font-size: 26px; text-shadow: 0 0 10px rgb(255 160 40 / 80%), 0 2px 0 rgb(0 0 0 / 70%); }
.combat-floater.heal { color: #7fe29a; }
.combat-floater.hit { color: #ffb4a8; font-size: 16px; }
.combat-floater.miss, .combat-floater.blocked { color: #b9c4cc; font-size: 16px; }
.combat-floater.save { color: #8fd0ff; font-size: 16px; }
.combat-floater.fail, .combat-floater.status { color: #f4d48d; font-size: 16px; }
.combat-token-struck { animation: combatTokenShake 0.38s ease-out; }
@keyframes combatFloaterRise {
  0% { opacity: 0; transform: translate(-50%, 10px) scale(0.7); }
  15% { opacity: 1; transform: translate(-50%, -6px) scale(1.15); }
  30% { transform: translate(-50%, -14px) scale(1); }
  75% { opacity: 1; }
  100% { opacity: 0; transform: translate(-50%, -48px) scale(1); }
}
@keyframes combatFloaterFade {
  0%, 80% { opacity: 1; }
  100% { opacity: 0; }
}
@keyframes combatTokenShake {
  0%, 100% { transform: translateX(0); }
  20% { transform: translateX(-5px); }
  40% { transform: translateX(5px); }
  60% { transform: translateX(-3px); }
  80% { transform: translateX(2px); }
}
@media (prefers-reduced-motion: reduce) {
  .combat-token-struck { animation: none; }
  .combat-floater { animation: combatFloaterFade 1.5s linear both; }
}
</style>
