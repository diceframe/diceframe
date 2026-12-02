<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import GameGlyph, { type GameGlyphName } from '@/components/icons/GameGlyph.vue'
import type { GameDetail } from '@/api/types'
import { useLocale } from '@/composables/useLocale'
import { api } from '@/api/client'
import { useToast } from '@/composables/useToast'

const props = defineProps<{ detail: GameDetail; gameKey: string; selfUid: string; isGm: boolean }>()
const emit = defineEmits<{ changed: [] }>()
const { t } = useLocale()
const toast = useToast()

const ext = computed(() => props.detail.combat_extension || null)
const busy = ref(false)
// Keep target empty until the player explicitly selects one (never silently target self/enemy).
const selectedTarget = ref('')
const actors = ref<Record<string, string>>({})

const ownEntity = computed(() => `player:${props.selfUid}`)
const inActionPhase = computed(() => !props.detail.state || props.detail.state === 'active_action')
const schedulerReady = computed(() => new Set(ext.value?.scheduler?.ready || []))
const schedulerInitialized = computed(() => (
  (ext.value?.scheduler?.participants?.length || 0) > 0
  || Object.keys(ext.value?.scheduler?.gauges || {}).length > 0
  || (ext.value?.scheduler?.ready?.length || 0) > 0
))
const actorOptions = computed(() => {
  const all = ext.value?.entities || []
  const participants = ext.value?.scheduler?.participants || []
  return schedulerInitialized.value && participants.length ? participants : all
})
const defaultGmActor = computed(() => {
  const entities = actorOptions.value
  return entities.includes(ownEntity.value) ? ownEntity.value : entities[0] || ownEntity.value
})
const actorEntity = computed(() => (props.isGm ? actors.value.__gm__ || defaultGmActor.value : ownEntity.value))
const actorEntityProxy = computed({
  get: () => actors.value.__gm__ || defaultGmActor.value,
  set: (value: string) => { actors.value.__gm__ = value },
})
const groupedEntities = computed(() => {
  const players: string[] = []
  const others: string[] = []
  for (const entity of ext.value?.entities || []) {
    if (entity.startsWith('player:')) players.push(entity)
    else others.push(entity)
  }
  return { players, others }
})
const schedulerEntities = computed(() => Array.from(new Set([
  ...(ext.value?.scheduler?.participants || []),
  ...Object.keys(ext.value?.scheduler?.gauges || {}),
  ...(ext.value?.scheduler?.ready || []),
])))
const selectedActorReady = computed(() => (
  !schedulerInitialized.value || schedulerReady.value.has(actorEntity.value)
))

const shownPools = computed<Record<string, Record<string, { current: number; maximum: number | null }>>>(() => {
  if (!ext.value?.pools) return {}
  if (props.isGm) return ext.value.pools
  const own = ext.value.pools[`player:${props.selfUid}`]
  return own ? { [`player:${props.selfUid}`]: own } : {}
})

watch(
  () => ext.value?.entities,
  (entities) => {
    const list = entities || []
    if (selectedTarget.value && selectedTarget.value !== 'self' && !list.includes(selectedTarget.value)) {
      selectedTarget.value = ''
    }
  },
)

function entityLabel(entityId: string): string {
  if (entityId === 'self') return t('combatExtSelf')
  return ext.value?.entity_names?.[entityId] || entityId
}

function pickTarget(targetId: string) {
  if (busy.value || !inActionPhase.value) return
  selectedTarget.value = targetId
}

function poolGlyph(resourceId: string): GameGlyphName {
  const meta = ext.value?.resource_meta?.[resourceId]
  if (meta?.source === 'hp') return 'heart'
  if (meta?.is_shield) return 'shield'
  return 'spell'
}

function poolTone(resourceId: string): string {
  const meta = ext.value?.resource_meta?.[resourceId]
  if (meta?.source === 'hp') return 'tone-hp'
  if (meta?.is_shield) return 'tone-shield'
  return 'tone-resource'
}

function poolPercent(value: { current: number; maximum: number | null }): number {
  if (!value.maximum || value.maximum <= 0) return 100
  return Math.max(0, Math.min(100, Math.round((value.current / value.maximum) * 100)))
}

