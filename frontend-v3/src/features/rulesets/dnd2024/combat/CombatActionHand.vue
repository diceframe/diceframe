<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowLeft, Shield, Sparkles, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import CombatActionCardFace from './CombatActionCardFace.vue'
import CombatCapabilityPane from './CombatCapabilityPane.vue'
import CombatHandAttackAim from './CombatHandAttackAim.vue'
import CombatItemPanel from './CombatItemPanel.vue'
import CombatMoveDock from './CombatMoveDock.vue'
import CombatSpecialActionsPane from './CombatSpecialActionsPane.vue'
import CombatSpellPane from './CombatSpellPane.vue'
import EnemySpellcastingPane from './EnemySpellcastingPane.vue'
import {
  buildCombatActionCards,
  cardForDockTab,
  type CombatActionCard,
  type CombatDockTab,
} from './combatActionCards'
import type { BattleToken } from './battleView'
import type { GridCombat, PlaceableArea } from './useGridCombat'
import type { TeleportCast } from './useTeleportCast'
import type {
  RulesetCombatAction,
  RulesetCombatActor,
  RulesetSceneObject,
} from '@/features/rulesets/contracts/playContract'

const props = defineProps<{
  gameKey: string
  stateVersion: number
  actions: RulesetCombatAction[]
  currentActor: RulesetCombatActor | null
  economy?: { action?: boolean; bonus_action?: boolean; reaction?: boolean; movement?: number }
  tokens: BattleToken[]
  grid: GridCombat
  teleport?: TeleportCast
  sceneObjects?: RulesetSceneObject[]
  targetId: string
  distanceToTarget: number
  busy?: boolean
  floating?: boolean
  compact?: boolean
  attackTargets: RulesetCombatActor[]
  familiarTargets: RulesetCombatActor[]
  specialActions: RulesetCombatAction[]
  capabilityActions: RulesetCombatAction[]
}>()

const activeTab = defineModel<CombatDockTab>('tab', { required: true })
const spellRef = defineModel<string>('spellRef', { required: true })
const castOriginId = defineModel<string>('castOriginId', { required: true })
const moveDistance = defineModel<number>('moveDistance', { required: true })

const emit = defineEmits<{
  stage: [payload: JsonRecord]
  'update:targetId': [id: string]
  'preview-affected': [ids: string[]]
  'enemy-placeable': [value: PlaceableArea | null]
  'capability-placeable': [value: PlaceableArea | null]
}>()

const { t } = useAppLocale()
const selectedCardId = ref('')
const userClosed = ref(false)

const cards = computed<CombatActionCard[]>(() => buildCombatActionCards({
  actions: props.actions,
  economy: props.economy,
  currentActor: props.currentActor,
  tokens: props.tokens,
  distanceToTarget: props.distanceToTarget,
  t,
}))

const selectedCard = computed<CombatActionCard | null>(() => (
  cards.value.find(c => c.id === selectedCardId.value) || null
))

const spellAction = computed(() => props.actions.find(r => r.type === 'cast_spell') || null)
const enemyCastingAction = computed(() => props.actions.find(r => r.type === 'spellcasting') || null)
const moveAction = computed(() => props.actions.find(r => r.type === 'move') || null)
const itemAction = computed(() => props.actions.find(r => r.type === 'activate_item') || null)

const isAttackCard = computed(() => {
  const kind = selectedCard.value?.kind
  return kind === 'weapon_attack' || kind === 'light_attack' || kind === 'cleave' || kind === 'familiar_attack'
})

// Keep hand selection aligned when the server changes available actions or the stage switches tab.
watch(cards, (list) => {
  if (selectedCardId.value && list.some(c => c.id === selectedCardId.value)) return
  if (selectedCardId.value && !list.some(c => c.id === selectedCardId.value)) {
    selectedCardId.value = ''
  }
  if (!userClosed.value) {
    const matched = cardForDockTab(list, activeTab.value)
    if (matched && (matched.kind === 'group_enemy_spells' || matched.kind === 'group_features' || matched.kind === 'group_special' || matched.kind === 'group_spells')) {
      selectedCardId.value = matched.id
    }
  }
}, { immediate: true })

