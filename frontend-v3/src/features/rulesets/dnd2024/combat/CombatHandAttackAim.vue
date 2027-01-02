<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Sparkles, Swords } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSegmented from '@/components/ui/DfSegmented.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import type { BattleToken } from './battleView'
import {
  computeActorDistanceFt,
  computeWeaponAimPreview,
  formatWeaponDamage,
  type CombatActionCard,
  type WeaponAimPreview,
} from './combatActionCards'
import { cleaveIntent, lightExtraIntent } from './combatSupport'
import type {
  RulesetCombatActor,
} from '@/features/rulesets/contracts/playContract'

const props = defineProps<{
  card: CombatActionCard
  currentActor: RulesetCombatActor | null
  tokens: BattleToken[]
  cellSize?: number
  targets: RulesetCombatActor[]
  familiarTargets?: RulesetCombatActor[]
  targetId: string
  distanceToTarget: number
  busy?: boolean
}>()

const emit = defineEmits<{
  stage: [payload: JsonRecord]
  'update:targetId': [id: string]
}>()

const { t } = useAppLocale()

const declareTwoHanded = ref(false)
const declareLuck = ref(false)
const unarmedOption = ref<'damage' | 'grapple' | 'shove'>('damage')
const shoveEffect = ref<'push' | 'prone'>('push')
const cunningEffects = ref<string[]>([])

watch(() => props.card.id, () => {
  declareTwoHanded.value = false
  declareLuck.value = false
  unarmedOption.value = 'damage'
  shoveEffect.value = 'push'
  cunningEffects.value = []
})

const unarmedOptions = computed(() => [
  { id: 'damage', label: t('combatUnarmedDamage') },
  { id: 'grapple', label: t('combatUnarmedGrapple') },
  { id: 'shove', label: t('combatUnarmedShove') },
])
const shoveOptions = computed(() => [
  { id: 'push', label: t('combatUnarmedPush') },
  { id: 'prone', label: t('combatUnarmedProne') },
])

function setUnarmedOption(value: string): void {
  if (value === 'damage' || value === 'grapple' || value === 'shove') unarmedOption.value = value
}

function setShoveEffect(value: string): void {
  if (value === 'push' || value === 'prone') shoveEffect.value = value
}

const isFamiliar = computed(() => props.card.kind === 'familiar_attack')
const isWeapon = computed(() => props.card.kind === 'weapon_attack')

const familiarRangeFt = computed(() => {
  const atk = props.card.familiarAttack
  return Math.max(1, Number(atk?.long_range ?? atk?.range ?? 5) || 5)
})

const activeTargetList = computed<RulesetCombatActor[]>(() => {
  if (isFamiliar.value) {
    return props.familiarTargets?.length ? props.familiarTargets : props.targets
  }
  const actionTargets = props.card.action?.targets
  return actionTargets?.length ? actionTargets : props.targets
})

function distanceForTarget(target: RulesetCombatActor): number {
  if (isFamiliar.value && Number.isFinite(Number(target.distance_ft))) {
    return Number(target.distance_ft)
  }
  const hasCoord = props.tokens.some(tok => tok.id === target.actor_id)
    && props.tokens.some(tok => tok.id === props.currentActor?.actor_id || tok.isCurrent)
  if (hasCoord) {
    return computeActorDistanceFt(props.currentActor, props.tokens, target.actor_id, props.cellSize ?? 5)
  }
  if (target.actor_id === props.targetId) return props.distanceToTarget
  return Number.isFinite(Number(target.distance_ft)) ? Number(target.distance_ft) : 0
}

function aimPreviewForTarget(target: RulesetCombatActor): WeaponAimPreview | null {
  const dist = distanceForTarget(target)
  if (isFamiliar.value) {
    const max = familiarRangeFt.value
    return {
      distanceFt: dist,
      normalFt: Number(props.card.familiarAttack?.range ?? max),
      maxFt: max,
      status: dist > max ? 'out_of_range' : 'in_range',
      usable: dist <= max,
      disadvantage: false,
    }
  }
  if (!props.card.weapon) return null
  return computeWeaponAimPreview(props.card.weapon, dist)
}

const targetChips = computed(() => activeTargetList.value.map((target) => {
  const dist = distanceForTarget(target)
  const preview = aimPreviewForTarget(target)
  return {
    target,
    dist,
    preview,
    selected: target.actor_id === props.targetId,
    disabled: isFamiliar.value && preview ? !preview.usable : false,
  }
}))

const selectedPreview = computed<WeaponAimPreview | null>(() => {
  const current = targetChips.value.find(c => c.target.actor_id === props.targetId)
  if (current) return current.preview
  if (isWeapon.value && props.card.weapon && props.targetId) {
    return computeWeaponAimPreview(props.card.weapon, props.distanceToTarget)
  }
  return null
})

function rangeStatusLabel(preview: WeaponAimPreview): string {
  if (preview.status === 'out_of_range') return t('combatHandRangeOut')
  if (preview.status === 'long_range') return t('combatHandRangeLong')
  return t('combatHandRangeIn')
}