function actionGlyph(category?: string, kind?: string): GameGlyphName {
  const key = category || kind || ''
  if (key === 'attack') return 'sword'
  if (key === 'shield') return 'shield'
  if (key === 'heal' || key === 'consumable') return 'heal'
  if (key === 'cleanse') return 'cleanse'
  if (key === 'buff') return 'buff'
  if (key === 'tempo') return 'boots'
  return 'spell'
}

function actionTone(category?: string, kind?: string): string {
  const key = category || kind || ''
  if (key === 'attack') return 'tone-attack'
  if (key === 'shield') return 'tone-shield'
  if (key === 'heal' || key === 'consumable') return 'tone-heal'
  if (key === 'buff' || key === 'cleanse') return 'tone-buff'
  if (key === 'tempo') return 'tone-tempo'
  return 'tone-ability'
}

function formatFormulaAmount(amount: unknown): string {
  if (amount == null) return '0'
  if (typeof amount === 'number' || typeof amount === 'string') return String(amount)
  if (typeof amount !== 'object') return String(amount)
  const node = amount as { op?: string; value?: unknown; formula?: unknown; id?: unknown; args?: unknown[]; raw?: unknown }
  if (node.op === 'constant') return String(node.value ?? 0)
  if (node.op === 'dice' && typeof node.formula === 'string') return node.formula
  if (node.op === 'attribute' && typeof node.id === 'string') return node.id
  if ((node.op === 'add' || node.op === 'multiply') && Array.isArray(node.args) && node.args.length === 2) {
    const left = formatFormulaAmount(node.args[0])
    const right = formatFormulaAmount(node.args[1])
    return node.op === 'add' ? `${left} + ${right}` : `${left} × ${right}`
  }
  if (typeof node.raw === 'string') return node.raw
  return JSON.stringify(node)
}

function formatCost(cost: { resource: string; amount: unknown }): string {
  return `${cost.resource} ${formatFormulaAmount(cost.amount)}`
}

function schedulerLabel(kind: string): string {
  if (kind === 'round_robin') return t('combatEditorRoundRobin')
  if (kind === 'initiative') return t('combatEditorInitiative')
  if (kind === 'threshold') return t('combatEditorThreshold')
  return kind
}

async function advanceScheduler() {
  if (busy.value || !inActionPhase.value) return
  busy.value = true
  try {
    const result = await api<{ ok?: boolean; error?: string }>(
      `/games/${encodeURIComponent(props.gameKey)}/combat/scheduler/advance`,
      { method: 'POST' },
    )
    if (result.error || result.ok === false) throw new Error(result.error || t('operationFailed'))
    toast.success(t('combatExtAdvanceDone'))
    emit('changed')
  } catch (e: unknown) {
    toast.error(e instanceof Error ? e.message : String(e || t('operationFailed')))
  } finally {
    busy.value = false
  }
}

