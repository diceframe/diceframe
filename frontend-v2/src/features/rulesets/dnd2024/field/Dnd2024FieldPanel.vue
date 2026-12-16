<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { fetchRulesetAvailableActions, submitRulesetIntent } from '@/api/rulesets'
import type { JsonObject, RulesetCombatAction, RulesetCombatSpell } from '@/api/types'
import { ApiError } from '@/api/client'
import { useLocale } from '@/composables/useLocale'
import { intentId } from '../combat/combatSupport'

const props = defineProps<{
  gameKey: string
  actorId: string
  isGm: boolean
  refreshKey?: number
}>()
const emit = defineEmits<{
  refresh: []
  navigate: [tool: 'campaign' | 'combat']
}>()
const { t } = useLocale()

type FieldMode = 'spell' | 'item' | 'capability'
const FIELD_TYPES = new Set(['cast_spell', 'activate_item', 'class_capability'])
const actorRef = computed(() => props.actorId.startsWith('player:')
  ? props.actorId
  : `player:${props.actorId}`)

const actions = ref<RulesetCombatAction[]>([])
const version = ref(0)
const mode = ref<FieldMode>('spell')
const busy = ref(false)
const error = ref('')
const needsEncounter = ref(false)
const spellRef = ref('')
const slotLevel = ref(0)
const ritual = ref(false)
const targetId = ref('')
const itemRef = ref('')
const itemTargetId = ref('')
const capabilityId = ref('')

function isFieldAction(action: RulesetCombatAction): boolean {
  return FIELD_TYPES.has(String(action.type || ''))
    && String(action.actor_id || '') === actorRef.value
}

async function load(): Promise<void> {
  const response = await fetchRulesetAvailableActions(props.gameKey)
  version.value = Number(response.gameplay?.state_version || 0)
  actions.value = (response.available_actions || []).filter(isFieldAction)
  spellRef.value = spellRows.value[0]?.spell_ref || ''
  itemRef.value = itemRows.value[0]?.item_ref || ''
  capabilityId.value = capabilityRows.value[0]?.capability_id || ''
}

watch(() => props.refreshKey, () => { void load() }, { immediate: true })
watch(() => props.actorId, () => { void load() })

const spellAction = computed(() => actions.value.find(action => action.type === 'cast_spell') || null)
const itemAction = computed(() => actions.value.find(action => action.type === 'activate_item') || null)
const capabilityRows = computed(() => actions.value.filter(action => action.type === 'class_capability'))
const spellRows = computed<RulesetCombatSpell[]>(() => spellAction.value?.spells || [])
const itemRows = computed(() => itemAction.value?.items || [])
const targets = computed(() => (
  (spellAction.value?.targets || itemAction.value?.targets || capabilityRows.value[0]?.targets || [])
))
const selectedSpell = computed(() => spellRows.value.find(row => row.spell_ref === spellRef.value) || null)
const selectedItem = computed(() => itemRows.value.find(row => row.item_ref === itemRef.value) || null)
const selectedCapability = computed(() => capabilityRows.value.find(
  row => row.capability_id === capabilityId.value,
) || null)

watch(spellRef, () => {
  slotLevel.value = selectedSpell.value?.available_slot_levels?.[0] ?? 0
  ritual.value = Boolean(selectedSpell.value?.ritual_only)
})
watch(targets, () => {
  if (!targets.value.some(target => target.actor_id === targetId.value)) targetId.value = ''
})
watch(itemRef, () => {
  itemTargetId.value = ''
})

const canSubmit = computed(() => {
  if (busy.value) return false
  if (mode.value === 'spell') {
    if (!selectedSpell.value) return false
    if (!selectedSpell.value.available_slot_levels.includes(slotLevel.value)) return false
    if (selectedSpell.value.target_count && !targetId.value) return false
    return true
  }
  if (mode.value === 'item') {
    return Boolean(selectedItem.value && (
      selectedItem.value.target !== 'ally' || itemTargetId.value
    ))
  }
  return Boolean(selectedCapability.value && (
    !selectedCapability.value.requires_target || !selectedCapability.value.targets?.length
    || targetId.value
  ))
})

