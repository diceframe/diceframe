<script setup lang="ts">
import { computed, ref } from 'vue'
import type { MapLocation, RulesetGameplayScene } from '@/api/types'
import { errorMessage } from '@/api/client'
import { submitRulesetIntent } from '@/api/rulesets'
import { replaceScene, resumeTravel, revokeScene } from '@/api/travel'
import { useLocale } from '@/composables/useLocale'
import { createManualRollRequest } from '@/features/play/manual-rolls/api'
import { ABILITY_OPTIONS, SKILL_OPTIONS, type CheckOption } from '@/features/play/manual-rolls/checkOptions'
import { createOperationId } from '@/features/play/manual-rolls/useManualRolls'

/**
 * 开放场景卡片（S10 片 ①）。
 *
 * 卡片只读服务端投影 `gameplay.scene`，自己不算任何数：难度与开战门的
 * 拒绝理由来自同一份 `preview_roster`，阵容（`enemies`）由服务端暂存好。
 * 两个动作都复用既有通道——「发起检定」发一条 `manual_rolls` 检定请求，
 * 「进入战斗」提交现有 `combat.start`（mode: sandbox）。玩家视图没有这些
 * 字段也看不到这些按钮：字段在服务端就裁掉了，不是靠这里隐藏。
 */
const props = withDefaults(defineProps<{
  gameKey: string
  scene: RulesetGameplayScene
  isGm?: boolean
  locations?: MapLocation[]
  players?: Array<{ user_id: string; character_name?: string }>
  runId?: string
  stateVersion?: number
  encounterPending?: boolean
}>(), {
  isGm: false,
  locations: () => [],
  players: () => [],
  runId: '',
  stateVersion: 0,
  encounterPending: false,
})

const emit = defineEmits<{ started: []; requested: []; resumed: []; revoked: []; replaced: [] }>()

const { locale, t } = useLocale()

const busy = ref(false)
const failure = ref('')
const notice = ref('')

const revisionReason = ref('')

const checkOpen = ref(false)
const checkKind = ref('')
const checkDc = ref<number | null>(12)
const checkTargets = ref<string[]>([])
const checkError = ref('')

const difficulty = computed(() => (props.isGm ? props.scene.difficulty || null : null))
const warningNames = computed(() => (props.scene.warning?.cues || [])
  .map(cue => `${cue.count} × ${cue.name}`)
  .join(' · '))
const blocked = computed(() => Boolean(difficulty.value?.blocked))
const unpricedNames = computed(() => difficulty.value?.unpriced || [])
const canFight = computed(() => props.isGm
  && !props.encounterPending
  && Boolean(props.scene.enemies?.length))
// Revoke/replace apply only to an open random scene; an authored or preset
// scene has no row to re-roll and keeps its own lifecycle.
const canRevise = computed(() => props.isGm && String(props.scene.source || '').startsWith('random:'))

function placeName(reference: string): string {
  const found = props.locations.find(item => String(item.id ?? item.name ?? '') === reference)
  return found?.name || reference
}

function tierLabel(value: string): string {
  const key = String(value || '').trim().toLowerCase()
  if (key === 'low') return t('sceneCardTierLow')
  if (key === 'moderate') return t('sceneCardTierModerate')
  if (key === 'high') return t('sceneCardTierHigh')
  if (key === 'beyond') return t('sceneCardTierBeyond')
  return key.replaceAll('_', ' ')
}

function optionLabel(item: CheckOption): string {
  return locale.value.startsWith('zh') ? item.zh : item.en
}

function playerName(player: { user_id: string; character_name?: string }): string {
  return player.character_name || player.user_id
}

function toggleTarget(uid: string): void {
  checkTargets.value = checkTargets.value.includes(uid)
    ? checkTargets.value.filter(item => item !== uid)
    : [...checkTargets.value, uid]
}

function openCheck(): void {
  checkOpen.value = true
  checkError.value = ''
  notice.value = ''
  if (!checkTargets.value.length) {
    checkTargets.value = props.players.map(player => player.user_id)
  }
}

