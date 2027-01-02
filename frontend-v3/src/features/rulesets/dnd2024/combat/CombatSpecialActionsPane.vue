<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { RulesetCombatAction, RulesetCombatActor } from '@/features/rulesets/contracts/playContract'
import { useAppLocale } from '@/lib/i18n'
import SpellChoiceSelect from './SpellChoiceSelect.vue'
import { localizeCombatTerm } from './combatSupport'

const TRUE_FORM_SENTINEL = '__true_form__'

const props = defineProps<{
  actions: RulesetCombatAction[]
  currentActor: RulesetCombatActor | null
  targetId: string
  busy?: boolean
  /** C03: managed turns start a pausable step sequence instead of a whole batch. */
  managedSequence?: boolean
}>()

const emit = defineEmits<{
  stage: [payload: JsonRecord]
}>()

const { t } = useAppLocale()

function rowKey(row: RulesetCombatAction, idx: number): string {
  return `${row.type}:${String(row.action_id || row.condition || row.target_id || idx)}`
}

const indexedActions = computed(() => props.actions.map((row, idx) => ({ key: rowKey(row, idx), row })))
const selectedKey = ref('')
const selectedEntry = computed(() => indexedActions.value.find(item => item.key === selectedKey.value) || indexedActions.value[0] || null)
const selected = computed(() => selectedEntry.value?.row || null)

const chosenTargetId = ref('')
const chosenTargetIds = ref<string[]>([])
const chosenEscapeCheck = ref('')
const chosenMultiChoice = ref('')
const chosenDamageType = ref('')
const chosenSequence = ref<string[]>([])
const chosenFormId = ref('')
const landOriginFt = ref(0)
const landDamageTargets = ref<string[]>([])
const landHealTarget = ref('')

const targets = computed<RulesetCombatActor[]>(() => (
  Array.isArray(selected.value?.targets) ? selected.value!.targets! : []
))
const escapeChecks = computed<Array<{ ability: string; skill?: string }>>(() => {
  const raw = selected.value?.checks
  return Array.isArray(raw) ? (raw as Array<{ ability: string; skill?: string }>) : []
})
const multiChoices = computed<string[]>(() => {
  const all = Array.isArray(selected.value?.choice_ids) ? (selected.value!.choice_ids as string[]) : []
  const blocked = new Set(Array.isArray(selected.value?.unavailable_choice_ids) ? (selected.value!.unavailable_choice_ids as string[]) : [])
  return all.filter(id => !blocked.has(id))
})
const multiDamageTypes = computed(() => {
  const row = selected.value
  if (row?.type !== 'multiattack') return undefined
  const options = chosenMultiChoice.value
    ? row.choice_damage_type_choices?.[chosenMultiChoice.value]
    : row.damage_type_choice
  return Array.isArray(options) ? options : undefined
})
const multiPool = computed<{ attacks: Array<{ id: string; name: string }>; count: number } | null>(() => {
  const raw = selected.value?.pool as { attacks?: Array<{ id: string; name: string }>; count?: number } | undefined
  if (!raw || !Array.isArray(raw.attacks) || !raw.attacks.length || !Number(raw.count)) return null
  return { attacks: raw.attacks, count: Number(raw.count) }
})
const formOptions = computed<Array<{ value: string; label: string }>>(() => {
  const raw = Array.isArray(selected.value?.forms) ? (selected.value!.forms as Array<{ id: string; size?: string }>) : []
  const currentForm = String(selected.value?.current_form || '')
  const out = raw
    .filter(f => f.id && f.id !== currentForm)
    .map(f => ({ value: f.id, label: f.size ? `${f.id} (${f.size})` : f.id }))
  if (currentForm) out.push({ value: TRUE_FORM_SENTINEL, label: t('combatFormTrueForm') })
  return out
})
const isAreaSaveAction = computed(() => Boolean(selected.value?.type === 'save_action' && selected.value.area))