watch(activeTab, (tab) => {
  const matched = cardForDockTab(cards.value, tab)
  if (!matched) return
  if (selectedCard.value?.dockTab !== tab) {
    selectedCardId.value = matched.id
    userClosed.value = false
  }
})

function onPickCard(card: CombatActionCard): void {
  if (card.kind === 'end_turn') {
    if (card.disabled || props.busy || !card.action) return
    emit('stage', { type: 'end_turn', actor_id: card.action.actor_id })
    return
  }
  if (selectedCardId.value === card.id) {
    closeAim()
    return
  }
  selectedCardId.value = card.id
  userClosed.value = false
  if (card.dockTab && activeTab.value !== card.dockTab) {
    activeTab.value = card.dockTab
  }
}

function closeAim(): void {
  selectedCardId.value = ''
  userClosed.value = true
  emit('preview-affected', [])
}

function stageSimple(row: RulesetCombatAction): void {
  if (row.available === false || props.busy) return
  emit('stage', {
    type: row.type,
    actor_id: row.actor_id,
    ...(row.action_id ? { action_id: row.action_id } : {}),
  })
}

function stageMove(): void {
  if (!moveAction.value) return
  if (props.grid.isGrid) {
    props.grid.stageMove()
    return
  }
  if (!moveDistance.value) return
  emit('stage', {
    type: 'move',
    actor_id: moveAction.value.actor_id,
    distance: Number(moveDistance.value),
  })
}

function basicActionLabel(row: RulesetCombatAction): string {
  const type = String(row.type || '')
  let base = type
  if (type === 'dash') base = t('combatDash')
  else if (type === 'dodge') base = t('combatDodge')
  else if (type === 'disengage') base = t('combatDisengage')
  else if (type === 'hide') base = t('combatHide')
  return row.cost === 'bonus_action' ? `${base} · ${t('combatBonusEcon')}` : base
}

function cardOffset(index: number): number {
  const len = cards.value.length
  if (len <= 1) return 0
  return index - (len - 1) / 2
}

const fanStepDeg = computed(() => {
  const len = cards.value.length
  if (len <= 3) return 0
  return Math.max(1.2, Math.min(2.6, 16 / len))
})
</script>

