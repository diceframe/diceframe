<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Crosshair, HeartPulse, RotateCw, Shield, ShieldAlert, SkipForward, Swords, Wrench } from 'lucide-vue-next'
import type { Coc7AvailableAction, Coc7CombatLogEntry, Coc7CombatParticipant, Coc7CombatState } from '@/api/modules/coc7'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  combat: Coc7CombatState
  activeUserId: string
  isGm: boolean
  readonly?: boolean
  busy?: boolean
}>()

const emit = defineEmits<{
  act: [action: string, payload: Record<string, unknown>]
}>()

const { t } = useAppLocale()
const selectedTargetId = ref('')

const orderedActors = computed<Coc7CombatParticipant[]>(() =>
  (props.combat.turn_order || [])
    .map(id => props.combat.participants?.[id])
    .filter((p): p is Coc7CombatParticipant => Boolean(p)),
)

const availableActions = computed<Coc7AvailableAction[]>(() => props.combat.available_actions || [])
const actionMap = computed(() => {
  const map: Record<string, Coc7AvailableAction> = {}
  for (const row of availableActions.value) map[row.action] = row
  return map
})

const defendAction = computed(() => actionMap.value.combat_defend || null)
const meleeAction = computed(() => actionMap.value.combat_melee || null)
const firearmAction = computed(() => actionMap.value.combat_firearm || null)
const clearJamAction = computed(() => actionMap.value.combat_clear_jam || null)
const reloadAction = computed(() => actionMap.value.combat_reload || null)
const stabilizeAction = computed(() => actionMap.value.combat_stabilize || null)
const passAction = computed(() => actionMap.value.combat_pass || null)

const targetIds = computed<string[]>(() => meleeAction.value?.targets || firearmAction.value?.targets || [])

watch(
  [targetIds, () => props.combat.current_actor_id],
  ([ids, actorId]) => {
    if (!ids.length) {
      selectedTargetId.value = ''
      return
    }
    if (selectedTargetId.value && ids.includes(selectedTargetId.value)) return
    const actor = actorId ? props.combat.participants?.[actorId] : null
    const opposite = ids.find(tid => props.combat.participants?.[tid]?.side !== actor?.side)
    selectedTargetId.value = opposite || ids[0]
  },
  { immediate: true },
)

function actorName(id?: string | null): string {
  if (!id) return '—'
  return props.combat.participants?.[id]?.name || id
}

function verdictLabel(verdict?: string | null): string {
  switch (verdict) {
    case 'critical_success': return t('coc7VerdictCritical')
    case 'extreme_success': return t('coc7VerdictExtreme')
    case 'hard_success': return t('coc7VerdictHard')
    case 'regular_success': return t('coc7VerdictRegular')
    case 'critical_failure': return t('coc7VerdictFumble')
    case 'failure': return t('coc7VerdictFailure')
    default: return verdict || '—'
  }
}

function formatLogLine(entry: Coc7CombatLogEntry): string {
  if (entry.kind === 'melee') {
    const atk = actorName(entry.attacker_id)
    const def = actorName(entry.defender_id)
    const modeText = entry.defense_mode === 'dodge'
      ? t('coc7DefenseDodge')
      : entry.defense_mode === 'fight_back'
        ? t('coc7DefenseFightBack')
        : t('coc7DefenseNone')
    const dmg = entry.damage_report?.damage
    if (entry.winner === 'defender_dodged') {
      return t('coc7LogMeleeDodged', {
        attacker: atk,
        defender: def,
        aRoll: entry.attacker_roll ?? '-',
        dRoll: entry.defender_roll ?? '-',
      })
    }
    if (entry.winner === 'defender_counter') {
      return t('coc7LogMeleeCounter', {
        attacker: atk,
        defender: def,
        damage: dmg ?? 0,
      })
    }
    if (entry.winner === 'attacker') {
      return t('coc7LogMeleeHit', {
        attacker: atk,
        defender: def,
        mode: modeText,
        damage: dmg ?? 0,
      })
    }
    return t('coc7LogMeleeMiss', { attacker: atk, defender: def })
  }
  if (entry.kind === 'firearm') {
    const atk = actorName(entry.attacker_id)
    const def = actorName(entry.defender_id)
    if (entry.malfunctioned) {
      return t('coc7LogFirearmJam', { attacker: atk, roll: entry.roll ?? '-' })
    }
    if (entry.hit) {
      return t('coc7LogFirearmHit', {
        attacker: atk,
        defender: def,
        roll: entry.roll ?? '-',
        verdict: verdictLabel(entry.verdict),
        damage: entry.damage_report?.damage ?? 0,
      })
    }
    return t('coc7LogFirearmMiss', { attacker: atk, defender: def, roll: entry.roll ?? '-' })
  }
  if (entry.kind === 'clear_jam') return t('coc7LogClearJam', { actor: actorName(entry.actor_id) })
  if (entry.kind === 'reload') return t('coc7LogReload', { actor: actorName(entry.actor_id), ammo: entry.ammo_remaining ?? 0 })
  if (entry.kind === 'stabilize') {
    return t(entry.passed ? 'coc7LogStabilizeOk' : 'coc7LogStabilizeFail', {
      actor: actorName(entry.actor_id),
      target: actorName(entry.target_id),
    })
  }
  return t('coc7LogPass', { actor: actorName(entry.actor_id) })
}