function actionOptionLabel(row: RulesetCombatAction): string {
  if (row.type === 'swallow_escape') return t('combatSwallowEscape')
  if (row.type === 'swallow') {
    return row.cost === 'bonus_action'
      ? `${t('combatSwallowAction')} · ${t('combatBonusEcon')}`
      : t('combatSwallowAction')
  }
  const base = row.type === 'escape'
    ? `${t('combatEscape')} (${localizeCombatTerm(row.condition, t)})`
    : row.type === 'detach'
      ? (row.cost === 'movement' && Number(row.movement_cost || 0) > 0
        ? `${t('combatDetach')} (${Number(row.movement_cost)} ${t('combatFeetUnit')})`
        : (row.target_id ? `${t('combatDetach')} · ${row.target_id}` : t('combatDetach')))
      : row.type === 'stabilize'
        ? t('combatStabilize')
        : row.type === 'land_aid'
          ? t('combatLandAid')
          : row.label || row.name || row.type
  return row.cost === 'bonus_action' ? `${base} · ${t('combatBonusEcon')}` : base
}

watch(indexedActions, (list) => {
  if (!list.some(item => item.key === selectedKey.value)) {
    selectedKey.value = list[0]?.key || ''
  }
}, { immediate: true })

watch([selected, () => props.targetId], ([row, extTarget]) => {
  if (!row) return
  const list = Array.isArray(row.targets) ? row.targets : []
  const preferred = list.some(tg => tg.actor_id === extTarget) ? extTarget : (list[0]?.actor_id || '')
  chosenTargetId.value = preferred
  chosenTargetIds.value = preferred ? [preferred] : []
  const checks = Array.isArray(row.checks) ? (row.checks as Array<{ ability?: string }>) : []
  chosenEscapeCheck.value = String(checks[0]?.ability || '')
  chosenSequence.value = multiPool.value
    ? Array.from({ length: multiPool.value.count }, () => multiPool.value!.attacks[0]!.id)
    : []
  chosenFormId.value = formOptions.value[0]?.value || ''
  const targetObj = list.find(tg => tg.actor_id === preferred)
  landOriginFt.value = Number(targetObj?.position ?? props.currentActor?.position ?? 0)
  landDamageTargets.value = preferred && targetObj?.side !== props.currentActor?.side ? [preferred] : []
  landHealTarget.value = ''
}, { immediate: true })

watch([selectedKey, () => selected.value?.actor_id, multiChoices], ([key, actorId, options], [oldKey, oldActorId]) => {
  if (key !== oldKey || actorId !== oldActorId || !options.includes(chosenMultiChoice.value)) {
    chosenMultiChoice.value = options[0] || ''
  }
}, { immediate: true })

watch(
  [selectedKey, () => selected.value?.actor_id, chosenMultiChoice, multiDamageTypes],
  ([key, actorId, branch, options], [oldKey, oldActorId, oldBranch]) => {
    const sameCast = key === oldKey && actorId === oldActorId && branch === oldBranch
    if (!sameCast || !options?.includes(chosenDamageType.value)) {
      chosenDamageType.value = options?.[0] || ''
    }
  },
  { immediate: true },
)

function toggleMultiTarget(list: string[], id: string): string[] {
  return list.includes(id) ? list.filter(x => x !== id) : [...list, id]
}

const canStage = computed(() => {
  const row = selected.value
  if (!row || props.busy || row.available === false) return false
  if (row.type === 'escape') return Boolean(row.auto_escape || chosenEscapeCheck.value)
  if (row.type === 'swallow_escape') return true
  if (row.type === 'swallow') return Boolean(row.action_id && chosenTargetId.value)
  if (row.type === 'detach') return Boolean(row.target_id)
  if (row.type === 'stabilize') return Boolean(chosenTargetId.value)
  if (row.type === 'multiattack') {
    return !!chosenTargetId.value && (multiDamageTypes.value?.includes(chosenDamageType.value) ?? true)
  }
  if (row.type === 'save_action') return isAreaSaveAction.value ? chosenTargetIds.value.length > 0 : Boolean(chosenTargetId.value)
  if (row.type === 'form.change') return Boolean(chosenFormId.value)
  if (row.type === 'land_aid') return landDamageTargets.value.length > 0 || Boolean(landHealTarget.value)
  return false
})

