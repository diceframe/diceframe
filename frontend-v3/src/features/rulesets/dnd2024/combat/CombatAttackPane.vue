<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Sparkles, Swords } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfSegmented from '@/components/ui/DfSegmented.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { cleaveIntent, lightExtraIntent, localizeCombatTerm } from './combatSupport'
import type { RulesetCombatAction, RulesetCombatActor, RulesetCombatWeapon, RulesetFamiliarAttack } from '@/features/rulesets/contracts/playContract'

const props = defineProps<{
  attackAction: RulesetCombatAction | null
  /** Pact of the Chain forgo-attack row: lets the holder's familiar attack with its Reaction. */
  familiarAction?: RulesetCombatAction | null
  lightActions: RulesetCombatAction[]
  cleaveAction: RulesetCombatAction | null
  targetId: string
  targets: RulesetCombatActor[]
  /** Targets reachable by the familiar's attacks; defaults to `targets`. */
  familiarTargets?: RulesetCombatActor[] | null
  distanceToTarget: number
  busy?: boolean
}>()

const emit = defineEmits<{
  stage: [payload: JsonRecord]
  'update:targetId': [id: string]
}>()

const { t } = useAppLocale()
const selectedWeaponId = ref('')
const declareTwoHanded = ref(false)
const declareLuck = ref(false)
const unarmedOption = ref<'damage' | 'grapple' | 'shove'>('damage')
const shoveEffect = ref<'push' | 'prone'>('push')
const cunningEffects = ref<string[]>([])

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

const weapons = computed<RulesetCombatWeapon[]>(() => props.attackAction?.weapons || [])
const weaponPaneShown = computed(() => Boolean(props.attackAction && weapons.value.length))
const familiarAttacks = computed<RulesetFamiliarAttack[]>(() => (
  Array.isArray(props.familiarAction?.attacks) ? props.familiarAction.attacks : []
))
const selectedFamiliarAttackId = ref('')
const selectedFamiliarAttack = computed(() => (
  familiarAttacks.value.find(a => a.id === selectedFamiliarAttackId.value)
  || familiarAttacks.value[0]
  || null
))

watch(familiarAttacks, list => {
  if (!list.some(a => a.id === selectedFamiliarAttackId.value)) {
    selectedFamiliarAttackId.value = String(list[0]?.id || '')
  }
}, { immediate: true })

const familiarRange = computed(() => {
  const attack = selectedFamiliarAttack.value
  return Math.max(1, Number(attack?.long_range ?? attack?.range ?? 5) || 5)
})
const familiarTargetSource = computed<RulesetCombatActor[]>(() => (
  props.familiarTargets ?? props.targets
))
const familiarTargetList = computed(() => familiarTargetSource.value.filter((target) => {
  const distance = Number(target.distance_ft)
  return !Number.isFinite(distance) || distance <= familiarRange.value
}))
const familiarTargetInRange = computed(() => {
  const distance = Number(
    familiarTargetSource.value.find(target => target.actor_id === props.targetId)?.distance_ft,
  )
  return !Number.isFinite(distance) || distance <= familiarRange.value
})
const canFamiliarAttack = computed(() => Boolean(
  props.familiarAction
  && selectedFamiliarAttack.value
  && props.targetId
  && familiarTargetInRange.value
  && !props.busy,
))

function stageFamiliarAttack(): void {
  const attack = selectedFamiliarAttack.value
  if (!attack || !props.targetId || !props.familiarAction || !familiarTargetInRange.value) return
  emit('stage', {
    type: 'familiar_attack',
    actor_id: props.familiarAction.actor_id,
    target_id: props.targetId,
    attack_id: attack.id,
  })
}

const selectedWeapon = computed(() => (
  weapons.value.find(w => (w.weapon_ref || w.id) === selectedWeaponId.value) || weapons.value[0] || null
))

watch(weapons, list => {
  if (!list.some(w => (w.weapon_ref || w.id) === selectedWeaponId.value)) {
    selectedWeaponId.value = String(list[0]?.weapon_ref || list[0]?.id || '')
  }
}, { immediate: true })

const rangeState = computed(() => {
  const w = selectedWeapon.value
  if (!w) return null
  const normal = Number(w.thrown_range ?? w.range ?? 5)
  const maximum = Number(w.long_range ?? normal)
  const dist = props.distanceToTarget
  return {
    distance: dist,
    normal,
    maximum,
    usable: dist <= maximum,
    disadvantage: dist > normal && dist <= maximum,
  }
})

const cunningMenu = computed(() => props.attackAction?.cunning_strike || null)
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

const canAttack = computed(() => Boolean(
  props.attackAction
  && selectedWeapon.value
  && props.targetId
  && rangeState.value?.usable
  && cunningValid.value
  && !props.busy,
))

