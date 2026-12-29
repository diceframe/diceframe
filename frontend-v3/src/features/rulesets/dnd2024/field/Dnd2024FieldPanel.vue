<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Backpack, Sparkles, Swords, Wand2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { ApiError, errorMessage } from '@/api/client'
import { rulesetGameplayApi, type JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import ItemSpellSelect from '../combat/ItemSpellSelect.vue'
import CombatTreasurePanel from '../combat/CombatTreasurePanel.vue'
import { extractTreasureRollResult } from '../combat/treasureResultFormat'
import { capRowKey, fieldCapabilityPayload, extractCapabilityOptions, extractFieldActorOptions, fieldSpellPayload, hasFieldCommunications, readFieldCommunications, FIELD_ACTION_TYPES } from './fieldPanelHelpers'
import FieldAdjudications from './FieldAdjudications.vue'
import FieldCommsPanel from './FieldCommsPanel.vue'
import FieldGmDeadTimes from './FieldGmDeadTimes.vue'
import FieldGmPanels from './FieldGmPanels.vue'
import FieldSpellText from './FieldSpellText.vue'
import type { RulesetCommunications } from './commContract'
import {
  intentId,
  itemActivationPayload,
  itemDockRef,
  itemReadyToStage,
  itemSpellFor,
  itemSpellKey,
  itemSpells,
  itemTakesTarget,
  itemTargetsFor,
} from '../combat/combatSupport'
import type { RulesetAdjudication, RulesetCombatAction, RulesetCombatSpell } from '@/features/rulesets/contracts/playContract'
import type { RulesetDeadTime } from './deathTimeContract'
import type { RulesetGmOverrideAction, RulesetSceneFacts } from './gmFieldContract'

const props = withDefaults(defineProps<{
  gameKey: string
  actorId: string
  isGm?: boolean
  refreshKey?: number
}>(), {
  isGm: false,
  refreshKey: 0,
})

const emit = defineEmits<{
  refresh: []
  navigate: [tool: 'campaign' | 'combat']
}>()

const { t } = useAppLocale()
type FieldMode = 'spell' | 'item' | 'capability'

const actorRef = computed(() => (
  props.actorId.startsWith('player:') ? props.actorId : `player:${props.actorId}`
))

const actions = ref<RulesetCombatAction[]>([])
const treasureAction = ref<RulesetCombatAction | null>(null)
const treasureTableRef = ref('')
const treasureResult = ref('')
const adjudications = ref<RulesetAdjudication[]>([])
const communications = ref<RulesetCommunications | null>(null)
const deadTimes = ref<RulesetDeadTime[]>([])
const sceneFacts = ref<RulesetSceneFacts | null>(null)
const gmOverride = ref<RulesetGmOverrideAction | null>(null)
const version = ref(0)
const mode = ref<FieldMode>('spell')
const selectedActorId = ref('')
const busy = ref(false)
const error = ref('')
const needsEncounter = ref(false)

const spellRef = ref('')
const slotLevel = ref(0)
const ritual = ref(false)
const targetId = ref('')
const declarationLabel = ref('')
const itemKey = ref('')
const itemTargetId = ref('')
const itemSpellRef = ref('')
const capabilityKey = ref('')
const capabilityPayloadVal = ref<string | number>('')

function isFieldAction(action: RulesetCombatAction): boolean {
  return FIELD_ACTION_TYPES.has(String(action.type || ''))
    && (!props.actorId || String(action.actor_id || '') === actorRef.value || props.isGm)
}

const fieldActorOptions = computed(() => extractFieldActorOptions(actions.value))
const scopedActions = computed(() => {
  if (!props.isGm || fieldActorOptions.value.length <= 1 || !selectedActorId.value) return actions.value
  return actions.value.filter(a => String(a.actor_id || '') === selectedActorId.value)
})
const spellAction = computed(() => scopedActions.value.find(a => a.type === 'cast_spell') || null)
const itemAction = computed(() => scopedActions.value.find(a => a.type === 'activate_item') || null)
const capabilityRows = computed(() => scopedActions.value.filter(a => a.type === 'class_capability'))
const treasureTables = computed(() => (props.isGm ? treasureAction.value?.tables || [] : []))
const spellRows = computed<RulesetCombatSpell[]>(() => spellAction.value?.spells || [])
const sendingSlots = computed(() => spellRows.value.find(row => row.spell_ref === 'spell:sending')?.available_slot_levels || [])
const bondSlots = computed(() => spellRows.value.find(row => row.spell_ref === 'spell:telepathic_bond')?.available_slot_levels || [])
const showComms = computed(() => hasFieldCommunications(communications.value, props.isGm, sendingSlots.value, bondSlots.value))
const itemRows = computed(() => itemAction.value?.items || [])
const targets = computed(() => {
  const rows = spellAction.value?.targets || itemAction.value?.targets || capabilityRows.value[0]?.targets || []
  return mode.value === 'spell' && selectedSpell.value?.mode !== 'revive'
    ? rows.filter(tg => !tg.is_dead) : rows
})
const selectedSpell = computed(() => spellRows.value.find(r => r.spell_ref === spellRef.value) || null)
const selectedItem = computed(() => itemRows.value.find(r => itemDockRef(r) === itemKey.value) || null)
const legalItemTargets = computed(() => itemTargetsFor(itemAction.value?.targets, selectedItem.value))
const selectedItemSpells = computed(() => itemSpells(selectedItem.value))
const selectedCapability = computed(() => (
  capabilityRows.value.find(r => capRowKey(r) === capabilityKey.value) || null
))
const capabilityOptions = computed(() => extractCapabilityOptions(selectedCapability.value))

function syncSelectionDefaults(): void {
  if (!spellRows.value.some(s => s.spell_ref === spellRef.value)) {
    spellRef.value = spellRows.value[0]?.spell_ref || ''
  }
  if (!itemRows.value.some(i => itemDockRef(i) === itemKey.value)) {
    itemKey.value = itemDockRef(itemRows.value[0])
  }
  if (!capabilityRows.value.some(c => capRowKey(c) === capabilityKey.value)) {
    capabilityKey.value = capabilityRows.value[0] ? capRowKey(capabilityRows.value[0]) : ''
  }
  if (mode.value === 'spell' && !spellAction.value) {
    mode.value = itemAction.value ? 'item' : 'capability'
  } else if (mode.value === 'item' && !itemAction.value) {
    mode.value = spellAction.value ? 'spell' : 'capability'
  } else if (mode.value === 'capability' && !capabilityRows.value.length) {
    mode.value = spellAction.value ? 'spell' : 'item'
  }
}

async function load(): Promise<void> {
  if (!props.gameKey) return
  try {
    const res = await rulesetGameplayApi.availableActions(props.gameKey)
    const gp = (res.gameplay && typeof res.gameplay === 'object' ? res.gameplay : res) as JsonRecord
    version.value = Number(gp.state_version || 0)
    const raw = (res.available_actions || gp.available_actions || []) as RulesetCombatAction[]
    actions.value = raw.filter(isFieldAction)
    treasureAction.value = raw.find(a => a.type === 'exploration.roll_treasure') || null
    if (!treasureTables.value.some(tb => tb.table_ref === treasureTableRef.value)) {
      treasureTableRef.value = treasureTables.value[0]?.table_ref || ''
    }
    if (!fieldActorOptions.value.some(opt => opt.value === selectedActorId.value)) {
      selectedActorId.value = fieldActorOptions.value.some(opt => opt.value === actorRef.value)
        ? actorRef.value
        : (fieldActorOptions.value[0]?.value || '')
    }
    adjudications.value = Array.isArray(gp.adjudications)
      ? (gp.adjudications as unknown as RulesetAdjudication[])
      : []
    communications.value = readFieldCommunications(gp)
    deadTimes.value = Array.isArray(gp.dead_times) ? (gp.dead_times as unknown as RulesetDeadTime[]) : []
    sceneFacts.value = (gp.scene_facts as unknown as RulesetSceneFacts | undefined) || null
    gmOverride.value = (raw.find(row => row.type === 'gm_spell_override') as unknown as RulesetGmOverrideAction | undefined) || null
    syncSelectionDefaults()
  } catch (err) {
    error.value = errorMessage(err)
  }
}

watch(() => [props.gameKey, props.actorId, props.refreshKey] as const, () => { void load() }, { immediate: true })
watch(selectedActorId, () => { syncSelectionDefaults() })
watch(selectedSpell, spell => {
  const levels = spell?.available_slot_levels || []
  slotLevel.value = levels.find(level => level > 0) ?? levels[0] ?? 0
  ritual.value = Boolean(spell?.ritual_only)
  declarationLabel.value = ''
})
watch(selectedItem, item => {
  const spells = itemSpells(item)
  itemSpellRef.value = spells.length ? itemSpellKey(spells[0]!) : ''
  itemTargetId.value = legalItemTargets.value[0]?.actor_id || ''
})
watch(capabilityOptions, opts => {
  capabilityPayloadVal.value = opts[0]?.value ?? ''
}, { immediate: true })

const canSubmit = computed(() => {
  if (busy.value) return false
  if (mode.value === 'spell') {
    if (!selectedSpell.value) return false
    if (!selectedSpell.value.available_slot_levels.includes(slotLevel.value)) return false
    if (selectedSpell.value.target_count && !selectedSpell.value.adjudication && !targetId.value) return false
    if (selectedSpell.value.adjudication && selectedSpell.value.required_targets && !declarationLabel.value.trim()) return false
    return true
  }
  if (mode.value === 'item') {
    return itemReadyToStage(selectedItem.value, itemTargetId.value, itemSpellRef.value)
  }
  return Boolean(selectedCapability.value && (
    !selectedCapability.value.requires_target
    || !selectedCapability.value.targets?.length
    || targetId.value
  ))
})

async function submit(payload: JsonRecord, onAccepted?: () => void): Promise<void> {
  busy.value = true
  error.value = ''
  needsEncounter.value = false
  try {
    const res = await rulesetGameplayApi.submitIntent(props.gameKey, {
      ...payload,
      intent_id: intentId(),
      expected_version: version.value,
    })
    if (payload.type === 'exploration.roll_treasure') {
      treasureResult.value = extractTreasureRollResult(res)
    }
    onAccepted?.()
    emit('refresh')
    await load()
  } catch (cause) {
    if (cause instanceof ApiError && cause.code === 'hostile_action_requires_combat') {
      needsEncounter.value = true
      error.value = t('fieldHostileNeedsEncounter')
    } else {
      error.value = errorMessage(cause)
    }
  } finally {
    busy.value = false
  }
}

function submitSpell(): void {
  if (!spellAction.value || !selectedSpell.value) return
  void submit(fieldSpellPayload(
    selectedSpell.value, spellAction.value.actor_id, slotLevel.value,
    ritual.value, declarationLabel.value, targetId.value,
  ))
}

function resolveAdjudication(payload: { adjudication_id: string; text: string }): void {
  void submit({
    type: 'spell.adjudication.resolve',
    adjudication_id: payload.adjudication_id,
    text: payload.text,
  })
}

function submitDeadTime(payload: { target_id: string; dead_minutes: number; note?: string }): void {
  void submit({ type: 'character.death_time.set', target_id: payload.target_id, dead_minutes: payload.dead_minutes, ...(payload.note ? { note: payload.note } : {}) })
}

function submitItem(): void {
  if (!itemAction.value || !selectedItem.value) return
  const chosenSpell = itemSpellFor(selectedItem.value, itemSpellRef.value)
  const payload = itemActivationPayload({
    type: 'activate_item',
    actorId: String(itemAction.value.actor_id || ''),
    itemRef: itemDockRef(selectedItem.value),
    needsTarget: itemTakesTarget(selectedItem.value, itemSpellRef.value),
    targetId: itemTargetId.value,
    spell: chosenSpell?.spell,
    slotLevel: chosenSpell?.slot_level,
  })
  if (payload) void submit(payload)
}

function submitCapability(): void {
  if (!selectedCapability.value) return
  void submit(fieldCapabilityPayload(selectedCapability.value, targetId.value, capabilityPayloadVal.value))
}
function rollTreasure(): void {
  if (!treasureAction.value || !treasureTableRef.value || busy.value) return
  void submit({
    type: 'exploration.roll_treasure',
    actor_id: String(treasureAction.value.actor_id || ''),
    table_ref: treasureTableRef.value,
  })
}
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3" data-testid="field-actions">
    <div class="space-y-0.5">
      <h3 class="text-sm font-bold text-[var(--text-primary)]">{{ t('fieldActionsTitle') }}</h3>
      <p class="text-xs text-[var(--text-muted)]">{{ t('fieldActionsHint') }}</p>
    </div>

    <div v-if="error" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)] flex flex-wrap items-center justify-between gap-2" role="alert">
      <span>{{ error }}</span>
      <DfButton v-if="needsEncounter" size="xs" variant="primary" @click="emit('navigate', 'combat')">
        <Swords class="h-3.5 w-3.5" />
        <span>{{ t('fieldOpenEncounter') }}</span>
      </DfButton>
    </div>

    <p v-if="!actions.length && !treasureTables.length" class="text-xs text-[var(--text-muted)] py-4 text-center">
      {{ t('fieldActionsEmpty') }}
    </p>

    <template v-else-if="actions.length">
      <DfField v-if="isGm && fieldActorOptions.length > 1" :label="t('character')" class="space-y-1">
        <template #default="{ id }">
          <DfSelect
            :id="id"
            v-model="selectedActorId"
            size="xs"
            :options="fieldActorOptions"
            data-testid="field-actor-select"
            class="rounded-lg max-w-xs"
          />
        </template>
      </DfField>
      <div class="flex flex-wrap gap-1.5" role="tablist">
        <button
          v-if="spellAction"
          type="button"
          class="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium cursor-pointer"
          :class="mode === 'spell' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)]' : 'bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[var(--text-secondary)]'"
          @click="mode = 'spell'"
        >
          <Wand2 class="h-3.5 w-3.5" />
          <span>{{ t('fieldActionSpell') }}</span>
        </button>
        <button
          v-if="itemAction"
          type="button"
          class="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium cursor-pointer"
          :class="mode === 'item' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)]' : 'bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[var(--text-secondary)]'"
          @click="mode = 'item'"
        >
          <Backpack class="h-3.5 w-3.5" />
          <span>{{ t('fieldActionItem') }}</span>
        </button>
        <button
          v-if="capabilityRows.length"
          type="button"
          class="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium cursor-pointer"
          :class="mode === 'capability' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)]' : 'bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[var(--text-secondary)]'"
          @click="mode = 'capability'"
        >
          <Sparkles class="h-3.5 w-3.5" />
          <span>{{ t('fieldActionCapability') }}</span>
        </button>
      </div>

      <!-- Field Spell -->
      <div v-if="mode === 'spell' && spellAction" class="space-y-2.5">
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <DfField :label="t('combatSpellLabel')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect :id="id" v-model="spellRef" size="xs" class="rounded-lg">
                <option v-for="row in spellRows" :key="row.spell_ref" :value="row.spell_ref">{{ row.name }} ({{ t('fieldSpellLevelTag', { level: row.level ?? 0 }) }})</option>
              </DfSelect>
            </template>
          </DfField>
          <DfField v-if="selectedSpell?.available_slot_levels.length" :label="t('combatSpellSlotLabel')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect
                :id="id"
                size="xs"
                class="rounded-lg font-mono"
                :model-value="slotLevel"
                @update:model-value="slotLevel = Number($event)"
              >
                <option v-for="lvl in selectedSpell.available_slot_levels" :key="lvl" :value="lvl">
                  {{ lvl === 0 ? t('combatDecisionSlotFree') : `Lv.${lvl}` }}
                </option>
              </DfSelect>
            </template>
          </DfField>
        </div>
        <FieldSpellText :spell="selectedSpell" />
        <label v-if="selectedSpell?.ritual" class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)] cursor-pointer">
          <DfSwitch v-model="ritual" :disabled="Boolean(selectedSpell.ritual_only)" :label="t('fieldRitualCast')" />
          <span>{{ t('fieldRitualCast') }}</span>
        </label>
        <DfField
          v-if="selectedSpell?.adjudication && selectedSpell.required_targets"
          :label="t('fieldAdjudicationDeclarations')"
          class="space-y-1"
        >
          <template #default="{ id }">
            <DfInput
              :id="id"
              v-model="declarationLabel"
              :placeholder="t('fieldAdjudicationDeclarationPlaceholder')"
              class="h-8 text-xs"
            />
          </template>
        </DfField>
        <DfField v-if="selectedSpell?.target_count && !selectedSpell.adjudication" :label="t('rulesetSelectTarget')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="targetId" size="xs" class="rounded-lg">
              <option value="">{{ t('combatNone') }}</option>
              <option v-for="tg in targets" :key="tg.actor_id" :value="tg.actor_id">{{ tg.name || tg.actor_id }}</option>
            </DfSelect>
          </template>
        </DfField>
        <DfButton size="xs" variant="primary" :disabled="!canSubmit" :loading="busy" @click="submitSpell">
          {{ t('rulesetExecuteAction') }}
        </DfButton>
      </div>

      <!-- Field Magic Item -->
      <div v-else-if="mode === 'item' && itemAction" class="space-y-2.5">
        <DfField :label="t('combatItemSelectLabel')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="itemKey" size="xs" class="rounded-lg">
              <option v-for="row in itemRows" :key="itemDockRef(row)" :value="itemDockRef(row)">
                {{ row.name }}
                <template v-if="row.charges !== undefined"> ({{ row.charges }}/{{ row.max_charges ?? row.charges }})</template>
              </option>
            </DfSelect>
          </template>
        </DfField>
        <ItemSpellSelect v-if="selectedItemSpells.length" v-model:spell="itemSpellRef" :spells="selectedItemSpells" />
        <DfField v-if="itemTakesTarget(selectedItem, itemSpellRef)" :label="t('rulesetSelectTarget')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="itemTargetId" size="xs" class="rounded-lg">
              <option value="">{{ t('combatNone') }}</option>
              <option v-for="tg in legalItemTargets" :key="tg.actor_id" :value="tg.actor_id">{{ tg.name || tg.actor_id }}</option>
            </DfSelect>
          </template>
        </DfField>
        <DfButton size="xs" variant="primary" :disabled="!canSubmit" :loading="busy" @click="submitItem">
          {{ t(selectedItem?.action === 'deactivate' ? 'combatDeactivateItemBtn' : 'combatActivateItemBtn') }}
        </DfButton>
      </div>

      <!-- Field Class Capability -->
      <div v-else-if="capabilityRows.length" class="space-y-2.5">
        <DfField :label="t('combatCapabilityLabel')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="capabilityKey" size="xs" class="rounded-lg" data-testid="field-capability-select">
              <option v-for="row in capabilityRows" :key="capRowKey(row)" :value="capRowKey(row)">
                {{ row.label || row.name || row.capability_id }}
              </option>
            </DfSelect>
          </template>
        </DfField>
        <DfField v-if="capabilityOptions.length" :label="t('combatCapabilityOptionLabel')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect :id="id" v-model="capabilityPayloadVal" size="xs" class="rounded-lg">
              <option v-for="opt in capabilityOptions" :key="String(opt.value)" :value="opt.value">{{ opt.label }}</option>
            </DfSelect>
          </template>
        </DfField>
        <DfField
          v-if="selectedCapability?.requires_target && selectedCapability.targets?.length"
          :label="t('rulesetSelectTarget')"
          class="space-y-1"
        >
          <template #default="{ id }">
            <DfSelect :id="id" v-model="targetId" size="xs" class="rounded-lg">
              <option value="">{{ t('combatNone') }}</option>
              <option v-for="tg in selectedCapability.targets" :key="tg.actor_id" :value="tg.actor_id">{{ tg.name || tg.actor_id }}</option>
            </DfSelect>
          </template>
        </DfField>
        <DfButton size="xs" variant="primary" :disabled="!canSubmit" :loading="busy" @click="submitCapability">
          {{ t('rulesetExecuteAction') }}
        </DfButton>
      </div>
    </template>

    <FieldGmPanels
      v-if="isGm" :scene-facts="sceneFacts" :action="gmOverride" :busy="busy" @submit="submit"
    />

    <CombatTreasurePanel
      v-if="isGm && treasureTables.length"
      v-model="treasureTableRef"
      :tables="treasureTables"
      :result="treasureResult"
      :busy="busy"
      @roll="rollTreasure"
    />

    <FieldGmDeadTimes v-if="isGm" :dead-times="deadTimes" :busy="busy" @submit="submitDeadTime" />

    <FieldAdjudications
      :adjudications="adjudications"
      :is-gm="isGm"
      :busy="busy"
      @resolve="resolveAdjudication"
    />

    <FieldCommsPanel
      v-if="showComms"
      :communications="communications"
      :player-actor="actorRef"
      :sending-slots="sendingSlots"
      :bond-slots="bondSlots"
      :is-gm="isGm"
      :busy="busy"
      @submit="submit"
    />
  </section>
</template>