async function startCombat(): Promise<void> {
  if (busy.value || blocked.value || !props.scene.enemies?.length) return
  busy.value = true
  failure.value = ''
  notice.value = ''
  try {
    await submitRulesetIntent(props.gameKey, {
      intent_id: `scene-combat:${globalThis.crypto?.randomUUID?.() ?? Date.now()}`,
      type: 'combat.start',
      expected_version: props.stateVersion,
      mode: 'sandbox',
      enemies: props.scene.enemies,
      encounter_instance_id: `wilderness:${props.scene.occurrence_id}`,
    })
    emit('started')
  } catch (cause: unknown) {
    failure.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function resumeJourney(): Promise<void> {
  if (busy.value) return
  busy.value = true
  failure.value = ''
  notice.value = ''
  try {
    const result = await resumeTravel(props.gameKey, {})
    if (!result.ok) {
      failure.value = result.error || t('travelFailed')
      return
    }
    emit('resumed')
  } catch (cause: unknown) {
    failure.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function reviseJourney(action: 'revoke' | 'replace'): Promise<void> {
  if (busy.value) return
  busy.value = true
  failure.value = ''
  notice.value = ''
  try {
    const body: { occurrence_id: string; reason?: string } = {
      occurrence_id: props.scene.occurrence_id,
    }
    const reason = revisionReason.value.trim()
    if (reason) body.reason = reason
    const result = action === 'revoke'
      ? await revokeScene(props.gameKey, body)
      : await replaceScene(props.gameKey, body)
    if (!result.ok) {
      failure.value = result.error || t('travelFailed')
      return
    }
    revisionReason.value = ''
    if (action === 'revoke') emit('revoked')
    else emit('replaced')
  } catch (cause: unknown) {
    failure.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

async function sendCheck(): Promise<void> {
  if (busy.value) return
  const separator = checkKind.value.indexOf(':')
  const kind = separator < 0 ? '' : checkKind.value.slice(0, separator)
  const id = separator < 0 ? '' : checkKind.value.slice(separator + 1)
  if (!kind || !id) {
    checkError.value = t('sceneCardCheckChooseKind')
    return
  }
  const dc = Number(checkDc.value)
  if (!Number.isInteger(dc) || dc < 1 || dc > 100) {
    checkError.value = t('sceneCardCheckDcInvalid')
    return
  }
  if (!checkTargets.value.length) {
    checkError.value = t('sceneCardCheckChooseTarget')
    return
  }
  if (!props.runId) {
    checkError.value = t('sceneCardCheckNoRun')
    return
  }
  busy.value = true
  checkError.value = ''
  try {
    await createManualRollRequest(props.gameKey, {
      operation_id: createOperationId(),
      run_id: props.runId,
      formula: 'd20',
      label: props.scene.title || props.scene.id,
      purpose: 'check',
      target: dc,
      comparison: 'auto',
      target_uids: [...checkTargets.value],
      visibility: 'party',
      check: kind === 'ability'
        ? { ability: id, skill: '', dc }
        : { ability: '', skill: id, dc },
    })
    checkOpen.value = false
    notice.value = t('sceneCardCheckSent')
    emit('requested')
  } catch (cause: unknown) {
    checkError.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="scene-card" data-testid="scene-card" :aria-label="t('sceneCardTitle')">
    <header class="scene-card-head">
      <h4>{{ t('sceneCardTitle') }}</h4>
      <strong v-if="isGm && scene.title" class="scene-card-title">{{ scene.title }}</strong>
    </header>

    <p class="scene-card-premise">{{ scene.premise }}</p>

    <p
      v-if="scene.warning"
      class="scene-card-warning"
      data-testid="scene-card-warning"
      role="note"
    >
      {{ t('sceneCardWarning', { names: warningNames }) }}
    </p>

    <template v-if="scene.present.length">
      <h5>{{ t('sceneCardPresent') }}</h5>
      <ul class="scene-card-present" data-testid="scene-card-present">
        <li v-for="line in scene.present" :key="line.creature_id">
          {{ line.count }} × {{ line.name }}
        </li>
      </ul>
    </template>

    <dl class="scene-card-stop">
      <div>
        <dt>{{ t('sceneCardAt') }}</dt>
        <dd>{{ placeName(scene.at_ref) }}</dd>
      </div>
      <div>
        <dt>{{ t('sceneCardRemaining') }}</dt>
        <dd>{{ t('sceneCardRemainingMinutes', { minutes: scene.remaining_minutes }) }}</dd>
      </div>
      <div v-if="scene.edge?.walked_miles">
        <dt>{{ t('sceneCardEdge') }}</dt>
        <dd>{{ t('sceneCardWalkedMiles', { miles: scene.edge.walked_miles }) }}</dd>
      </div>
    </dl>

    <div v-if="isGm && difficulty" class="scene-card-difficulty" data-testid="scene-card-difficulty">
      <p>
        <span>{{ t('sceneCardDifficulty') }}</span>
        <strong v-if="difficulty.difficulty">{{ tierLabel(difficulty.difficulty) }}</strong>
        <strong v-else>{{ t('sceneCardUnpriced') }}</strong>
        <small v-if="difficulty.xp"> · {{ t('sceneCardXp', { xp: difficulty.xp }) }}</small>
      </p>
      <p v-if="unpricedNames.length" class="scene-card-unpriced" data-testid="scene-card-unpriced">
        {{ t('sceneCardUnpricedNames', { names: unpricedNames.join(' · ') }) }}
      </p>
      <p v-if="difficulty.blocked" class="scene-card-blocked" data-testid="scene-card-blocked" role="status">
        {{ t('sceneCardBlocked', { reasons: difficulty.reasons.join('; ') }) }}
      </p>
    </div>

    <p v-if="isGm && encounterPending" class="scene-card-pending" data-testid="scene-card-pending">
      {{ t('sceneCardPending') }}
    </p>

    <div v-if="isGm" class="scene-card-actions">
      <button
        v-if="canFight"
        type="button"
        class="scene-card-primary"
        data-testid="scene-card-start-combat"
        :disabled="busy || blocked"
        @click="startCombat"
      >
        {{ t('sceneCardStartCombat') }}
      </button>
      <button type="button" data-testid="scene-card-request-check" :disabled="busy" @click="openCheck">
        {{ t('sceneCardRequestCheck') }}
      </button>
      <button type="button" data-testid="scene-card-resume" :disabled="busy" @click="resumeJourney">
        {{ t('sceneCardResume') }}
      </button>
      <template v-if="canRevise">
        <input
          v-model="revisionReason"
          type="text"
          class="scene-card-reason"
          data-testid="scene-card-reason"
          :placeholder="t('sceneCardRevisionReason')"
          :aria-label="t('sceneCardRevisionReason')"
        />
        <button type="button" data-testid="scene-card-revoke" :disabled="busy" @click="reviseJourney('revoke')">
          {{ t('sceneCardRevoke') }}
        </button>
        <button type="button" data-testid="scene-card-replace" :disabled="busy" @click="reviseJourney('replace')">
          {{ t('sceneCardReplace') }}
        </button>
      </template>
    </div>

    <form v-if="isGm && checkOpen" class="scene-card-check" data-testid="scene-card-check" @submit.prevent="sendCheck">
      <label>
        <span>{{ t('sceneCardCheckKind') }}</span>
        <select v-model="checkKind" data-testid="scene-card-check-kind">
          <option value="">{{ t('sceneCardCheckChoose') }}</option>
          <optgroup :label="t('sceneCardCheckAbilities')">
            <option v-for="item in ABILITY_OPTIONS" :key="item.id" :value="`ability:${item.id}`">
              {{ optionLabel(item) }}
            </option>
          </optgroup>
          <optgroup :label="t('sceneCardCheckSkills')">
            <option v-for="item in SKILL_OPTIONS" :key="item.id" :value="`skill:${item.id}`">
              {{ optionLabel(item) }}
            </option>
          </optgroup>
        </select>
      </label>
      <label>
        <span>DC</span>
        <input v-model.number="checkDc" type="number" min="1" max="100" data-testid="scene-card-check-dc" />
      </label>
      <fieldset v-if="players.length">
        <legend>{{ t('sceneCardCheckTargets') }}</legend>
        <label v-for="player in players" :key="player.user_id" class="scene-card-target">
          <input
            type="checkbox"
            :checked="checkTargets.includes(player.user_id)"
            @change="toggleTarget(player.user_id)"
          />
          <span>{{ playerName(player) }}</span>
        </label>
      </fieldset>
      <div class="scene-card-actions">
        <button type="submit" class="scene-card-primary" data-testid="scene-card-check-submit" :disabled="busy">
          {{ t('sceneCardCheckSubmit') }}
        </button>
        <button type="button" @click="checkOpen = false">{{ t('sceneCardCancel') }}</button>
      </div>
    </form>

    <p v-if="checkError" class="scene-card-error" role="alert">{{ checkError }}</p>
    <p v-if="notice" class="scene-card-notice" role="status">{{ notice }}</p>
    <p v-if="failure" class="scene-card-error" role="alert">{{ failure }}</p>
  </section>
</template>

<style scoped>
.scene-card {
  display: grid;
  gap: 10px;
  padding: 12px;
  border: 1px solid var(--df-border-soft);
  border-radius: 10px;
  background: var(--df-surface-1);
  min-width: 0;
}
.scene-card-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}
.scene-card-head h4,
.scene-card h5 {
  margin: 0;
  font-size: 0.9rem;
}
.scene-card h5 {
  font-size: 0.78rem;
  color: var(--df-text-muted);
}
.scene-card-title {
  font-size: 0.82rem;
  color: var(--df-text-secondary);
}
.scene-card-premise {
  margin: 0;
  font-size: 0.85rem;
  line-height: 1.55;
}
.scene-card-warning {
  margin: 0;
  padding: 6px 8px;
  border-left: 3px solid var(--df-warning);
  border-radius: 6px;
  background: color-mix(in srgb, var(--df-warning) 10%, var(--df-surface-2));
  color: var(--df-text-primary);
  font-size: 0.82rem;
  line-height: 1.5;
}
.scene-card-present {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: 0.82rem;
}
.scene-card-present li {
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--df-surface-2);
  border: 1px solid var(--df-border-soft);
}
.scene-card-stop {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  margin: 0;
  font-size: 0.78rem;
}
.scene-card-stop div {
  display: flex;
  gap: 4px;
}
.scene-card-stop dt {
  color: var(--df-text-muted);
}
.scene-card-stop dd {
  margin: 0;
}
.scene-card-difficulty {
  display: grid;
  gap: 4px;
  padding: 8px;
  border-radius: 8px;
  background: var(--df-surface-2);
  font-size: 0.78rem;
}
.scene-card-difficulty p {
  margin: 0;
}
.scene-card-difficulty span {
  color: var(--df-text-muted);
  margin-right: 4px;
}
.scene-card-blocked,
.scene-card-unpriced,
.scene-card-pending {
  margin: 0;
  font-size: 0.78rem;
  color: var(--df-text-secondary);
}
.scene-card-blocked {
  color: var(--df-danger-strong);
}
.scene-card-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.scene-card-actions button {
  display: inline-flex;
  align-items: center;
  min-height: 30px;
  padding: 4px 12px;
  border: 1px solid var(--df-border-soft);
  border-radius: 8px;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 0.78rem;
  cursor: pointer;
}
.scene-card-primary {
  border-color: var(--df-interactive);
  background: color-mix(in srgb, var(--df-interactive) 14%, var(--df-surface-1));
  color: var(--df-interactive-strong);
}
.scene-card-actions button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.scene-card-reason {
  flex: 1 1 140px;
  min-width: 0;
  min-height: 30px;
  padding: 4px 8px;
  border: 1px solid var(--df-border-soft);
  border-radius: 8px;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 0.78rem;
}
.scene-card-check {
  display: grid;
  gap: 8px;
  padding: 8px;
  border: 1px solid var(--df-border-soft);
  border-radius: 8px;
  font-size: 0.78rem;
}
.scene-card-check label {
  display: grid;
  gap: 2px;
}
.scene-card-check select,
.scene-card-check input[type='number'] {
  font: inherit;
  padding: 2px 4px;
  max-width: 100%;
}
.scene-card-check fieldset {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  margin: 0;
  padding: 6px 8px;
  border: 1px solid var(--df-border-soft);
}
.scene-card-target {
  display: inline-flex !important;
  align-items: center;
  gap: 4px;
}
.scene-card-error {
  margin: 0;
  font-size: 0.78rem;
  color: var(--df-danger-strong);
}
.scene-card-notice {
  margin: 0;
  font-size: 0.78rem;
  color: var(--df-text-secondary);
}
</style>