async function runAction(actionId: string) {
  if (busy.value || !inActionPhase.value) return
  const target = String(selectedTarget.value || '').trim()
  if (!target) {
    toast.error(t('combatExtSelectTarget'))
    return
  }
  busy.value = true
  try {
    const body: Record<string, unknown> = {
      intent_id: `ce-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      action_id: actionId,
    }
    if (target && target !== 'self') body.target_ids = [target]
    if (props.isGm && actorEntity.value) {
      body.actor_id = actorEntity.value
    }
    const result = await api<{ ok?: boolean; error?: string }>(
      `/games/${encodeURIComponent(props.gameKey)}/combat/action`,
      { method: 'POST', body: JSON.stringify(body) },
    )
    if (result.error || result.ok === false) throw new Error(result.error || t('operationFailed'))
    toast.success(t('combatExtDone'))
    emit('changed')
  } catch (e: unknown) {
    toast.error(e instanceof Error ? e.message : String(e || t('operationFailed')))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section v-if="ext" class="gm-group combat-ext combat-console panel">
    <header class="combat-console-head">
      <h4><i class="df-glyph-badge is-sm tone-danger"><GameGlyph name="sword" :size="14" /></i>{{ t('combatExtTitle') }}</h4>
      <small v-if="!inActionPhase" class="combat-ext-phase-hint">{{ t('combatExtActionPhaseOnly') }}</small>
    </header>

    <!-- 1. Turn & Scheduler Track -->
    <div v-if="ext.scheduler?.kind" class="combat-ext-scheduler">
      <div class="combat-ext-scheduler-head">
        <span class="combat-track-title"><GameGlyph name="hourglass" :size="13" /><strong>{{ t('combatExtScheduler') }}</strong></span>
        <span class="combat-track-kind">{{ schedulerLabel(ext.scheduler.kind) }}</span>
        <button v-if="isGm" type="button" class="combat-advance-btn" :disabled="busy || !inActionPhase" @click="advanceScheduler">{{ t('combatExtAdvance') }}</button>
      </div>
      <div class="combat-scheduler-rail">
        <div v-for="entity in schedulerEntities" :key="entity" class="combat-ext-scheduler-row combat-scheduler-pill" :class="{ ready: schedulerReady.has(entity) }">
          <span class="combat-ready-dot" aria-hidden="true" />
          <strong>{{ entityLabel(entity) }}</strong>
          <span>{{ schedulerReady.has(entity) ? t('combatExtReady') : t('combatExtWaiting') }}</span>
          <small v-if="ext.scheduler.kind === 'threshold'" class="combat-gauge-meta">
            {{ t('combatExtGauge') }} {{ ext.scheduler.gauges?.[entity] ?? 0 }}
            <span class="combat-gauge-bar"><i :style="{ width: `${Math.min(100, Math.max(0, Number(ext.scheduler.gauges?.[entity] ?? 0)))}%` }" /></span>
          </small>
        </div>
      </div>
    </div>

    <!-- 2. Resource Pools with Visual Gauges -->
    <div v-if="Object.keys(shownPools).length" class="combat-pools-grid">
      <div v-for="(pool, entityId) in shownPools" :key="entityId" class="combat-ext-pools combat-entity-pools">
        <strong class="combat-entity-name">{{ entityLabel(entityId) }}</strong>
        <div class="combat-pool-bars">
          <div v-for="(value, resource) in pool" :key="resource" class="combat-ext-pool combat-pool-meter" :class="poolTone(resource)">
            <div class="combat-pool-head">
              <span class="combat-pool-label"><GameGlyph :name="poolGlyph(resource)" :size="12" />{{ resource }}</span>
              <strong>{{ value.current }} / {{ value.maximum ?? '∞' }}</strong>
            </div>
            <div class="combat-pool-track"><i :style="{ width: `${poolPercent(value)}%` }" /></div>
          </div>
        </div>
      </div>
    </div>

    <!-- 3. Actor (GM) & Shared Target Selection Stage -->
    <div class="combat-stage-controls">
      <div v-if="isGm" class="combat-ext-action combat-gm-actor-row">
        <span class="cee-label">{{ t('combatExtActor') }}</span>
        <select v-model="actorEntityProxy">
          <option v-for="entity in actorOptions" :key="entity" :value="entity">{{ ext.entity_names?.[entity] || entity }}</option>
        </select>
      </div>

      <div class="combat-ext-action combat-target-stage">
        <div class="combat-target-head">
          <span class="cee-label">{{ t('combatExtSelectTarget') }}</span>
          <select v-model="selectedTarget" class="combat-target-select" :aria-label="t('combatExtSelectTarget')" :disabled="busy || !inActionPhase">
            <option value="" disabled>{{ t('combatExtSelectTarget') }}</option>
            <option value="self">{{ t('combatExtSelf') }}</option>
            <optgroup v-if="groupedEntities.players.length" :label="t('combatExtPlayers')">
              <option v-for="entity in groupedEntities.players" :key="entity" :value="entity">{{ entityLabel(entity) }}</option>
            </optgroup>
            <optgroup v-if="groupedEntities.others.length" :label="t('combatExtOthers')">
              <option v-for="entity in groupedEntities.others" :key="entity" :value="entity">{{ entityLabel(entity) }}</option>
            </optgroup>
          </select>
        </div>
        <div class="combat-target-pills" role="radiogroup" :aria-label="t('combatExtSelectTarget')">
          <span
            role="radio"
            tabindex="0"
            class="combat-target-pill is-self"
            :class="{ active: selectedTarget === 'self', disabled: busy || !inActionPhase }"
            :aria-checked="selectedTarget === 'self'"
            @click="pickTarget('self')"
            @keydown.enter.space.prevent="pickTarget('self')"
          >
            <GameGlyph name="silhouette" :size="13" />
            <span>{{ t('combatExtSelf') }}</span>
          </span>
          <span
            v-for="entity in groupedEntities.others"
            :key="entity"
            role="radio"
            tabindex="0"
            class="combat-target-pill is-other"
            :class="{ active: selectedTarget === entity, disabled: busy || !inActionPhase }"
            :aria-checked="selectedTarget === entity"
            @click="pickTarget(entity)"
            @keydown.enter.space.prevent="pickTarget(entity)"
          >
            <GameGlyph name="sword" :size="13" />
            <span>{{ entityLabel(entity) }}</span>
          </span>
          <span
            v-for="entity in groupedEntities.players"
            :key="entity"
            role="radio"
            tabindex="0"
            class="combat-target-pill is-player"
            :class="{ active: selectedTarget === entity, disabled: busy || !inActionPhase }"
            :aria-checked="selectedTarget === entity"
            @click="pickTarget(entity)"
            @keydown.enter.space.prevent="pickTarget(entity)"
          >
            <GameGlyph name="shield" :size="13" />
            <span>{{ entityLabel(entity) }}</span>
          </span>
        </div>
      </div>
    </div>

    <!-- 4. Tactical Action Tiles Grid -->
    <div v-if="ext.actions?.length" class="combat-action-grid">
      <button
        v-for="action in ext.actions"
        :key="action.id"
        type="button"
        class="combat-action-tile"
        :class="actionTone(action.category, action.kind)"
        :disabled="busy || !inActionPhase || !selectedActorReady"
        @click="runAction(action.id)"
      >
        <div class="combat-tile-top">
          <span class="combat-tile-icon"><GameGlyph :name="actionGlyph(action.category, action.kind)" :size="16" /></span>
          <strong class="combat-tile-name">{{ action.name }}</strong>
        </div>
        <div v-if="action.costs.length || action.consume_item" class="combat-tile-meta combat-ext-action-meta">
          <small v-if="action.costs.length" class="combat-cost-chip">{{ t('combatExtCosts') }}：{{ action.costs.map(formatCost).join(' · ') }}</small>
          <small v-if="action.consume_item" class="combat-cost-chip is-item"><GameGlyph name="backpack" :size="11" />{{ t('combatExtConsumeItem') }}：{{ action.consume_item.item }} ×{{ action.consume_item.qty }}</small>
        </div>
      </button>
    </div>
  </section>
</template>

<style scoped>
.combat-console {
  display: grid;
  gap: 12px;
}
.combat-console-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--df-border-soft);
}
.combat-console-head h4 {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  padding: 0;
  border: 0;
  font-family: var(--df-font-title);
  font-size: 13px;
  letter-spacing: .03em;
  text-transform: none;
}
.combat-ext-phase-hint {
  color: var(--df-warning, #d39b4d);
  font-size: 12px;
}
.combat-ext-scheduler {
  display: grid;
  gap: 8px;
  padding: 10px;
  border: 1px solid var(--df-border-soft);
  border-radius: 10px;
  background: var(--df-surface-1);
}
.combat-ext-scheduler-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12px;
}
.combat-track-title {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--df-accent-strong);
}
.combat-track-kind {
  color: var(--df-text-muted);
}
.combat-advance-btn {
  margin-left: auto;
}
.combat-scheduler-rail {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.combat-scheduler-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 9px;
  border: 1px solid var(--df-border-soft);
  border-radius: 9px;
  background: var(--df-surface-2);
  font-size: 12px;
}
.combat-scheduler-pill.ready {
  border-color: color-mix(in srgb, var(--df-success) 55%, var(--df-border-soft));
  background: color-mix(in srgb, var(--df-success) 14%, var(--df-surface-2));
}
.combat-ready-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: var(--df-text-muted);
}
.combat-scheduler-pill.ready .combat-ready-dot {
  background: var(--df-success-strong);
}
.combat-gauge-meta {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--df-text-muted);
  font-size: 11px;
}
.combat-gauge-bar {
  display: inline-block;
  width: 40px;
  height: 5px;
  overflow: hidden;
  border-radius: 999px;
  background: var(--df-control-bg);
}
.combat-gauge-bar i {
  display: block;
  height: 100%;
  background: var(--df-accent);
}
.combat-pools-grid {
  display: grid;
  gap: 8px;
}
.combat-entity-pools {
  display: grid;
  gap: 6px;
  padding: 9px 10px;
  border: 1px solid var(--df-border-soft);
  border-radius: 10px;
  background: color-mix(in srgb, var(--df-surface-2) 72%, var(--df-surface-1));
}
.combat-entity-name {
  font-size: 12px;
  color: var(--df-accent-strong);
}
.combat-pool-bars {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 7px;
}
.combat-pool-meter {
  --pool-tone: var(--df-interactive);
  display: grid;
  gap: 4px;
}
.combat-pool-meter.tone-hp { --pool-tone: var(--df-success-strong, #58b38e); }
.combat-pool-meter.tone-shield { --pool-tone: var(--df-interactive-strong, #6ec2eb); }
.combat-pool-meter.tone-resource { --pool-tone: var(--df-accent-strong, #e4c17a); }
.combat-pool-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 11px;
}
.combat-pool-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--pool-tone);
  font-weight: 600;
}
.combat-pool-track {
  height: 5px;
  overflow: hidden;
  border-radius: 999px;
  background: var(--df-control-bg);
}
.combat-pool-track i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--pool-tone);
  transition: width .2s ease;
}
.combat-stage-controls {
  display: grid;
  gap: 8px;
}
.combat-gm-actor-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.combat-gm-actor-row select {
  flex: 1 1 auto;
  min-width: 0;
}
.combat-target-stage {
  display: grid;
  gap: 8px;
  padding: 9px 10px;
  border: 1px solid var(--df-border-soft);
  border-radius: 10px;
  background: var(--df-surface-1);
}
.combat-target-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
}
.combat-target-select {
  max-width: 210px;
  min-width: 120px;
  font-size: 12px;
}
.combat-target-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.combat-target-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 10px;
  border: 1px solid var(--df-border-soft);
  border-radius: 8px;
  background: var(--df-surface-2);
  color: var(--df-text);
  font-size: 12px;
  cursor: pointer;
  user-select: none;
  transition: border-color .16s ease, background .16s ease;
}
.combat-target-pill.disabled {
  opacity: .52;
  cursor: not-allowed;
}
.combat-target-pill.is-other {
  border-color: color-mix(in srgb, var(--df-danger) 35%, var(--df-border-soft));
}
.combat-target-pill.is-player {
  border-color: color-mix(in srgb, var(--df-success) 35%, var(--df-border-soft));
}
.combat-target-pill.active {
  border-color: var(--df-accent-strong);
  background: color-mix(in srgb, var(--df-accent) 18%, var(--df-surface-2));
  color: var(--df-accent-strong);
  box-shadow: 0 0 0 1px var(--df-accent);
}
.combat-action-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: 8px;
}
.combat-action-tile {
  --tile-accent: var(--df-accent);
  display: grid;
  align-content: start;
  gap: 8px;
  padding: 10px 11px;
  text-align: left;
  border: 1px solid var(--df-border-soft);
  border-top: 2.5px solid var(--tile-accent);
  border-radius: 10px;
  background: linear-gradient(180deg, color-mix(in srgb, var(--tile-accent) 10%, var(--df-surface-2)), var(--df-surface-1));
  color: var(--df-text);
  cursor: pointer;
  transition: transform .15s ease, border-color .15s ease, box-shadow .15s ease;
}
.combat-action-tile:hover:not(:disabled) {
  transform: translateY(-2px);
  border-color: var(--tile-accent);
  box-shadow: var(--df-shadow);
}
.combat-action-tile:disabled {
  opacity: .52;
  cursor: not-allowed;
}
.combat-action-tile.tone-attack { --tile-accent: var(--df-danger-strong, #e17a69); }
.combat-action-tile.tone-shield { --tile-accent: var(--df-interactive-strong, #7cc7ed); }
.combat-action-tile.tone-heal { --tile-accent: var(--df-success-strong, #6cc99f); }
.combat-action-tile.tone-buff { --tile-accent: var(--df-accent-strong, #e8c77f); }
.combat-action-tile.tone-tempo { --tile-accent: var(--df-warning, #e0a756); }
.combat-action-tile.tone-ability { --tile-accent: var(--df-accent, #c7a362); }
.combat-tile-top {
  display: flex;
  align-items: center;
  gap: 8px;
}
.combat-tile-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 7px;
  background: color-mix(in srgb, var(--tile-accent) 18%, var(--df-surface-1));
  color: var(--tile-accent);
  flex: none;
}
.combat-tile-name {
  font-size: 13px;
  line-height: 1.25;
}
.combat-tile-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.combat-cost-chip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 6px;
  border-radius: 5px;
  background: var(--df-surface-3);
  color: var(--df-text-secondary);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
</style>