function stageAction(): void {
  const row = selected.value
  if (!row || !canStage.value) return
  if (row.type === 'escape') {
    emit('stage', {
      type: 'escape',
      actor_id: row.actor_id,
      condition: row.condition,
      ...(row.auto_escape ? {} : { check: chosenEscapeCheck.value }),
    })
    return
  }
  if (row.type === 'swallow_escape') {
    emit('stage', { type: row.type, actor_id: row.actor_id })
    return
  }
  if (row.type === 'swallow') {
    emit('stage', {
      type: row.type, actor_id: row.actor_id,
      action_id: row.action_id, target_id: chosenTargetId.value,
    })
    return
  }
  if (row.type === 'detach') {
    emit('stage', {
      type: 'detach',
      actor_id: row.actor_id,
      target_id: row.target_id,
    })
    return
  }
  if (row.type === 'stabilize') {
    emit('stage', { type: 'stabilize', actor_id: row.actor_id, target_id: chosenTargetId.value })
    return
  }
  if (row.type === 'land_aid') {
    emit('stage', {
      type: 'land_aid',
      actor_id: row.actor_id,
      origin: Number(landOriginFt.value),
      ...(landDamageTargets.value.length ? { damage_targets: [...landDamageTargets.value] } : {}),
      ...(landHealTarget.value ? { heal_target: landHealTarget.value } : {}),
    })
    return
  }
  if (row.type === 'form.change') {
    emit('stage', {
      type: 'form.change',
      actor_id: row.actor_id,
      action_id: row.action_id,
      form_id: chosenFormId.value === TRUE_FORM_SENTINEL ? null : chosenFormId.value,
    })
    return
  }
  if (row.type === 'save_action') {
    emit('stage', {
      type: 'save_action',
      actor_id: row.actor_id,
      action_id: row.action_id,
      ...(isAreaSaveAction.value ? { target_ids: [...chosenTargetIds.value] } : { target_id: chosenTargetId.value }),
    })
    return
  }
  if (row.type === 'multiattack') {
    // C03 D4: managed turns resolve one attack step per submission; the next
    // step is chosen from the catalog (and may pick a fresh target).
    emit('stage', {
      type: 'multiattack',
      actor_id: row.actor_id,
      action_id: row.action_id,
      target_id: chosenTargetId.value,
      ...(props.managedSequence ? { sequence_mode: 'step' } : {}),
      ...(chosenMultiChoice.value ? { choice: chosenMultiChoice.value } : {}),
      ...(multiDamageTypes.value ? { damage_type: chosenDamageType.value } : {}),
      ...(!props.managedSequence && chosenSequence.value.length ? { sequence: [...chosenSequence.value] } : {}),
    })
  }
}
</script>