function rangeStatusClass(preview: WeaponAimPreview): string {
  if (preview.status === 'out_of_range') return 'text-[var(--danger)]'
  if (preview.status === 'long_range') return 'text-[var(--warning)]'
  return 'text-[var(--success)]'
}

const cunningMenu = computed(() => isWeapon.value ? (props.card.action?.cunning_strike || null) : null)
const cunningSpent = computed(() => cunningEffects.value.reduce(
  (sum, ef) => sum + Number(cunningMenu.value?.costs?.[ef] ?? 0), 0,
))
const cunningTooMany = computed(() => cunningEffects.value.length > Number(cunningMenu.value?.count ?? 1))
const cunningOverBudget = computed(() => cunningSpent.value > Number(cunningMenu.value?.dice ?? 0))
const cunningValid = computed(() => !cunningTooMany.value && !cunningOverBudget.value)

function cunningName(effect: string): string {
  return cunningMenu.value?.names?.[effect] || effect.replaceAll('_', ' ')
}

function toggleCunning(effect: string): void {
  if (cunningEffects.value.includes(effect)) {
    cunningEffects.value = cunningEffects.value.filter(e => e !== effect)
  } else {
    cunningEffects.value = [...cunningEffects.value, effect]
  }
}

const canCommit = computed(() => {
  if (props.busy || props.card.disabled || !props.targetId || !props.card.action) return false
  if (isWeapon.value) {
    return Boolean(
      props.card.weapon
      && (!selectedPreview.value || selectedPreview.value.usable)
      && cunningValid.value,
    )
  }
  if (isFamiliar.value) {
    return Boolean(props.card.familiarAttack && (!selectedPreview.value || selectedPreview.value.usable))
  }
  return true
})

const commitLabel = computed(() => {
  if (isFamiliar.value) return t('combatFamiliarAttackBtn')
  if (props.card.kind === 'light_attack') return t('combatLightExtraAttack')
  if (props.card.kind === 'cleave') return t('combatCleaveAttack')
  return t('combatAttackBtn')
})

function commit(): void {
  if (!canCommit.value || !props.card.action) return
  if (isWeapon.value && props.card.weapon) {
    const w = props.card.weapon
    emit('stage', {
      type: 'attack',
      actor_id: props.card.action.actor_id,
      target_id: props.targetId,
      ...(w.weapon_ref ? { weapon_ref: w.weapon_ref } : { attack_id: w.id }),
      ...(declareTwoHanded.value && w.damage_two_handed ? { two_handed: true } : {}),
      ...(w.unarmed && unarmedOption.value !== 'damage'
        ? {
            unarmed_option: unarmedOption.value,
            ...(unarmedOption.value === 'shove' ? { shove_effect: shoveEffect.value } : {}),
          }
        : {}),
      ...(declareLuck.value ? { spend_luck: true } : {}),
      ...(cunningEffects.value.length
        ? {
            attack_declarations: ['cunning_strike'],
            cunning_strike_effects: [...cunningEffects.value],
          }
        : {}),
    })
    return
  }
  if (props.card.kind === 'light_attack') {
    const payload = lightExtraIntent(props.card.action, props.targetId)
    if (payload) emit('stage', payload)
    return
  }
  if (props.card.kind === 'cleave') {
    const payload = cleaveIntent(props.card.action, props.targetId)
    if (payload) emit('stage', payload)
    return
  }
  if (isFamiliar.value && props.card.familiarAttack) {
    emit('stage', {
      type: 'familiar_attack',
      actor_id: props.card.action.actor_id,
      target_id: props.targetId,
      attack_id: props.card.familiarAttack.id,
    })
  }
}
</script>