<template>
  <div class="relative space-y-1.5 md:space-y-2" data-testid="combat-action-hand">
    <!-- Contextual Aim / Group Drawer floating cleanly above the hand.
         On mobile (<md) this replaces the hand row cleanly so combat stage stays visible. -->
    <Transition name="hand-aim">
      <div
        v-if="selectedCard"
        class="rounded-2xl p-2.5 sm:p-3 space-y-2 max-h-[44dvh] md:max-h-[36dvh] overflow-y-auto"
        :class="floating
          ? 'df-liquid-glass border border-[var(--accent-border)]'
          : 'border border-[var(--accent-border)] bg-[var(--bg-surface-1)] shadow-lg'"
        data-testid="hand-aim-bar"
      >
        <div class="flex items-center justify-between gap-2 pb-1.5 border-b border-[var(--border-subtle)]">
          <div class="flex items-center gap-1.5 min-w-0">
            <DfButton
              size="xs"
              variant="ghost"
              class="md:hidden h-7 px-1.5 rounded-lg shrink-0 text-[var(--text-secondary)]"
              :aria-label="t('combatHandBackToCards')"
              data-testid="hand-aim-back"
              @click="closeAim"
            >
              <ArrowLeft class="h-3.5 w-3.5" aria-hidden="true" />
              <span class="text-[11px]">{{ t('combatHandBackToCards') }}</span>
            </DfButton>
            <span class="text-xs font-bold text-[var(--accent-strong)] truncate">{{ selectedCard.title }}</span>
            <span v-if="selectedCard.subtitle" class="text-[11px] font-mono text-[var(--text-muted)] truncate">
              {{ selectedCard.subtitle }}
            </span>
            <span v-if="selectedCard.hitBonusText" class="hidden sm:inline text-[11px] font-mono text-[var(--text-secondary)] shrink-0">
              {{ selectedCard.hitBonusText }}
            </span>
          </div>
          <DfButton
            size="icon"
            variant="ghost"
            class="hidden md:inline-flex h-7 w-7 rounded-lg shrink-0"
            :aria-label="t('close')"
            data-testid="hand-aim-close"
            @click="closeAim"
          >
            <X class="h-3.5 w-3.5" aria-hidden="true" />
          </DfButton>
        </div>

        <!-- Disabled Reason Notice (keeps card readable) -->
        <div
          v-if="selectedCard.disabled && selectedCard.disabledReason"
          class="rounded-lg border border-[var(--danger)]/35 bg-[var(--danger-soft)] px-2.5 py-1.5 text-xs text-[var(--danger)]"
          data-testid="hand-aim-disabled-reason"
        >
          {{ selectedCard.disabledReason }}
        </div>

        <!-- Weapon / Light / Cleave / Familiar Attack Aim -->
        <CombatHandAttackAim
          v-if="isAttackCard"
          :card="selectedCard"
          :current-actor="currentActor"
          :tokens="tokens"
          :cell-size="grid.cellSize"
          :targets="attackTargets"
          :familiar-targets="familiarTargets"
          :target-id="targetId"
          :distance-to-target="distanceToTarget"
          :busy="busy"
          @stage="emit('stage', $event)"
          @update:target-id="emit('update:targetId', $event)"
        />

        <!-- Simple / Urgent Single Card Confirm -->
        <div v-else-if="selectedCard.kind === 'simple' && selectedCard.action" class="flex flex-wrap items-center justify-between gap-2.5">
          <p class="text-xs text-[var(--text-secondary)]">
            {{ selectedCard.summary }}
          </p>
          <DfButton
            size="sm"
            :variant="selectedCard.urgent ? 'danger' : 'primary'"
            :disabled="busy || selectedCard.disabled"
            :loading="busy"
            :data-testid="`combat-simple-${selectedCard.action.type}${selectedCard.action.cost === 'bonus_action' ? '-bonus' : ''}`"
            @click="stageSimple(selectedCard.action)"
          >
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('rulesetExecuteAction') }}</span>
          </DfButton>
        </div>

        <!-- Folded Basic Actions Group -->
        <div v-else-if="selectedCard.kind === 'group_basic' && selectedCard.groupActions?.length" class="flex flex-wrap gap-2">
          <DfButton
            v-for="(row, idx) in selectedCard.groupActions"
            :key="`${row.type}:${String(row.action_id || row.cost || idx)}`"
            size="xs"
            variant="outline"
            :disabled="busy || row.available === false"
            :title="row.unavailable_reason ? String(row.unavailable_reason) : undefined"
            :loading="busy"
            :data-testid="`combat-simple-${row.type}${row.cost === 'bonus_action' ? '-bonus' : ''}`"
            @click="stageSimple(row)"
          >
            <Shield class="h-3 w-3" />
            <span>{{ basicActionLabel(row) }}</span>
          </DfButton>
        </div>

        <!-- Full Reused Panes for Complex Groups -->
        <CombatSpellPane
          v-else-if="selectedCard.kind === 'group_spells'"
          v-model:spell-ref="spellRef"
          v-model:cast-origin-id="castOriginId"
          :game-key="gameKey"
          :state-version="stateVersion"
          :spell-action="spellAction"
          :current-actor="currentActor"
          :tokens="tokens"
          :grid="grid"
          :teleport="teleport"
          :scene-objects="sceneObjects || []"
          :busy="busy"
          @stage="emit('stage', $event)"
          @preview-affected="emit('preview-affected', $event)"
        />

        <EnemySpellcastingPane
          v-else-if="selectedCard.kind === 'group_enemy_spells' && enemyCastingAction"
          :action="enemyCastingAction"
          :current-actor="currentActor"
          :tokens="tokens"
          :grid="grid"
          :busy="busy"
          @stage="emit('stage', $event)"
          @placeable-change="emit('enemy-placeable', $event)"
        />

        <CombatMoveDock
          v-else-if="selectedCard.kind === 'move' && moveAction"
          v-model:distance="moveDistance"
          :grid="grid"
          :remaining="Number(moveAction.movement_remaining || 0)"
          :can-stage="grid.isGrid ? Boolean(grid.selectedCell) : Boolean(moveDistance)"
          :busy="busy"
          @stage="stageMove"
        />

        <CombatItemPanel
          v-else-if="selectedCard.kind === 'group_items' && itemAction"
          :action="itemAction"
          :grid-mode="grid.isGrid"
          :busy="busy"
          @stage="emit('stage', $event)"
        />

        <CombatCapabilityPane
          v-else-if="selectedCard.kind === 'group_features' && capabilityActions.length"
          :game-key="gameKey"
          :state-version="stateVersion"
          :actions="capabilityActions"
          :current-actor="currentActor"
          :tokens="tokens"
          :grid="grid"
          :target-id="targetId"
          :busy="busy"
          @stage="emit('stage', $event)"
          @preview-affected="emit('preview-affected', $event)"
          @capability-placeable="emit('capability-placeable', $event)"
        />

        <CombatSpecialActionsPane
          v-else-if="selectedCard.kind === 'group_special' && specialActions.length"
          :actions="specialActions"
          :current-actor="currentActor"
          :target-id="targetId"
          :busy="busy"
          @stage="emit('stage', $event)"
        />
      </div>
    </Transition>

    <!-- Hand Row: Desktop overlapping fan in fullscreen, horizontal compact strip in split-pane/mobile -->
    <div
      v-if="cards.length"
      class="hand-row flex items-end df-no-scrollbar snap-x snap-mandatory"
      :class="[
        compact
          ? 'gap-2 px-1 pt-2 pb-1.5 overflow-x-auto justify-start is-compact'
          : 'gap-2 md:gap-0 px-0.5 md:px-10 pt-2 md:pt-8 pb-1 md:pb-2 overflow-x-auto md:overflow-visible md:justify-center',
        selectedCard ? 'hidden md:flex is-aiming' : 'flex',
        floating ? 'is-floating' : '',
      ]"
      role="group"
      :aria-label="t('combatHandAriaLabel')"
      data-testid="hand-card-row"
    >
      <CombatActionCardFace
        v-for="(card, index) in cards"
        :key="card.id"
        :card="card"
        :selected="selectedCardId === card.id"
        :offset="compact ? 0 : cardOffset(index)"
        :step-deg="compact ? 0 : fanStepDeg"
        :compact="compact"
        @pick="onPickCard"
      />
    </div>
  </div>
</template>

<style scoped>
/* Subtle bottom vignette beneath frameless floating cards (no heavy box) */
.hand-row.is-floating::before {
  content: '';
  position: absolute;
  left: -12px;
  right: -12px;
  bottom: -10px;
  height: 118px;
  background: linear-gradient(
    to top,
    color-mix(in srgb, var(--bg-canvas) 62%, transparent) 0%,
    transparent 100%
  );
  pointer-events: none;
  z-index: -1;
}

/* Dim unselected cards without opacity so overlapping neighbours never bleed through */
.hand-row.is-aiming :deep(.hand-card-face:not(.is-selected):not(:hover)) {
  filter: brightness(0.68) saturate(0.72);
}

.hand-aim-enter-active,
.hand-aim-leave-active {
  transition: opacity 0.16s ease, transform 0.16s ease;
}

.hand-aim-enter-from,
.hand-aim-leave-to {
  opacity: 0;
  transform: translateY(8px);
}

@media (max-width: 767px) {
  .hand-row.is-floating::before {
    height: 92px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .hand-aim-enter-active,
  .hand-aim-leave-active {
    transition: none;
  }

  .hand-aim-enter-from,
  .hand-aim-leave-to {
    transform: none;
  }
}
</style>