function stageAttack(): void {
  const weapon = selectedWeapon.value
  if (!weapon || !props.targetId || !props.attackAction || !cunningValid.value) return
  emit('stage', {
    type: 'attack',
    actor_id: props.attackAction.actor_id,
    target_id: props.targetId,
    ...(weapon.weapon_ref ? { weapon_ref: weapon.weapon_ref } : { attack_id: weapon.id }),
    ...(declareTwoHanded.value && weapon.damage_two_handed ? { two_handed: true } : {}),
    ...(weapon.unarmed && unarmedOption.value !== 'damage'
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
}

function stageLight(row: RulesetCombatAction): void {
  const payload = lightExtraIntent(row, props.targetId)
  if (payload) emit('stage', payload)
}

function formatDamageLabel(raw: unknown): string {
  if (!raw) return ''
  if (typeof raw === 'string' || typeof raw === 'number') return String(raw)
  if (Array.isArray(raw)) {
    return raw.map(formatDamageLabel).filter(Boolean).join(' + ')
  }
  if (typeof raw === 'object') {
    const rec = raw as Record<string, unknown>
    const dice = String(rec.dice || rec.formula || rec.expr || rec.expression || rec.amount || '').trim()
    const dtype = String(rec.damage_type || rec.type || '').trim()
    return [dice, dtype ? localizeCombatTerm(dtype, t) : ''].filter(Boolean).join(' ')
  }
  return ''
}

function stageCleave(): void {
  const payload = props.cleaveAction && cleaveIntent(props.cleaveAction, props.targetId)
  if (payload) emit('stage', payload)
}
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-3">
    <div v-if="weaponPaneShown" class="space-y-2.5">
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <DfField :label="t('combatWeaponLabel')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="selectedWeaponId" size="xs" class="rounded-lg">
              <option v-for="w in weapons" :key="String(w.weapon_ref || w.id)" :value="String(w.weapon_ref || w.id)">
                {{ w.name }}{{ formatDamageLabel(w.damage) ? ` · ${formatDamageLabel(w.damage)}` : '' }}
              </option>
            </DfSelect>
          </template>
        </DfField>
        <DfField :label="t('rulesetSelectTarget')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              size="xs"
              class="rounded-lg"
              :model-value="targetId"
              @update:model-value="emit('update:targetId', String($event))"
            >
              <option value="">{{ t('combatNone') }}</option>
              <option v-for="tg in targets" :key="tg.actor_id" :value="tg.actor_id">
                {{ tg.name }} (HP {{ tg.hp ?? '?' }}/{{ tg.max_hp ?? '?' }})
              </option>
            </DfSelect>
          </template>
        </DfField>
      </div>

      <div v-if="rangeState && targetId" class="text-[11px] font-mono">
        <span :class="!rangeState.usable ? 'text-[var(--danger)]' : rangeState.disadvantage ? 'text-[var(--accent-strong)]' : 'text-[var(--success)]'">
          {{ !rangeState.usable ? t('combatRangeTooFar') : rangeState.disadvantage ? t('combatRangeLong') : t('combatRangeIn') }}
          ({{ rangeState.distance }}/{{ rangeState.disadvantage ? rangeState.maximum : rangeState.normal }} {{ t('combatFeetUnit') }})
        </span>
      </div>

      <!-- Versatile Two-Handed & Luck toggles -->
      <div class="flex flex-wrap gap-3 text-xs text-[var(--text-secondary)]">
        <label v-if="selectedWeapon?.damage_two_handed" class="inline-flex items-center gap-1.5 cursor-pointer">
          <DfSwitch
            v-model="declareTwoHanded"
            :label="`${t('combatTwoHanded')} (${formatDamageLabel(selectedWeapon.damage_two_handed)})`"
          />
          <span>{{ t('combatTwoHanded') }} ({{ formatDamageLabel(selectedWeapon.damage_two_handed) }})</span>
        </label>
        <label v-if="attackAction?.lucky_available" class="inline-flex items-center gap-1.5 cursor-pointer">
          <DfSwitch v-model="declareLuck" :label="t('combatSpendLuck')" />
          <span>{{ t('combatSpendLuck') }}</span>
        </label>
      </div>

      <!-- Unarmed Strike Options -->
      <div
        v-if="selectedWeapon?.unarmed"
        class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5 space-y-2 text-xs"
        data-testid="unarmed-options"
      >
        <div class="font-medium text-[var(--text-primary)]">{{ t('combatUnarmedOptionTitle') }}</div>
        <DfSegmented
          :model-value="unarmedOption"
          :options="unarmedOptions"
          :aria-label="t('combatUnarmedOptionTitle')"
          size="sm"
          @update:model-value="setUnarmedOption"
        />
        <div v-if="unarmedOption === 'shove'" class="flex flex-wrap gap-3 pt-1 border-t border-[var(--border-subtle)]">
          <DfSegmented
            :model-value="shoveEffect"
            :options="shoveOptions"
            :aria-label="t('combatUnarmedShove')"
            size="sm"
            @update:model-value="setShoveEffect"
          />
        </div>
      </div>

      <!-- Cunning Strike Budget -->
      <div
        v-if="cunningMenu"
        class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5 space-y-2 text-xs"
        data-testid="cunning-strike"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <strong class="text-[var(--text-primary)]">{{ t('combatCunningStrikeTitle') }}</strong>
          <span class="text-[11px] font-mono text-[var(--text-muted)]">
            {{ t('combatCunningPool', { pool: cunningMenu.dice, spent: cunningSpent, max: cunningMenu.count }) }}
          </span>
        </div>
        <p v-if="cunningMenu.available === false" class="text-[11px] text-[var(--danger)]">
          {{ t('combatCunningSpentTurn') }}
        </p>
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

      <DfButton size="xs" variant="primary" :disabled="!canAttack" :loading="busy" @click="stageAttack">
        <Swords class="h-3.5 w-3.5" />
        <span>{{ t('combatAttackBtn') }}</span>
      </DfButton>
    </div>

    <!-- Pact of the Chain: forgo one attack so the familiar attacks with its Reaction -->
    <div
      v-if="familiarAction && familiarAttacks.length"
      class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-2.5 space-y-2 text-xs"
      data-testid="familiar-attack-panel"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <strong class="text-[var(--text-primary)]">{{ t('combatFamiliarAttack') }}</strong>
        <span v-if="familiarAction.familiar" class="text-[11px] font-mono text-[var(--text-muted)]" data-testid="familiar-attack-summary">
          {{ familiarAction.familiar.name }} (HP {{ familiarAction.familiar.hp ?? '?' }}/{{ familiarAction.familiar.max_hp ?? '?' }})
        </span>
      </div>
      <p class="text-[11px] text-[var(--text-muted)]">{{ t('combatFamiliarAttackHint') }}</p>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <DfField :label="t('combatFamiliarAttackSelect')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              v-model="selectedFamiliarAttackId"
              size="xs"
              class="rounded-lg"
              data-testid="familiar-attack-select"
            >
              <option v-for="a in familiarAttacks" :key="a.id" :value="a.id">
                {{ a.name }}{{ formatDamageLabel(a.damage) ? ` · ${formatDamageLabel(a.damage)}` : '' }}
              </option>
            </DfSelect>
          </template>
        </DfField>
        <DfField v-if="!weaponPaneShown" :label="t('rulesetSelectTarget')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              size="xs"
              class="rounded-lg"
              data-testid="familiar-attack-target"
              :model-value="targetId"
              @update:model-value="emit('update:targetId', String($event))"
            >
              <option value="">{{ t('combatNone') }}</option>
              <option v-for="tg in familiarTargetList" :key="tg.actor_id" :value="tg.actor_id">
                {{ tg.name }} (HP {{ tg.hp ?? '?' }}/{{ tg.max_hp ?? '?' }})
              </option>
            </DfSelect>
          </template>
        </DfField>
      </div>
      <DfButton
        size="xs"
        variant="primary"
        :disabled="!canFamiliarAttack"
        :loading="busy"
        data-testid="familiar-attack-btn"
        @click="stageFamiliarAttack"
      >
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ t('combatFamiliarAttackBtn') }}</span>
      </DfButton>
    </div>

    <!-- Granted Second Attacks: Light Extra & Cleave -->
    <div v-if="lightActions.length || cleaveAction" class="flex flex-wrap gap-2 pt-2 border-t border-[var(--border-subtle)]">
      <DfButton
        v-for="(row, idx) in lightActions"
        :key="`light-${idx}`"
        size="xs"
        variant="outline"
        :disabled="!targetId || busy"
        :loading="busy"
        @click="stageLight(row)"
      >
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ t('combatLightExtraAttack') }}{{ row.weapons?.[0]?.name ? ` · ${row.weapons[0].name}` : '' }}</span>
      </DfButton>
      <DfButton
        v-if="cleaveAction"
        size="xs"
        variant="outline"
        :disabled="!targetId || busy"
        :loading="busy"
        @click="stageCleave"
      >
        <Swords class="h-3.5 w-3.5" />
        <span>{{ t('combatCleaveAttack') }}</span>
      </DfButton>
    </div>
  </div>
</template>

<style scoped>
</style>