<template>
  <div v-if="selected" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5" data-testid="combat-special-actions-pane">
    <DfField for-id="combat-special-action-select" :label="t('combatSpecialActionsTab')" class="space-y-1">
      <DfSelect id="combat-special-action-select" v-model="selectedKey" size="xs" class="rounded-lg">
        <option v-for="entry in indexedActions" :key="entry.key" :value="entry.key">
          {{ actionOptionLabel(entry.row) }}
        </option>
      </DfSelect>
    </DfField>

    <DfField v-if="selected.type === 'escape' && !selected.auto_escape && escapeChecks.length" for-id="combat-escape-check" :label="t('combatEscapeCheckLabel')" class="space-y-1">
      <DfSelect id="combat-escape-check" v-model="chosenEscapeCheck" size="xs" class="rounded-lg">
        <option v-for="chk in escapeChecks" :key="chk.ability" :value="chk.ability">
          {{ chk.ability.toUpperCase() }}{{ chk.skill ? ` (${chk.skill})` : '' }}{{ selected.escape_dc ? ` · DC ${selected.escape_dc}` : '' }}
        </option>
      </DfSelect>
    </DfField>

    <DfField v-if="selected.type === 'stabilize' || selected.type === 'swallow' || selected.type === 'multiattack' || (selected.type === 'save_action' && !isAreaSaveAction)" for-id="combat-special-target" :label="t('rulesetSelectTarget')" class="space-y-1">
      <DfSelect id="combat-special-target" v-model="chosenTargetId" size="xs" class="rounded-lg">
        <option v-for="tg in targets" :key="tg.actor_id" :value="tg.actor_id">{{ tg.name || tg.actor_id }}</option>
      </DfSelect>
    </DfField>

    <div v-if="isAreaSaveAction && targets.length" class="space-y-1">
      <div class="text-[11px] font-medium text-[var(--text-muted)]">{{ t('rulesetSelectTarget') }}</div>
      <div class="flex flex-wrap gap-1.5">
        <DfButton
          v-for="tg in targets"
          :key="tg.actor_id"
          size="xs"
          :variant="chosenTargetIds.includes(tg.actor_id) ? 'accent-soft' : 'outline'"
          @click="chosenTargetIds = toggleMultiTarget(chosenTargetIds, tg.actor_id)"
        >
          {{ tg.name || tg.actor_id }}
        </DfButton>
      </div>
    </div>

    <DfField v-if="selected.type === 'multiattack' && multiChoices.length" for-id="combat-multiattack-choice" :label="t('combatMultiattackChoiceLabel')" class="space-y-1">
      <DfSelect id="combat-multiattack-choice" v-model="chosenMultiChoice" size="xs" class="rounded-lg">
        <option v-for="cid in multiChoices" :key="cid" :value="cid">{{ cid }}</option>
      </DfSelect>
    </DfField>

    <SpellChoiceSelect
      v-if="multiDamageTypes?.length"
      v-model="chosenDamageType"
      :label="t('combatSpellDamageType')"
      :choices="multiDamageTypes"
      test-id="multiattack-damage-type"
    />

    <div v-if="selected.type === 'multiattack' && multiPool && !managedSequence" class="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
      <DfField v-for="(_, idx) in chosenSequence" :key="idx" :label="`#${idx + 1}`" class="space-y-0.5">
        <DfSelect v-model="chosenSequence[idx]" size="xs" class="rounded-lg">
          <option v-for="atk in multiPool.attacks" :key="atk.id" :value="atk.id">{{ atk.name || atk.id }}</option>
        </DfSelect>
      </DfField>
    </div>

    <DfField v-if="selected.type === 'form.change'" for-id="combat-form-change-select" :label="t('combatFormChangeLabel')" class="space-y-1">
      <DfSelect id="combat-form-change-select" v-model="chosenFormId" size="xs" class="rounded-lg" :options="formOptions" />
    </DfField>

    <div v-if="selected.type === 'land_aid'" class="space-y-2">
      <DfField for-id="combat-land-aid-origin" :label="t('combatCapabilityOriginFt')" class="space-y-1">
        <DfInput id="combat-land-aid-origin" type="number" step="5" class="w-28 h-8 rounded-lg font-mono text-xs" :model-value="landOriginFt" @update:model-value="landOriginFt = Number($event) || 0" />
      </DfField>
      <div v-if="targets.length" class="space-y-1">
        <div class="text-[11px] font-medium text-[var(--text-muted)]">{{ t('combatLandAidDamageTargets') }}</div>
        <div class="flex flex-wrap gap-1.5">
          <DfButton
            v-for="tg in targets"
            :key="`dmg-${tg.actor_id}`"
            size="xs"
            :variant="landDamageTargets.includes(tg.actor_id) ? 'danger' : 'outline'"
            @click="landDamageTargets = toggleMultiTarget(landDamageTargets, tg.actor_id)"
          >
            {{ tg.name || tg.actor_id }}
          </DfButton>
        </div>
      </div>
      <DfField for-id="combat-land-aid-heal" :label="t('combatLandAidHealTarget')" class="space-y-1">
        <DfSelect id="combat-land-aid-heal" v-model="landHealTarget" size="xs" class="rounded-lg">
          <option value="">{{ t('combatNone') }}</option>
          <option v-for="tg in targets" :key="`heal-${tg.actor_id}`" :value="tg.actor_id">{{ tg.name || tg.actor_id }}</option>
        </DfSelect>
      </DfField>
    </div>

    <DfButton size="xs" variant="primary" data-testid="combat-special-stage-btn" :disabled="!canStage" :loading="busy" @click="stageAction">
      <Sparkles class="h-3.5 w-3.5" />
      <span>{{ t('rulesetExecuteAction') }}</span>
    </DfButton>
  </div>
</template>

<style scoped>
</style>