const recentLogs = computed(() => [...(props.combat.log || [])].slice(-4).reverse())

function doMelee() {
  if (!meleeAction.value || !selectedTargetId.value) return
  emit('act', 'combat_melee', {
    attacker_id: meleeAction.value.actor_id,
    defender_id: selectedTargetId.value,
  })
}

function doFirearm() {
  if (!firearmAction.value || !selectedTargetId.value) return
  emit('act', 'combat_firearm', {
    attacker_id: firearmAction.value.actor_id,
    defender_id: selectedTargetId.value,
  })
}

function doDefend(mode: 'fight_back' | 'dodge') {
  if (!defendAction.value) return
  emit('act', 'combat_defend', {
    defender_id: defendAction.value.actor_id,
    defense_mode: mode,
  })
}
</script>

<template>
  <div class="space-y-3" data-testid="coc7-combat-panel">
    <!-- Initiative Roster -->
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
      <div
        v-for="(actor, idx) in orderedActors"
        :key="actor.actor_id"
        class="rounded-xl border px-3 py-2 text-xs transition-colors"
        :class="[
          combat.pending_defense?.defender_id === actor.actor_id
            ? 'border-[var(--warning)] bg-[var(--warning-soft)]/70'
            : combat.current_actor_id === actor.actor_id && combat.active
              ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/80'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65',
        ]"
      >
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-1.5 min-w-0">
            <span class="font-mono text-[11px] text-[var(--text-muted)]">#{{ idx + 1 }}</span>
            <span class="font-semibold text-[var(--text-primary)] truncate">{{ actor.name }}</span>
          </div>
          <DfBadge v-if="combat.pending_defense?.defender_id === actor.actor_id" variant="warning" dot>
            {{ t('coc7StatusDefending') }}
          </DfBadge>
          <DfBadge v-else-if="combat.current_actor_id === actor.actor_id && combat.active" variant="accent" dot>
            {{ t('coc7StatusActing') }}
          </DfBadge>
          <DfBadge v-else :variant="actor.side === 'player' ? 'neutral' : 'danger'">
            {{ actor.side === 'player' ? t('coc7SidePlayer') : t('coc7SideEnemy') }}
          </DfBadge>
        </div>

        <div class="mt-1.5 flex flex-wrap items-center gap-1.5 font-mono text-[11px] text-[var(--text-secondary)]">
          <span v-if="actor.hp !== undefined">HP {{ actor.hp }}/{{ actor.max_hp }}</span>
          <span v-if="actor.effective_dex !== undefined">DEX {{ actor.effective_dex }}</span>
          <span v-if="actor.ammo !== undefined && (actor.max_ammo || actor.ammo)">{{ t('coc7AmmoShort', { ammo: actor.ammo }) }}</span>
          <DfBadge v-if="actor.dead" variant="danger">{{ t('coc7CondDead') }}</DfBadge>
          <DfBadge v-else-if="actor.dying" variant="danger">{{ t('coc7CondDying') }}</DfBadge>
          <DfBadge v-else-if="actor.unconscious" variant="warning">{{ t('coc7CondUnconscious') }}</DfBadge>
          <DfBadge v-if="actor.major_wound && !actor.dead" variant="warning">{{ t('coc7CondMajorWound') }}</DfBadge>
          <DfBadge v-if="actor.jammed" variant="warning">{{ t('coc7CondJammed') }}</DfBadge>
        </div>
      </div>
    </div>

    <!-- Pending Defense Response Banner -->
    <div
      v-if="combat.active && combat.pending_defense"
      class="rounded-xl border border-[var(--warning)]/60 bg-[var(--warning-soft)]/70 p-3 space-y-2.5"
      data-testid="coc7-defense-prompt"
    >
      <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div class="flex items-center gap-2 text-[var(--warning)] font-semibold">
          <ShieldAlert class="h-4 w-4 shrink-0" />
          <span>
            {{
              t('coc7DefensePromptText', {
                attacker: actorName(combat.pending_defense.attacker_id),
                defender: actorName(combat.pending_defense.defender_id),
                roll: combat.pending_defense.attacker_roll,
                verdict: verdictLabel(combat.pending_defense.attacker_verdict),
              })
            }}
          </span>
        </div>
      </div>
      <div v-if="defendAction && !readonly" class="flex flex-wrap items-center gap-2">
        <DfButton
          size="xs"
          variant="primary"
          :disabled="busy"
          data-testid="coc7-defend-fight-back"
          @click="doDefend('fight_back')"
        >
          <Swords class="h-3.5 w-3.5" />
          <span>{{ t('coc7DefenseFightBack') }}</span>
        </DfButton>
        <DfButton
          size="xs"
          variant="accent-soft"
          :disabled="busy"
          data-testid="coc7-defend-dodge"
          @click="doDefend('dodge')"
        >
          <Shield class="h-3.5 w-3.5" />
          <span>{{ t('coc7DefenseDodge') }}</span>
        </DfButton>
      </div>
      <p v-else class="text-xs text-[var(--text-secondary)]">
        {{ t('coc7WaitingForDefender', { defender: actorName(combat.pending_defense.defender_id) }) }}
      </p>
    </div>

    <!-- Active Turn Controls -->
    <div
      v-else-if="combat.active && availableActions.length && !readonly"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 flex flex-wrap items-center gap-2"
      data-testid="coc7-combat-actions"
    >
      <div v-if="targetIds.length" class="w-48 max-w-full">
        <DfSelect v-model="selectedTargetId" size="xs" :aria-label="t('coc7SelectTarget')">
          <option v-for="tid in targetIds" :key="tid" :value="tid">
            {{ actorName(tid) }}
          </option>
        </DfSelect>
      </div>
      <DfButton
        v-if="meleeAction"
        size="xs"
        variant="primary"
        :disabled="busy || !selectedTargetId"
        data-testid="coc7-action-melee"
        @click="doMelee"
      >
        <Swords class="h-3.5 w-3.5" />
        <span>{{ t('coc7ActionMelee') }}</span>
      </DfButton>
      <DfButton
        v-if="firearmAction"
        size="xs"
        variant="accent-soft"
        :disabled="busy || !selectedTargetId"
        data-testid="coc7-action-firearm"
        @click="doFirearm"
      >
        <Crosshair class="h-3.5 w-3.5" />
        <span>{{ t('coc7ActionFirearm') }}</span>
      </DfButton>
      <DfButton
        v-if="clearJamAction"
        size="xs"
        variant="outline"
        :disabled="busy"
        data-testid="coc7-action-clear-jam"
        @click="emit('act', 'combat_clear_jam', { actor_id: clearJamAction.actor_id })"
      >
        <Wrench class="h-3.5 w-3.5" />
        <span>{{ t('coc7ActionClearJam') }}</span>
      </DfButton>
      <DfButton
        v-if="reloadAction"
        size="xs"
        variant="outline"
        :disabled="busy"
        data-testid="coc7-action-reload"
        @click="emit('act', 'combat_reload', { actor_id: reloadAction.actor_id })"
      >
        <RotateCw class="h-3.5 w-3.5" />
        <span>{{ t('coc7ActionReload') }}</span>
      </DfButton>
      <DfButton
        v-if="stabilizeAction && stabilizeAction.targets?.length"
        size="xs"
        variant="outline"
        :disabled="busy"
        data-testid="coc7-action-stabilize"
        @click="emit('act', 'combat_stabilize', { actor_id: stabilizeAction.actor_id, target_id: stabilizeAction.targets[0] })"
      >
        <HeartPulse class="h-3.5 w-3.5" />
        <span>{{ t('coc7ActionStabilize', { target: actorName(stabilizeAction.targets[0]) }) }}</span>
      </DfButton>
      <DfButton
        v-if="passAction"
        size="xs"
        variant="ghost"
        :disabled="busy"
        data-testid="coc7-action-pass"
        @click="emit('act', 'combat_pass', { actor_id: passAction.actor_id })"
      >
        <SkipForward class="h-3.5 w-3.5" />
        <span>{{ t('coc7ActionPass') }}</span>
      </DfButton>
    </div>

    <DfAlert v-else-if="combat.active" variant="info">
      {{
        combat.current_actor_id
          ? t('coc7WaitingForActor', { actor: actorName(combat.current_actor_id) })
          : t('coc7NoEligibleCombatants')
      }}
    </DfAlert>

    <DfAlert v-else variant="info">
      {{ t('coc7CombatEndedHeadline') }}
    </DfAlert>

    <!-- Recent Resolution Log -->
    <div v-if="recentLogs.length" class="space-y-1 text-xs md:pr-14" data-testid="coc7-combat-log">
      <div
        v-for="(entry, idx) in recentLogs"
        :key="idx"
        class="rounded-lg bg-[var(--bg-surface-2)]/55 px-2.5 py-1.5 text-[var(--text-secondary)] flex items-baseline gap-2"
      >
        <span v-if="entry.round" class="font-mono text-[10.5px] text-[var(--accent-strong)]/90 shrink-0">R{{ entry.round }}</span>
        <span class="min-w-0">{{ formatLogLine(entry) }}</span>
      </div>
    </div>
  </div>
</template>