function capabilityExtras(action: RulesetCombatAction): JsonObject {
  const payload = action.payload
  if (!payload || !Array.isArray(payload.options) || !payload.options.length) return {}
  const first = payload.options[0]
  const value = first && typeof first === 'object' && 'ref' in first
    ? (first as { ref: string }).ref
    : first
  return value === undefined ? {} : { [payload.field]: value }
}

async function submit(payload: JsonObject): Promise<void> {
  busy.value = true
  error.value = ''
  needsEncounter.value = false
  try {
    await submitRulesetIntent(props.gameKey, {
      ...payload,
      intent_id: intentId(),
      expected_version: version.value,
    })
    emit('refresh')
    await load()
  } catch (cause: unknown) {
    if (cause instanceof ApiError && cause.code === 'hostile_action_requires_combat') {
      needsEncounter.value = true
      error.value = t('fieldHostileNeedsEncounter')
    } else {
      error.value = cause instanceof Error ? cause.message : String(cause)
    }
  } finally {
    busy.value = false
  }
}

function submitSpell(): void {
  const action = spellAction.value
  const spell = selectedSpell.value
  if (!action || !spell) return
  const asRitual = ritual.value && Boolean(spell.ritual)
  void submit({
    type: 'cast_spell',
    actor_id: action.actor_id,
    spell_ref: spell.spell_ref,
    slot_level: asRitual ? 0 : Number(slotLevel.value),
    target_ids: targetId.value ? [targetId.value] : [],
    ...(asRitual ? { ritual: true } : {}),
  })
}

function submitItem(): void {
  const action = itemAction.value
  const item = selectedItem.value
  if (!action || !item) return
  void submit({
    type: 'activate_item',
    actor_id: action.actor_id,
    item_ref: item.item_ref,
    ...(item.target === 'ally' ? { target_id: itemTargetId.value } : {}),
  })
}

function submitCapability(): void {
  const action = selectedCapability.value
  if (!action) return
  void submit({
    type: 'class_capability',
    actor_id: action.actor_id,
    capability_id: action.capability_id,
    ...(targetId.value ? { target_id: targetId.value } : {}),
    ...capabilityExtras(action),
  })
}
</script>

