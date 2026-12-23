<script setup lang="ts">
import { computed, ref } from 'vue'
import { AlertTriangle, Compass, Dices, Footprints, RefreshCw, Swords, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { errorMessage } from '@/api/client'
import { rulesetGameplayApi } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetGameplayScene } from '@/features/rulesets/contracts/playContract'

export type { RulesetGameplayScene }

const ABILITY_IDS = ['str', 'dex', 'con', 'int', 'wis', 'cha'] as const
const SKILL_IDS = [
  'acrobatics', 'animal_handling', 'arcana', 'athletics', 'deception', 'history',
  'insight', 'intimidation', 'investigation', 'medicine', 'nature', 'perception',
  'performance', 'persuasion', 'religion', 'sleight_of_hand', 'stealth', 'survival',
] as const

const props = withDefaults(defineProps<{
  gameKey: string
  scene: RulesetGameplayScene
  isGm?: boolean
  locations?: Array<{ id?: string; name?: string }>
  players?: Array<{ user_id: string; character_name?: string; name?: string }>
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

const emit = defineEmits<{
  started: []
  requested: []
  resumed: []
  revoked: []
  replaced: []
}>()

const { t } = useAppLocale()
const busy = ref(false)
const failure = ref('')
const notice = ref('')
const revisionReason = ref('')

const checkOpen = ref(false)
const checkKind = ref('')
const checkDc = ref<number>(12)
const checkTargets = ref<string[]>([])
const checkError = ref('')

const difficulty = computed(() => (props.isGm ? props.scene.difficulty || null : null))
const warningNames = computed(() => (
  (props.scene.warning?.cues || []).map(cue => `${cue.count} × ${cue.name}`).join(' · ')
))
const blocked = computed(() => Boolean(difficulty.value?.blocked))
const unpricedNames = computed(() => difficulty.value?.unpriced || [])
const canFight = computed(() => props.isGm && !props.encounterPending && Boolean(props.scene.enemies?.length))
const canRevise = computed(() => props.isGm && String(props.scene.source || '').startsWith('random:'))

function placeName(refId: string): string {
  const found = props.locations.find(item => String(item.id ?? item.name ?? '') === refId)
  return found?.name || refId
}

function tierLabel(value: string): string {
  const key = String(value || '').trim().toLowerCase()
  if (key === 'low') return t('sceneCardTierLow')
  if (key === 'moderate') return t('sceneCardTierModerate')
  if (key === 'high') return t('sceneCardTierHigh')
  if (key === 'beyond') return t('sceneCardTierBeyond')
  return key.replaceAll('_', ' ')
}

function looseNumber(raw: string | number): number {
  const parsed = parseFloat(String(raw))
  return (Number.isNaN(parsed) ? raw : parsed) as number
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
    checkTargets.value = props.players.map(p => p.user_id)
  }
}

async function startCombat(): Promise<void> {
  if (busy.value || blocked.value || !props.scene.enemies?.length) return
  busy.value = true
  failure.value = ''
  notice.value = ''
  try {
    await rulesetGameplayApi.submitIntent(props.gameKey, {
      intent_id: `scene-combat:${globalThis.crypto?.randomUUID?.() ?? Date.now()}`,
      type: 'combat.start',
      expected_version: props.stateVersion,
      mode: 'sandbox',
      enemies: props.scene.enemies,
      encounter_instance_id: `wilderness:${props.scene.occurrence_id}`,
    })
    emit('started')
  } catch (err) {
    failure.value = errorMessage(err)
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
    const res = await rulesetGameplayApi.resumeTravel(props.gameKey, {})
    if (!res.ok) {
      failure.value = res.error || t('sceneCardActionFailed')
      return
    }
    emit('resumed')
  } catch (err) {
    failure.value = errorMessage(err)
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
    const body: { occurrence_id: string; reason?: string } = { occurrence_id: props.scene.occurrence_id }
    const reason = revisionReason.value.trim()
    if (reason) body.reason = reason
    const res = action === 'revoke'
      ? await rulesetGameplayApi.revokeScene(props.gameKey, body)
      : await rulesetGameplayApi.replaceScene(props.gameKey, body)
    if (!res.ok) {
      failure.value = res.error || t('sceneCardActionFailed')
      return
    }
    revisionReason.value = ''
    if (action === 'revoke') emit('revoked')
    else emit('replaced')
  } catch (err) {
    failure.value = errorMessage(err)
  } finally {
    busy.value = false
  }
}

async function sendCheck(): Promise<void> {
  if (busy.value) return
  const sep = checkKind.value.indexOf(':')
  const kind = sep < 0 ? '' : checkKind.value.slice(0, sep)
  const id = sep < 0 ? '' : checkKind.value.slice(sep + 1)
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
    await rulesetGameplayApi.createManualRollRequest(props.gameKey, {
      operation_id: globalThis.crypto?.randomUUID?.() ?? `roll-${Date.now()}`,
      run_id: props.runId,
      formula: 'd20',
      label: props.scene.title || props.scene.id,
      purpose: 'check',
      target: dc,
      comparison: 'auto',
      target_uids: [...checkTargets.value],
      visibility: 'party',
      check: kind === 'ability' ? { ability: id, skill: '', dc } : { ability: '', skill: id, dc },
    })
    checkOpen.value = false
    notice.value = t('sceneCardCheckSent')
    emit('requested')
  } catch (err) {
    checkError.value = errorMessage(err)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3" data-testid="scene-card" :aria-label="t('sceneCardTitle')">
    <header class="flex flex-wrap items-baseline justify-between gap-2">
      <div class="flex items-center gap-1.5 text-xs font-bold text-[var(--accent-strong)]">
        <Compass class="h-4 w-4" />
        <span>{{ t('sceneCardTitle') }}</span>
      </div>
      <strong v-if="isGm && scene.title" class="text-xs text-[var(--text-secondary)]">{{ scene.title }}</strong>
    </header>

    <p class="text-xs text-[var(--text-primary)] leading-relaxed">{{ scene.premise }}</p>

    <div
      v-if="scene.warning"
      class="flex items-start gap-2 rounded-lg border-l-2 border-[var(--accent-strong)] bg-[var(--accent-soft)] px-3 py-2 text-xs text-[var(--text-primary)]"
      data-testid="scene-card-warning"
      role="note"
    >
      <AlertTriangle class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0 mt-0.5" />
      <span>{{ t('sceneCardWarning', { names: warningNames }) }}</span>
    </div>

    <div v-if="scene.present.length" class="space-y-1">
      <div class="text-[11px] font-semibold text-[var(--text-muted)]">{{ t('sceneCardPresent') }}</div>
      <div class="flex flex-wrap gap-1.5" data-testid="scene-card-present">
        <span
          v-for="line in scene.present"
          :key="line.creature_id"
          class="px-2.5 py-0.5 rounded-full bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] text-xs"
        >
          {{ line.count }} × {{ line.name }}
        </span>
      </div>
    </div>

    <dl class="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-[var(--text-secondary)]">
      <div class="flex gap-1"><dt class="text-[var(--text-muted)]">{{ t('sceneCardAt') }}:</dt><dd>{{ placeName(scene.at_ref) }}</dd></div>
      <div class="flex gap-1"><dt class="text-[var(--text-muted)]">{{ t('sceneCardRemaining') }}:</dt><dd>{{ t('sceneCardRemainingMinutes', { minutes: scene.remaining_minutes }) }}</dd></div>
      <div v-if="scene.edge?.walked_miles" class="flex gap-1"><dt class="text-[var(--text-muted)]">{{ t('sceneCardEdge') }}:</dt><dd>{{ t('sceneCardWalkedMiles', { miles: scene.edge.walked_miles }) }}</dd></div>
    </dl>

    <!-- GM Difficulty Preview -->
    <div v-if="isGm && difficulty" class="rounded-lg bg-[var(--bg-surface-2)] p-2.5 space-y-1 text-xs" data-testid="scene-card-difficulty">
      <div>
        <span class="text-[var(--text-muted)] mr-1">{{ t('sceneCardDifficulty') }}:</span>
        <strong>{{ difficulty.difficulty ? tierLabel(difficulty.difficulty) : t('sceneCardUnpriced') }}</strong>
        <span v-if="difficulty.xp" class="font-mono text-[var(--text-muted)]"> · {{ difficulty.xp }} XP</span>
      </div>
      <p v-if="unpricedNames.length" class="text-[11px] text-[var(--text-secondary)]">
        {{ t('sceneCardUnpricedNames', { names: unpricedNames.join(' · ') }) }}
      </p>
      <p v-if="difficulty.blocked" class="text-[11px] text-[var(--danger)]" data-testid="scene-card-blocked" role="status">
        {{ t('sceneCardBlocked', { reasons: difficulty.reasons.join('; ') }) }}
      </p>
    </div>

    <p v-if="isGm && encounterPending" class="text-xs text-[var(--text-secondary)]" data-testid="scene-card-pending">
      {{ t('sceneCardPending') }}
    </p>

    <!-- GM Controls -->
    <div v-if="isGm" class="flex flex-wrap items-center gap-2">
      <DfButton v-if="canFight" size="xs" variant="primary" :disabled="busy || blocked" :loading="busy" data-testid="scene-card-start-combat" @click="startCombat">
        <Swords class="h-3.5 w-3.5" />
        <span>{{ t('sceneCardStartCombat') }}</span>
      </DfButton>
      <DfButton size="xs" variant="outline" :disabled="busy" data-testid="scene-card-request-check" @click="openCheck">
        <Dices class="h-3.5 w-3.5" />
        <span>{{ t('sceneCardRequestCheck') }}</span>
      </DfButton>
      <DfButton size="xs" variant="outline" :disabled="busy" :loading="busy" data-testid="scene-card-resume" @click="resumeJourney">
        <Footprints class="h-3.5 w-3.5" />
        <span>{{ t('sceneCardResume') }}</span>
      </DfButton>
      <template v-if="canRevise">
        <DfInput
          v-model="revisionReason"
          :placeholder="t('sceneCardRevisionReason')"
          :aria-label="t('sceneCardRevisionReason')"
          data-testid="scene-card-reason"
          class="flex-1 min-w-[140px] h-8 rounded-lg px-2 text-xs"
        />
        <DfButton size="xs" variant="ghost" :disabled="busy" data-testid="scene-card-revoke" @click="reviseJourney('revoke')">
          <Trash2 class="h-3.5 w-3.5" />
          <span>{{ t('sceneCardRevoke') }}</span>
        </DfButton>
        <DfButton size="xs" variant="outline" :disabled="busy" data-testid="scene-card-replace" @click="reviseJourney('replace')">
          <RefreshCw class="h-3.5 w-3.5" />
          <span>{{ t('sceneCardReplace') }}</span>
        </DfButton>
      </template>
    </div>

    <!-- GM Check Request Form -->
    <form v-if="isGm && checkOpen" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-2.5 text-xs" data-testid="scene-card-check" @submit.prevent="sendCheck">
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
        <DfField for-id="scene-card-check-kind" :label="t('sceneCardCheckKind')" class="sm:col-span-2 space-y-1">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              size="xs"
              class="rounded-lg"
              :model-value="checkKind"
              data-testid="scene-card-check-kind"
              @update:model-value="checkKind = String($event)"
            >
              <option value="">{{ t('sceneCardCheckChoose') }}</option>
              <optgroup :label="t('sceneCardCheckAbilities')">
                <option v-for="ab in ABILITY_IDS" :key="ab" :value="`ability:${ab}`">{{ ab.toUpperCase() }}</option>
              </optgroup>
              <optgroup :label="t('sceneCardCheckSkills')">
                <option v-for="sk in SKILL_IDS" :key="sk" :value="`skill:${sk}`">{{ sk.replaceAll('_', ' ') }}</option>
              </optgroup>
            </DfSelect>
          </template>
        </DfField>
        <DfField for-id="scene-card-check-dc" label="DC" class="space-y-1">
          <template #default="{ id }">
            <DfInput
              :id="id"
              type="number"
              min="1"
              max="100"
              class="h-8 rounded-lg px-2 font-mono text-xs"
              :model-value="checkDc"
              data-testid="scene-card-check-dc"
              @update:model-value="checkDc = looseNumber($event)"
            />
          </template>
        </DfField>
      </div>
      <div v-if="players.length" class="flex flex-wrap gap-2">
        <label v-for="p in players" :key="p.user_id" class="inline-flex items-center gap-1 cursor-pointer">
          <input type="checkbox" :checked="checkTargets.includes(p.user_id)" @change="toggleTarget(p.user_id)">
          <span>{{ p.character_name || p.name || p.user_id }}</span>
        </label>
      </div>
      <div class="flex gap-2">
        <DfButton size="xs" variant="primary" type="submit" :loading="busy" data-testid="scene-card-check-submit">{{ t('sceneCardCheckSubmit') }}</DfButton>
        <DfButton size="xs" variant="ghost" type="button" @click="checkOpen = false">{{ t('cancel') }}</DfButton>
      </div>
    </form>

    <p v-if="checkError" class="text-xs text-[var(--danger)]" role="alert">{{ checkError }}</p>
    <p v-if="notice" class="text-xs text-[var(--success)]" role="status">{{ notice }}</p>
    <p v-if="failure" class="text-xs text-[var(--danger)]" role="alert">{{ failure }}</p>
  </section>
</template>

<style scoped>
</style>