<template>
  <div class="space-y-2.5" data-testid="hand-attack-aim">
    <!-- Familiar Summary -->
    <div v-if="isFamiliar && card.action?.familiar" class="flex items-center justify-between gap-2 text-xs text-[var(--text-muted)]">
      <span>{{ t('combatFamiliarAttackHint') }}</span>
      <span class="font-mono text-[11px]" data-testid="familiar-attack-summary">
        {{ card.action.familiar.name }} (HP {{ card.action.familiar.hp ?? '?' }}/{{ card.action.familiar.max_hp ?? '?' }})
      </span>
    </div>

    <!-- Horizontal Target Chips -->
    <div class="space-y-1.5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
          {{ t('rulesetSelectTarget') }}
        </span>
        <span
          v-if="selectedPreview && targetId"
          class="text-[11px] font-mono font-semibold"
          :class="rangeStatusClass(selectedPreview)"
          data-testid="hand-aim-range-status"
        >
          {{ rangeStatusLabel(selectedPreview) }}
          ({{ selectedPreview.distanceFt }}/{{ selectedPreview.status === 'long_range' ? selectedPreview.maxFt : selectedPreview.normalFt }} {{ t('combatFeetUnit') }})
        </span>
      </div>

      <div
        v-if="targetChips.length"
        class="flex gap-1.5 overflow-x-auto df-no-scrollbar snap-x snap-mandatory pb-0.5"
        role="group"
        :aria-label="t('rulesetSelectTarget')"
        data-testid="hand-target-chips"
      >
        <DfButton
          v-for="chip in targetChips"
          :key="chip.target.actor_id"
          size="xs"
          :variant="chip.selected ? 'accent-soft' : 'outline'"
          :disabled="chip.disabled"
          :aria-pressed="chip.selected ? 'true' : 'false'"
          class="h-auto min-h-10 py-1 px-2.5 flex-col items-start gap-0.5 shrink-0 snap-start"
          :data-testid="`hand-target-chip-${chip.target.actor_id}`"
          @click="emit('update:targetId', chip.target.actor_id)"
        >
          <span class="text-xs font-semibold leading-tight text-[var(--text-primary)]">
            {{ chip.target.name }}
          </span>
          <span class="flex items-center gap-1.5 text-[10px] font-mono leading-tight">
            <span class="text-[var(--text-muted)]">
              HP {{ chip.target.hp ?? '?' }}/{{ chip.target.max_hp ?? '?' }}
            </span>
            <span v-if="chip.preview" :class="rangeStatusClass(chip.preview)">
              {{ chip.dist }} {{ t('combatFeetUnit') }} · {{ rangeStatusLabel(chip.preview) }}
            </span>
          </span>
        </DfButton>
      </div>
      <div v-else class="text-xs text-[var(--text-muted)]">
        {{ t('combatHandNoTargets') }}
      </div>
    </div>

    <!-- Weapon-specific options + Primary Commit Button -->
    <div class="flex flex-wrap items-end justify-between gap-2.5 pt-2 border-t border-[var(--border-subtle)]">
      <div class="flex flex-wrap items-center gap-3 text-xs text-[var(--text-secondary)]">
        <label v-if="isWeapon && card.weapon?.damage_two_handed" class="inline-flex items-center gap-1.5 cursor-pointer">
          <DfSwitch
            v-model="declareTwoHanded"
            :label="`${t('combatTwoHanded')} (${formatWeaponDamage(card.weapon.damage_two_handed, t)})`"
          />
          <span>{{ t('combatTwoHanded') }} ({{ formatWeaponDamage(card.weapon.damage_two_handed, t) }})</span>
        </label>

        <label v-if="isWeapon && card.action?.lucky_available" class="inline-flex items-center gap-1.5 cursor-pointer">
          <DfSwitch v-model="declareLuck" :label="t('combatSpendLuck')" />
          <span>{{ t('combatSpendLuck') }}</span>
        </label>

        <div v-if="isWeapon && card.weapon?.unarmed" class="flex flex-wrap items-center gap-1.5" data-testid="unarmed-options">
          <DfSegmented
            :model-value="unarmedOption"
            :options="unarmedOptions"
            :aria-label="t('combatUnarmedOptionTitle')"
            size="sm"
            @update:model-value="setUnarmedOption"
          />
          <DfSegmented
            v-if="unarmedOption === 'shove'"
            :model-value="shoveEffect"
            :options="shoveOptions"
            :aria-label="t('combatUnarmedShove')"
            size="sm"
            @update:model-value="setShoveEffect"
          />
        </div>
      </div>

      <DfButton
        size="sm"
        variant="primary"
        class="w-full sm:w-auto min-h-10 sm:min-h-9"
        :disabled="!canCommit"
        :loading="busy"
        data-testid="hand-commit-btn"
        @click="commit"
      >
        <Sparkles v-if="isFamiliar || card.kind === 'light_attack'" class="h-3.5 w-3.5" />
        <Swords v-else class="h-3.5 w-3.5" />
        <span>{{ commitLabel }}</span>
      </DfButton>
    </div>

    <!-- Cunning Strike Budget -->
    <div
      v-if="cunningMenu"
      class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2 space-y-1.5 text-xs"
      data-testid="cunning-strike"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <strong class="text-[var(--text-primary)]">{{ t('combatCunningStrikeTitle') }}</strong>
        <span class="text-[11px] font-mono text-[var(--text-muted)]">
          {{ t('combatCunningPool', { pool: cunningMenu.dice, spent: cunningSpent, max: cunningMenu.count }) }}
        </span>
      </div>
      <div class="flex flex-wrap gap-2">
        <label
          v-for="effect in cunningMenu.effects"
          :key="effect"
          class="inline-flex items-center gap-1.5 px-2 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] cursor-pointer"
          :data-cunning-effect="effect"
        >
          <DfSwitch
            :model-value="cunningEffects.includes(effect)"
            :disabled="cunningMenu.available === false"
            :label="cunningName(effect)"
            @update:model-value="toggleCunning(effect)"
          />
          <span>{{ cunningName(effect) }}</span>
          <small class="font-mono text-[10px] text-[var(--text-muted)]">-{{ cunningMenu.costs[effect] ?? 0 }}d6</small>
        </label>
      </div>
      <p v-if="!cunningValid" class="text-[11px] text-[var(--danger)]" data-testid="cunning-over-budget">
        {{ cunningOverBudget ? t('combatCunningOverBudget') : t('combatCunningTooMany', { max: cunningMenu.count }) }}
      </p>
    </div>
  </div>
</template>
