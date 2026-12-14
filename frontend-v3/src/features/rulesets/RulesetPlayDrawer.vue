<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  BookOpen,
  Check,
  Crosshair,
  Flame,
  Footprints,
  LayoutGrid,
  Play,
  RefreshCw,
  Sparkles,
  Swords,
  Wand2,
  X,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { errorMessage } from '@/api/client'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import CampaignOverviewCard from './CampaignOverviewCard.vue'
import EncounterPlannerCard from './EncounterPlannerCard.vue'
import GameplayDeclarativeNode from './GameplayDeclarativeNode.vue'
import RestAndAdvancementPanel from './RestAndAdvancementPanel.vue'
import { rulesetsApi, type GameplayResponse, type JsonRecord } from './api'

const props = defineProps<{
  open: boolean
  gameKey: string
  players: PlayerSeat[]
  activeUserId: string
  initialTab?: 'panels' | 'combat' | 'campaign' | 'rest'
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  refresh: []
  'gameplay-updated': [gameplay: JsonRecord | null]
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const activeTab = ref<'panels' | 'combat' | 'campaign' | 'rest'>('combat')
const loading = ref(false)
const busy = ref(false)
const gameplayRes = ref<GameplayResponse | null>(null)
const loadNotice = ref('')

// Encounter Prep state
const selectedPresetId = ref('')
const aiProposal = ref<JsonRecord | null>(null)

// Live Combat selections
const selectedWeaponRef = ref('')
const selectedTargetId = ref('')
const selectedSpellRef = ref('')
const selectedSpellSlot = ref(0)
const selectedCapabilityId = ref('')
const moveDistance = ref(15)
const previewResult = ref<JsonRecord | null>(null)

function makeIntentId(): string {
  return globalThis.crypto?.randomUUID?.() || `intent-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

const gameplay = computed<JsonRecord>(() => {
  const res = gameplayRes.value
  if (!res) return {}
  return ((res.gameplay && typeof res.gameplay === 'object' ? res.gameplay : res) as JsonRecord)
})

const stateVersion = computed(() => Number(gameplay.value.state_version ?? 0))

const panels = computed<JsonRecord[]>(() => {
  const raw = gameplay.value.panels || gameplayRes.value?.panels
  return Array.isArray(raw)
    ? (raw.filter(n => n && typeof n === 'object' && typeof (n as JsonRecord).component === 'string') as JsonRecord[])
    : []
})

const combat = computed<JsonRecord | null>(() => {
  const c = gameplay.value.combat || gameplayRes.value?.combat
  return c && typeof c === 'object' ? (c as JsonRecord) : null
})

const combatStatus = computed(() => String(combat.value?.status || ''))
const combatActive = computed(() => combatStatus.value === 'active')

const combatActors = computed<JsonRecord[]>(() => {
  const list = combat.value?.actors
  return Array.isArray(list) ? (list as JsonRecord[]) : []
})

const initiativeActors = computed<JsonRecord[]>(() => {
  const order = Array.isArray(combat.value?.initiative) ? (combat.value?.initiative as string[]) : []
  if (!order.length) return combatActors.value
  const map = new Map(combatActors.value.map(a => [String(a.actor_id || ''), a]))
  return order.map(id => map.get(String(id))).filter((x): x is JsonRecord => Boolean(x))
})

const currentActorId = computed(() => String(combat.value?.current_actor_id || ''))
const economy = computed<JsonRecord>(() => (combat.value?.economy && typeof combat.value.economy === 'object' ? (combat.value.economy as JsonRecord) : {}))

const actionRows = computed<JsonRecord[]>(() => {
  const raw = gameplayRes.value?.available_actions || gameplay.value.available_actions
  return Array.isArray(raw) ? (raw as JsonRecord[]) : []
})

const findAction = (type: string) => actionRows.value.find(r => String(r.type || '') === type) || null
const attackAction = computed(() => findAction('attack'))
const spellAction = computed(() => findAction('cast_spell'))
const moveAction = computed(() => findAction('move'))
const endTurnAction = computed(() => findAction('end_turn'))
const endCombatAction = computed(() => findAction('combat.end'))
const dismissEncounterAction = computed(() => findAction('encounter.dismiss'))
const simpleActions = computed(() =>
  (['dash', 'dodge', 'disengage', 'hide', 'death_save'] as const)
    .map(type => ({ type, row: findAction(type) }))
    .filter(item => Boolean(item.row)),
)
const capabilityRows = computed(() => actionRows.value.filter(r => String(r.type || '') === 'capability'))

const weaponList = computed<JsonRecord[]>(() => {
  const list = attackAction.value?.weapons
  return Array.isArray(list) ? (list as JsonRecord[]) : []
})
const attackTargets = computed<JsonRecord[]>(() => {
  const list = attackAction.value?.targets
  if (Array.isArray(list) && list.length) return list as JsonRecord[]
  return combatActors.value.filter(a => String(a.actor_id || '') !== currentActorId.value && !a.is_dead)
})
const spellList = computed<JsonRecord[]>(() => {
  const list = spellAction.value?.spells
  return Array.isArray(list) ? (list as JsonRecord[]) : []
})
const selectedSpell = computed(() => spellList.value.find(s => String(s.spell_ref || '') === selectedSpellRef.value) || null)

const encounterPresets = computed<JsonRecord[]>(() => {
  const list = gameplay.value.encounter_presets
  return Array.isArray(list) ? (list as JsonRecord[]) : []
})
const presetOptions = computed(() =>
  encounterPresets.value.map(p => ({
    value: String(p.id || ''),
    label: `${String(p.name || p.id)}${p.difficulty ? ` (${p.difficulty})` : ''}`,
  })),
)

const encounterRequest = computed<JsonRecord | null>(() => {
  const r = gameplay.value.encounter_request
  return r && typeof r === 'object' ? (r as JsonRecord) : null
})
const narrativeEnemies = computed<JsonRecord[]>(() => {
  const list = encounterRequest.value?.enemies
  return Array.isArray(list) ? (list as JsonRecord[]) : []
})

const pendingDecisions = computed<JsonRecord[]>(() => {
  const list = combat.value?.pending_decisions || gameplay.value.pending_decisions || gameplayRes.value?.pending_decisions
  return Array.isArray(list) ? (list as JsonRecord[]) : []
})

const recentEvents = computed<JsonRecord[]>(() => {
  const list = gameplay.value.recent_combat_events
  return Array.isArray(list) ? (list as JsonRecord[]).slice(-8).reverse() : []
})

const campaignData = computed<JsonRecord | null>(() => {
  const c = gameplay.value.campaign || gameplayRes.value?.campaign
  return c && typeof c === 'object' ? (c as JsonRecord) : null
})

const targetOptions = computed(() =>
  attackTargets.value.map((c, idx) => ({
    value: String(c.actor_id || c.id || idx),
    label: `${String(c.name || c.actor_id || idx)}${c.hp !== undefined ? ` (HP ${c.hp}/${c.max_hp ?? '?'})` : ''}`,
  })),
)

const weaponOptions = computed(() =>
  weaponList.value.map((w, idx) => ({
    value: String(w.weapon_ref || w.id || idx),
    label: `${String(w.name || w.weapon_ref || w.id)}${w.damage ? ` · ${w.damage}` : ''}`,
  })),
)

const spellOptions = computed(() =>
  spellList.value.map((s, idx) => ({
    value: String(s.spell_ref || idx),
    label: `${String(s.name || s.spell_ref)} (Lv.${s.level ?? 0})`,
  })),
)

const capabilityOptions = computed(() =>
  capabilityRows.value.map((c, idx) => ({
    value: String(c.capability_id || c.id || idx),
    label: String(c.name || c.label || c.capability_id || idx),
  })),
)

function simpleLabel(type: string): string {
  if (type === 'dash') return t('combatDash')
  if (type === 'dodge') return t('combatDodge')
  if (type === 'disengage') return t('combatDisengage')
  if (type === 'hide') return t('combatHide')
  if (type === 'death_save') return t('combatDeathSave')
  return type
}

function syncSelections() {
  if (!selectedPresetId.value && encounterPresets.value.length) {
    selectedPresetId.value = String(encounterPresets.value[0].id || '')
  }
  if (!weaponList.value.some(w => String(w.weapon_ref || w.id) === selectedWeaponRef.value)) {
    selectedWeaponRef.value = String(weaponList.value[0]?.weapon_ref || weaponList.value[0]?.id || '')
  }
  if (!attackTargets.value.some(tg => String(tg.actor_id || tg.id) === selectedTargetId.value)) {
    selectedTargetId.value = String(attackTargets.value[0]?.actor_id || attackTargets.value[0]?.id || '')
  }
  if (!spellList.value.some(s => String(s.spell_ref) === selectedSpellRef.value)) {
    selectedSpellRef.value = String(spellList.value[0]?.spell_ref || '')
  }
  const levels = selectedSpell.value?.available_slot_levels
  if (Array.isArray(levels) && levels.length) {
    selectedSpellSlot.value = Number(levels[0] || 0)
  } else {
    selectedSpellSlot.value = Number(selectedSpell.value?.level || 0)
  }
  if (!capabilityRows.value.some(c => String(c.capability_id || c.id) === selectedCapabilityId.value)) {
    selectedCapabilityId.value = String(capabilityRows.value[0]?.capability_id || capabilityRows.value[0]?.id || '')
  }
}

async function loadAll() {
  if (!props.gameKey) return
  loading.value = true
  loadNotice.value = ''
  try {
    gameplayRes.value = await rulesetsApi.availableActions(props.gameKey)
    emit('gameplay-updated', gameplay.value)
    syncSelections()
  } catch (err) {
    loadNotice.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

async function submitEnvelope(payload: JsonRecord, dryRun = false): Promise<boolean> {
  if (!props.gameKey || busy.value) return false
  busy.value = true
  previewResult.value = null
  try {
    const body: JsonRecord = {
      intent_id: makeIntentId(),
      expected_version: stateVersion.value,
      ...payload,
    }
    if (dryRun) {
      previewResult.value = await rulesetsApi.previewIntent(props.gameKey, body)
      return true
    }
    const res = await rulesetsApi.submitIntent(props.gameKey, body)
    if (res?.ok === false) {
      toast.error(String(res.error || 'Intent rejected'))
      return false
    }
    gameplayRes.value = res
    emit('gameplay-updated', gameplay.value)
    syncSelections()
    emit('refresh')
    return true
  } catch (err) {
    toast.error(errorMessage(err))
    await loadAll()
    return false
  } finally {
    busy.value = false
  }
}

async function runDeclarativeIntent(payload: { name: string; arguments: Record<string, unknown> }) {
  if (!payload.name) return
  await submitEnvelope({ ...payload.arguments, type: payload.name })
}

async function startPresetEncounter() {
  const preset = encounterPresets.value.find(p => String(p.id || '') === selectedPresetId.value)
  if (!preset) return
  const startRow = findAction('combat.start')
  const mode = String((gameplay.value.encounter_access as JsonRecord | undefined)?.mode || '')
  await submitEnvelope({
    type: 'combat.start',
    encounter_preset_id: preset.id,
    ...(startRow?.encounter_instance_id ? { encounter_instance_id: startRow.encounter_instance_id } : {}),
    enemies: preset.enemies,
    ...(mode !== 'story' ? { mode: 'sandbox' } : {}),
  })
}

async function planAiEncounter() {
  if (!props.gameKey || busy.value) return
  busy.value = true
  try {
    const res = await rulesetsApi.planTemporaryEncounter(props.gameKey)
    aiProposal.value = ((res.encounter && typeof res.encounter === 'object' ? res.encounter : res) as JsonRecord)
    toast.success(t('rulesetPlanEncounter'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function startAiEncounter() {
  const enemies = Array.isArray(aiProposal.value?.enemies) ? aiProposal.value?.enemies : []
  if (!enemies.length) return
  const ok = await submitEnvelope({
    type: 'combat.start',
    mode: 'sandbox',
    temporary_encounter: true,
    enemies,
  })
  if (ok) aiProposal.value = null
}

async function confirmNarrativeEncounter() {
  if (!narrativeEnemies.value.length) return
  await submitEnvelope({
    type: 'combat.start',
    mode: 'sandbox',
    enemies: narrativeEnemies.value,
    ...(encounterRequest.value?.encounter_instance_id ? { encounter_instance_id: encounterRequest.value.encounter_instance_id } : {}),
  })
}

async function dismissEncounter() {
  await submitEnvelope({ type: 'encounter.dismiss' })
}

async function executeAttack() {
  const w = weaponList.value.find(item => String(item.weapon_ref || item.id) === selectedWeaponRef.value)
  if (!w || !selectedTargetId.value || !attackAction.value) return
  await submitEnvelope({
    type: 'attack',
    actor_id: attackAction.value.actor_id,
    target_id: selectedTargetId.value,
    ...(w.weapon_ref ? { weapon_ref: w.weapon_ref } : { attack_id: w.id }),
  })
}

async function executeSpell(dryRun = false) {
  if (!selectedSpellRef.value || !spellAction.value) return
  await submitEnvelope({
    type: 'cast_spell',
    actor_id: spellAction.value.actor_id,
    spell_ref: selectedSpellRef.value,
    slot_level: Number(selectedSpellSlot.value || 0),
    target_ids: selectedTargetId.value ? [selectedTargetId.value] : [],
  }, dryRun)
}

async function executeMove(delta: number) {
  if (!moveAction.value) return
  await submitEnvelope({
    type: 'move',
    actor_id: moveAction.value.actor_id,
    distance: delta,
  })
}

async function executeSimple(type: string, row: JsonRecord | null) {
  if (!row) return
  await submitEnvelope({ type, actor_id: row.actor_id })
}

async function executeCapability() {
  const cap = capabilityRows.value.find(c => String(c.capability_id || c.id) === selectedCapabilityId.value)
  if (!cap) return
  await submitEnvelope({
    type: 'capability',
    actor_id: cap.actor_id,
    capability_id: cap.capability_id || cap.id,
    ...(cap.requires_target && selectedTargetId.value ? { target_id: selectedTargetId.value } : {}),
  })
}

async function executeEndTurn() {
  if (!endTurnAction.value) return
  await submitEnvelope({ type: 'end_turn', actor_id: endTurnAction.value.actor_id })
}

async function executeEndCombat() {
  await submitEnvelope({ type: 'combat.end' })
}

async function resolveCombatDecision(dec: JsonRecord, choice: unknown) {
  if (!props.gameKey || busy.value) return
  const decisionId = String(dec.id || dec.decision_id || '')
  if (!decisionId) return
  busy.value = true
  try {
    const res = await rulesetsApi.resolveDecision(props.gameKey, decisionId, {
      intent_id: makeIntentId(),
      expected_version: stateVersion.value,
      choice,
      option_id: choice,
      approved: choice === true || choice === 'approve',
    })
    gameplayRes.value = res
    emit('gameplay-updated', gameplay.value)
    syncSelections()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

watch(() => props.open, (isOpen) => {
  if (isOpen) {
    if (props.initialTab) activeTab.value = props.initialTab
    void loadAll()
  }
})
</script>

<template>
  <DfModal :open="open" :title="t('playRulesetTools')" size="xl" @update:open="emit('update:open', $event)">
    <div class="space-y-4">
      <!-- Tabs + Refresh -->
      <div class="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="tab in ([
              { id: 'combat', label: t('rulesetTabCombat'), icon: Swords },
              { id: 'panels', label: t('rulesetTabPanels'), icon: LayoutGrid },
              { id: 'campaign', label: t('rulesetTabCampaign'), icon: BookOpen },
              { id: 'rest', label: t('rulesetTabRestAdv'), icon: Flame },
            ] as const)"
            :key="tab.id"
            type="button"
            class="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium cursor-pointer transition-colors"
            :class="activeTab === tab.id ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)]' : 'text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)]'"
            @click="activeTab = tab.id"
          >
            <component :is="tab.icon" class="h-3.5 w-3.5" />
            <span>{{ tab.label }}</span>
          </button>
        </div>
        <DfButton size="xs" variant="outline" :loading="loading" @click="loadAll">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('refresh') }}</span>
        </DfButton>
      </div>

      <p v-if="loadNotice" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-4 py-3 text-xs text-[var(--text-secondary)]">
        {{ loadNotice }}
      </p>

      <!-- TAB 1: Authoritative Combat HUD & Encounter Prep -->
      <div v-if="activeTab === 'combat'" class="space-y-4">
        <!-- Pending Combat Decisions (Reaction Spells / Smite / Check Windows) -->
        <div v-if="pendingDecisions.length" class="space-y-2">
          <div
            v-for="(dec, idx) in pendingDecisions"
            :key="String(dec.id || dec.decision_id || idx)"
            class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-4 py-3 flex flex-wrap items-center justify-between gap-2.5"
          >
            <div class="text-xs space-y-0.5">
              <strong class="text-[var(--text-primary)]">{{ dec.title || dec.prompt || dec.kind }}</strong>
              <p v-if="dec.description" class="text-[var(--text-secondary)]">{{ dec.description }}</p>
            </div>
            <div class="flex flex-wrap gap-1.5">
              <template v-if="Array.isArray(dec.options) && dec.options.length">
                <DfButton
                  v-for="(opt, oIdx) in dec.options"
                  :key="oIdx"
                  size="xs"
                  variant="outline"
                  :loading="busy"
                  @click="resolveCombatDecision(dec, typeof opt === 'string' ? opt : (opt as JsonRecord).id || (opt as JsonRecord).value)"
                >
                  {{ typeof opt === 'string' ? opt : (opt as JsonRecord).label || (opt as JsonRecord).name || opt }}
                </DfButton>
              </template>
              <template v-else>
                <DfButton size="xs" variant="primary" :loading="busy" @click="resolveCombatDecision(dec, 'approve')"><Check class="h-3.5 w-3.5" /></DfButton>
                <DfButton size="xs" variant="danger" :loading="busy" @click="resolveCombatDecision(dec, 'reject')"><X class="h-3.5 w-3.5" /></DfButton>
              </template>
            </div>
          </div>
        </div>

        <template v-if="combatActive">
          <!-- Initiative Bar & Action Economy -->
          <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3.5 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex flex-wrap items-center gap-2 text-xs">
                <Swords class="h-4 w-4 text-[var(--accent-strong)]" />
                <strong class="text-[var(--text-primary)]">{{ t('roundLabel', { round: Number(combat?.round || 1) }) }}</strong>
                <span class="px-2 py-0.5 rounded-full text-[11px] font-mono" :class="economy.action ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--bg-surface-1)] text-[var(--text-muted)]'">
                  {{ t('combatActionEcon') }} {{ economy.action ? '1' : '0' }}
                </span>
                <span class="px-2 py-0.5 rounded-full text-[11px] font-mono" :class="economy.bonus_action ? 'bg-[var(--success-soft)] text-[var(--success)]' : 'bg-[var(--bg-surface-1)] text-[var(--text-muted)]'">
                  {{ t('combatBonusEcon') }} {{ economy.bonus_action ? '1' : '0' }}
                </span>
                <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] text-[11px] font-mono text-[var(--accent-strong)]">
                  {{ t('combatMoveEcon') }} {{ Number(economy.movement ?? 0) }} ft
                </span>
              </div>
              <div class="flex items-center gap-1.5">
                <DfButton v-if="endTurnAction" size="xs" variant="primary" :loading="busy" @click="executeEndTurn">
                  <Play class="h-3.5 w-3.5" />
                  <span>{{ t('combatEndTurn') }}</span>
                </DfButton>
                <DfButton v-if="endCombatAction" size="xs" variant="danger" :loading="busy" @click="executeEndCombat">
                  {{ t('combatEndBattle') }}
                </DfButton>
              </div>
            </div>

            <!-- Actors / Combatants Strip (Click to Target) -->
            <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2">
              <button
                v-for="unit in initiativeActors"
                :key="String(unit.actor_id)"
                type="button"
                class="rounded-xl border p-2.5 text-left text-xs transition-all cursor-pointer space-y-1"
                :class="[
                  String(unit.actor_id) === currentActorId
                    ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]'
                    : String(unit.actor_id) === selectedTargetId
                      ? 'border-[var(--info)] bg-[var(--bg-surface-1)]'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--accent-border)]',
                ]"
                @click="selectedTargetId = String(unit.actor_id)"
              >
                <div class="flex items-center justify-between gap-1.5">
                  <strong class="truncate text-[var(--text-primary)]">{{ unit.name || unit.actor_id }}</strong>
                  <span v-if="unit.ac !== undefined" class="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-muted)]">AC {{ unit.ac }}</span>
                </div>
                <div class="flex items-center justify-between text-[11px] font-mono text-[var(--text-secondary)]">
                  <span>HP {{ unit.hp ?? '?' }}/{{ unit.max_hp ?? '?' }}</span>
                  <span v-if="unit.position !== undefined">{{ unit.position }} ft</span>
                </div>
                <div v-if="unit.max_hp" class="h-1.5 rounded-full bg-[var(--bg-surface-3)] overflow-hidden">
                  <div
                    class="h-full rounded-full transition-all"
                    :class="unit.kind === 'enemy' ? 'bg-[var(--danger)]' : 'bg-[var(--success)]'"
                    :style="{ width: `${Math.max(0, Math.min(100, (Number(unit.hp || 0) / Math.max(1, Number(unit.max_hp))) * 100))}%` }"
                  />
                </div>
                <div v-if="(Array.isArray(unit.conditions) && unit.conditions.length) || unit.concentrating" class="flex flex-wrap gap-1 pt-0.5">
                  <span v-if="unit.concentrating" class="px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[10px] text-[var(--accent-strong)]">
                    {{ String(unit.concentrating) }}
                  </span>
                  <span
                    v-for="(cond, cIdx) in (Array.isArray(unit.conditions) ? unit.conditions : []).slice(0, 3)"
                    :key="cIdx"
                    class="px-1.5 py-0.5 rounded bg-[var(--danger-soft)] text-[10px] text-[var(--danger)]"
                  >
                    {{ typeof cond === 'string' ? cond : String((cond as JsonRecord).name || (cond as JsonRecord).id || '') }}
                  </span>
                </div>
              </button>
            </div>
          </div>

          <!-- Target Selector -->
          <div class="flex flex-wrap items-center gap-3">
            <div class="flex items-center gap-1.5 text-xs text-[var(--text-muted)]">
              <Crosshair class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
              <span>{{ t('rulesetSelectTarget') }}</span>
            </div>
            <div class="w-64">
              <DfSelect v-model="selectedTargetId" :options="targetOptions" />
            </div>
          </div>

          <!-- Action Cards: Weapon Attack / Spell / Movement / Simple / Capabilities -->
          <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
            <!-- Weapon Attack -->
            <div v-if="attackAction && weaponOptions.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5">
              <div class="flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)]">
                <Swords class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                <span>{{ t('combatWeaponLabel') }}</span>
              </div>
              <DfSelect v-model="selectedWeaponRef" :options="weaponOptions" />
              <DfButton size="xs" variant="primary" :loading="busy" :disabled="!selectedTargetId" @click="executeAttack">
                {{ t('combatAttackBtn') }}
              </DfButton>
            </div>

            <!-- Cast Spell -->
            <div v-if="spellAction && spellOptions.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5">
              <div class="flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)]">
                <Wand2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                <span>{{ t('combatSpellLabel') }}</span>
              </div>
              <div class="flex gap-2">
                <div class="flex-1"><DfSelect v-model="selectedSpellRef" :options="spellOptions" /></div>
                <input v-model.number="selectedSpellSlot" type="number" min="0" max="9" class="w-16 h-9 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs font-mono">
              </div>
              <div class="flex gap-1.5">
                <DfButton size="xs" variant="primary" :loading="busy" @click="executeSpell(false)">{{ t('combatCastBtn') }}</DfButton>
                <DfButton size="xs" variant="outline" :loading="busy" @click="executeSpell(true)">{{ t('rulesetPreviewAoe') }}</DfButton>
              </div>
            </div>

            <!-- Movement & Simple Actions -->
            <div v-if="moveAction || simpleActions.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5">
              <div class="flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)]">
                <Footprints class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                <span>{{ t('combatMoveEcon') }} & {{ t('combatActionEcon') }}</span>
              </div>
              <div v-if="moveAction" class="flex items-center gap-2">
                <input v-model.number="moveDistance" type="number" step="5" class="w-20 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs font-mono">
                <DfButton size="xs" variant="outline" :loading="busy" @click="executeMove(moveDistance)">{{ t('combatMoveBtn') }} +{{ moveDistance }}ft</DfButton>
                <DfButton size="xs" variant="outline" :loading="busy" @click="executeMove(-moveDistance)">-{{ moveDistance }}ft</DfButton>
              </div>
              <div v-if="simpleActions.length" class="flex flex-wrap gap-1.5">
                <DfButton
                  v-for="item in simpleActions"
                  :key="item.type"
                  size="xs"
                  variant="outline"
                  :loading="busy"
                  @click="executeSimple(item.type, item.row)"
                >
                  {{ simpleLabel(item.type) }}
                </DfButton>
              </div>
            </div>

            <!-- Class Features / Capabilities -->
            <div v-if="capabilityOptions.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5">
              <div class="flex items-center gap-1.5 text-xs font-semibold text-[var(--text-primary)]">
                <Sparkles class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                <span>{{ t('combatCapabilityLabel') }}</span>
              </div>
              <DfSelect v-model="selectedCapabilityId" :options="capabilityOptions" />
              <DfButton size="xs" variant="primary" :loading="busy" @click="executeCapability">{{ t('rulesetExecuteAction') }}</DfButton>
            </div>
          </div>

          <div v-if="previewResult" class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/80 p-3 space-y-1.5 text-xs">
            <div class="flex items-center justify-between gap-2">
              <strong class="text-[var(--accent-strong)]">{{ t('rulesetPreviewAoe') }}</strong>
              <button type="button" class="text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" @click="previewResult = null"><X class="h-3.5 w-3.5" /></button>
            </div>
            <p v-if="previewResult.summary || previewResult.message" class="text-[var(--text-secondary)]">
              {{ previewResult.summary || previewResult.message }}
            </p>
            <div v-if="Array.isArray(previewResult.affected_targets) && previewResult.affected_targets.length" class="flex flex-wrap gap-1.5">
              <span
                v-for="(tg, ti) in (previewResult.affected_targets as unknown[])"
                :key="ti"
                class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[11px]"
              >
                {{ typeof tg === 'string' ? tg : String((tg as JsonRecord).name || (tg as JsonRecord).actor_id || '') }}
              </span>
            </div>
          </div>

          <!-- Recent Combat Event Log -->
          <div v-if="recentEvents.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-1.5">
            <div class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('combatRecentEvents') }}</div>
            <div v-for="(ev, idx) in recentEvents" :key="String(ev.event_id || idx)" class="text-xs text-[var(--text-secondary)] font-mono truncate">
              {{ ev.actor_name ? `${ev.actor_name}: ` : '' }}{{ ev.summary || ev.message || ev.type }}
            </div>
          </div>
        </template>

        <!-- Encounter Prep (No Active Combat) -->
        <div v-else class="space-y-4">
          <!-- Pending Narrative Encounter -->
          <div v-if="narrativeEnemies.length" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-4 space-y-2.5">
            <div class="text-xs font-bold text-[var(--accent-strong)]">{{ t('combatNarrativePending') }}</div>
            <div class="flex flex-wrap gap-1.5 text-xs">
              <span v-for="(en, idx) in narrativeEnemies" :key="idx" class="px-2.5 py-1 rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)]">
                {{ en.name || en.monster_ref || en.id }}
              </span>
            </div>
            <div class="flex gap-2">
              <DfButton size="xs" variant="primary" :loading="busy" @click="confirmNarrativeEncounter">{{ t('combatStartAiEncounter') }}</DfButton>
              <DfButton v-if="dismissEncounterAction" size="xs" variant="ghost" :loading="busy" @click="dismissEncounter">{{ t('combatDismissEncounter') }}</DfButton>
            </div>
          </div>

          <!-- Preset Encounter Picker -->
          <div v-if="presetOptions.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
            <div class="text-xs font-semibold text-[var(--text-primary)]">{{ t('combatPresetEncounter') }}</div>
            <div class="flex flex-wrap items-center gap-2.5">
              <div class="flex-1 min-w-[220px]"><DfSelect v-model="selectedPresetId" :options="presetOptions" /></div>
              <DfButton size="sm" variant="primary" :loading="busy" :disabled="!selectedPresetId" @click="startPresetEncounter">
                <Swords class="h-3.5 w-3.5" />
                <span>{{ t('combatStartPreset') }}</span>
              </DfButton>
            </div>
          </div>

          <!-- AI Temporary Encounter Generator (Structured Visual Card) -->
          <EncounterPlannerCard
            v-if="aiProposal"
            :proposal="aiProposal"
            :busy="busy"
            @start="startAiEncounter"
            @replan="planAiEncounter"
            @dismiss="aiProposal = null"
          />
          <div v-else class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
            <p class="text-xs text-[var(--text-secondary)]">{{ combatStatus === 'ended' ? t('combatEndedBanner') : t('rulesetCombatEmpty') }}</p>
            <DfButton size="sm" variant="outline" :loading="busy" @click="planAiEncounter">
              <Sparkles class="h-3.5 w-3.5" />
              <span>{{ t('rulesetPlanEncounter') }}</span>
            </DfButton>
          </div>
        </div>
      </div>

      <!-- TAB 2: Declarative Ruleset Panels -->
      <div v-else-if="activeTab === 'panels'" class="space-y-3">
        <div v-if="!panels.length" class="py-10 text-center text-xs text-[var(--text-muted)]">
          {{ t('rulesetNoPanels') }}
        </div>
        <div
          v-for="(node, idx) in panels"
          :key="idx"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-4"
        >
          <GameplayDeclarativeNode :node="node" @action="runDeclarativeIntent" />
        </div>
      </div>

      <!-- TAB 3: Campaign & Session 0 -->
      <div v-else-if="activeTab === 'campaign'" class="space-y-3">
        <CampaignOverviewCard v-if="campaignData" :campaign="campaignData" />
        <div v-else class="py-10 text-center text-xs text-[var(--text-muted)]">
          {{ t('noData') }}
        </div>
      </div>

      <!-- TAB 4: Rest, Rituals & Advancement -->
      <RestAndAdvancementPanel
        v-else
        :game-key="gameKey"
        :players="players"
        :active-user-id="activeUserId"
        @refresh="loadAll(); emit('refresh')"
      />
    </div>
  </DfModal>
</template>