<template>
  <section class="field-actions" data-testid="field-actions" :data-action-count="actions.length" :aria-label="t('fieldActionsTitle')">
    <header class="field-actions__head">
      <h3>{{ t('fieldActionsTitle') }}</h3>
      <p>{{ t('fieldActionsHint') }}</p>
    </header>
    <p v-if="error" class="field-actions__error" role="alert" data-testid="field-error">{{ error }}</p>
    <button
      v-if="needsEncounter"
      type="button"
      class="field-actions__encounter"
      data-testid="field-open-encounter"
      @click="emit('navigate', 'campaign')"
    >{{ t('fieldOpenEncounter') }}</button>
    <p v-if="!actions.length" class="field-actions__empty">{{ t('fieldActionsEmpty') }}</p>
    <template v-else>
      <div class="field-actions__modes" role="tablist">
        <button v-if="spellAction" type="button" :class="{ active: mode === 'spell' }" @click="mode = 'spell'">{{ t('fieldActionSpell') }}</button>
        <button v-if="itemAction" type="button" :class="{ active: mode === 'item' }" @click="mode = 'item'">{{ t('fieldActionItem') }}</button>
        <button v-if="capabilityRows.length" type="button" :class="{ active: mode === 'capability' }" @click="mode = 'capability'">{{ t('fieldActionCapability') }}</button>
      </div>

      <div v-if="mode === 'spell' && spellAction" class="field-actions__panel" data-testid="field-spell-panel">
        <label>{{ t('fieldSelectSpell') }}
          <select v-model="spellRef" data-testid="field-spell-select">
            <option v-for="row in spellRows" :key="row.spell_ref" :value="row.spell_ref">{{ row.name }}</option>
          </select>
        </label>
        <label v-if="selectedSpell?.available_slot_levels.length" >{{ t('fieldSlot') }}
          <select v-model.number="slotLevel" data-testid="field-slot-select">
            <option v-for="level in selectedSpell.available_slot_levels" :key="level" :value="level">{{ level }}</option>
          </select>
        </label>
        <label v-if="selectedSpell?.ritual" class="field-actions__check">
          <input v-model="ritual" type="checkbox" data-testid="field-ritual-check" :disabled="Boolean(selectedSpell.ritual_only)" />
          {{ t('fieldRitual') }}
        </label>
        <label v-if="selectedSpell?.target_count">{{ t('fieldTarget') }}
          <select v-model="targetId" data-testid="field-target-select">
            <option value="">{{ t('fieldNoTarget') }}</option>
            <option v-for="target in targets" :key="target.actor_id" :value="target.actor_id">{{ target.name || target.actor_id }}</option>
          </select>
        </label>
        <button type="button" data-testid="field-spell-submit" :disabled="!canSubmit" @click="submitSpell">{{ t('fieldSubmit') }}</button>
      </div>

      <div v-else-if="mode === 'item' && itemAction" class="field-actions__panel" data-testid="field-item-panel">
        <label>{{ t('fieldSelectItem') }}
          <select v-model="itemRef" data-testid="field-item-select">
            <option v-for="row in itemRows" :key="row.item_ref" :value="row.item_ref">{{ row.name }}</option>
          </select>
        </label>
        <label v-if="selectedItem?.target === 'ally'">{{ t('fieldTarget') }}
          <select v-model="itemTargetId" data-testid="field-item-target-select">
            <option value="">{{ t('fieldNoTarget') }}</option>
            <option v-for="target in targets" :key="target.actor_id" :value="target.actor_id">{{ target.name || target.actor_id }}</option>
          </select>
        </label>
        <button type="button" data-testid="field-item-submit" :disabled="!canSubmit" @click="submitItem">{{ t('fieldSubmit') }}</button>
      </div>

      <div v-else-if="capabilityRows.length" class="field-actions__panel" data-testid="field-capability-panel">
        <label>{{ t('fieldSelectCapability') }}
          <select v-model="capabilityId" data-testid="field-capability-select">
            <option v-for="row in capabilityRows" :key="row.capability_id" :value="row.capability_id">{{ row.label }}</option>
          </select>
        </label>
        <label v-if="selectedCapability?.requires_target && selectedCapability.targets?.length">{{ t('fieldTarget') }}
          <select v-model="targetId" data-testid="field-capability-target-select">
            <option value="">{{ t('fieldNoTarget') }}</option>
            <option v-for="target in selectedCapability.targets" :key="target.actor_id" :value="target.actor_id">{{ target.name || target.actor_id }}</option>
          </select>
        </label>
        <button type="button" data-testid="field-capability-submit" :disabled="!canSubmit" @click="submitCapability">{{ t('fieldSubmit') }}</button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.field-actions { display: grid; gap: 10px; min-width: 0; }
.field-actions__head h3 { margin: 0; font-size: 1rem; }
.field-actions__head p { margin: 4px 0 0; color: var(--df-text-muted); font-size: 0.85rem; }
.field-actions__modes { display: flex; flex-wrap: wrap; gap: 6px; }
.field-actions__modes button.active { border-color: var(--df-accent); }
.field-actions__panel { display: grid; gap: 8px; }
.field-actions__panel label { display: grid; gap: 4px; font-size: 0.85rem; }
.field-actions__check { display: flex !important; align-items: center; gap: 6px; }
.field-actions__error { margin: 0; color: var(--df-danger, #b3261e); }
.field-actions__empty { color: var(--df-text-muted); }
.field-actions__encounter { justify-self: start; }
</style>
