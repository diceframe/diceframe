<script setup lang="ts">
import { ref, watch } from 'vue'
import { Dices, Eye, EyeOff, RotateCcw, X } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfDiceTray from '@/components/common/DfDiceTray.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { sampleGestureEntropy } from '@/lib/gestureEntropy'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { canResolveManualRoll, manualRollTargetFor } from './playActionPermissions'
import {
  adjustFormulaModifier,
  extractRollResult,
  nextFormulaForDie,
  DIE_FACES,
  type PendingRollRequest,
  type RollResultEntry,
} from './playToolsHelpers'

const props = withDefaults(defineProps<{
  gameKey: string
  runId?: string
  activeUserId?: string
  isGm?: boolean
  readonly?: boolean
  open: boolean
}>(), { isGm: false, readonly: false })

const emit = defineEmits<{
  close: []
  refresh: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

// 1. Dice Tray, Multi-click Accumulator, Modifiers & Pending Roll Requests
const rollFormula = ref('1d20')
const rollReason = ref('')
const rollVisibility = ref<'party' | 'private'>('party')
const includeInAi = ref(true)
const rollBusy = ref(false)
const latestRoll = ref<RollResultEntry | null>(null)
const rollHistory = ref<RollResultEntry[]>([])
const pendingRolls = ref<PendingRollRequest[]>([])

watch(() => props.gameKey, () => { latestRoll.value = null; rollHistory.value = []; pendingRolls.value = [] })

function clickDieFace(sides: number) {
  rollFormula.value = nextFormulaForDie(rollFormula.value, sides)
}

function adjustModifier(delta: number) {
  rollFormula.value = adjustFormulaModifier(rollFormula.value, delta)
}

function resetFormula() {
  rollFormula.value = '1d20'
}

async function loadPendingRolls() {
  if (!props.gameKey) return
  try {
    const res = await gamesApi.rollRequests(props.gameKey)
    pendingRolls.value = (res.requests || []).filter(r => !r.status || r.status === 'pending')
  } catch {
    pendingRolls.value = []
  }
}

async function doFreeRoll(overrideFormula?: string, overrideReason?: string) {
  if (props.readonly) return
  const formula = (overrideFormula ?? rollFormula.value).trim()
  const reason = (overrideReason ?? rollReason.value).trim()
  if (!props.gameKey || !formula) return
  rollBusy.value = true
  try {
    const ent = sampleGestureEntropy()
    const res = await gamesApi.freeRoll(props.gameKey, formula, reason, {
      ...(props.runId ? { run_id: props.runId } : {}),
      ...(props.activeUserId ? { user_id: props.activeUserId } : {}),
      visibility: rollVisibility.value,
      include_in_ai_context: includeInAi.value,
      ...(ent ? { entropy: ent.entropy, entropy_source: ent.entropySource } : {}),
    })
    const parsed = extractRollResult(res, formula)
    const entry: RollResultEntry = {
      id: Date.now(),
      formula,
      reason,
      rolls: parsed.rolls,
      sides: parsed.sides,
      total: parsed.total,
      outcome: parsed.outcome,
      visibility: rollVisibility.value,
    }
    latestRoll.value = entry
    rollHistory.value = [entry, ...rollHistory.value].slice(0, 5)
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    rollBusy.value = false
  }
}

function pendingRollTarget(req: PendingRollRequest): string {
  return manualRollTargetFor(req, props.activeUserId || '', Boolean(props.isGm))
}

function canRollPending(req: PendingRollRequest): boolean {
  if (props.readonly) return false
  return canResolveManualRoll(req, props.activeUserId || '', Boolean(props.isGm))
}

async function resolvePending(req: PendingRollRequest) {
  if (props.readonly) return
  const targetUid = pendingRollTarget(req)
  if (!targetUid) return
  try {
    await gamesApi.resolveRoll(props.gameKey, req.id, {
      ...(props.runId ? { run_id: props.runId } : {}),
      target_uid: targetUid,
    })
    await loadPendingRolls()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function cancelPending(id: string) {
  if (props.readonly) return
  try {
    await gamesApi.cancelRoll(props.gameKey, id, {
      ...(props.runId ? { run_id: props.runId } : {}),
    })
    await loadPendingRolls()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

watch(() => props.open, (v) => { if (v) void loadPendingRolls() })
</script>

<template>
  <!-- Interactive 2.5D Polyhedron Dice Tray + Pending Checks Modal -->
  <DfModal :open="open" :title="t('freeRoll')" width="max-w-xl" @close="emit('close')">
    <div class="space-y-4">
      <div v-if="pendingRolls.length" class="space-y-2 pb-3 border-b border-[var(--border-subtle)]">
        <p class="text-xs font-semibold text-[var(--accent-strong)]">{{ t('pendingRolls') }} ({{ pendingRolls.length }})</p>
        <div
          v-for="req in pendingRolls"
          :key="req.id"
          class="flex items-center justify-between gap-2 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3 py-2"
        >
          <div class="min-w-0">
            <strong class="block text-xs text-[var(--text-primary)] truncate">{{ req.label || req.skill || req.check?.skill || req.check?.ability || req.formula }}</strong>
            <span v-if="req.reason" class="text-[11px] text-[var(--text-muted)]">{{ req.reason }}</span>
          </div>
          <div class="flex items-center gap-1.5 shrink-0">
            <DfButton v-if="canRollPending(req)" size="xs" variant="primary" :disabled="readonly" @click="resolvePending(req)">
              <Dices class="h-3.5 w-3.5" />
              <span>{{ t('rollAction') }}</span>
            </DfButton>
            <span v-else class="text-[11px] text-[var(--text-muted)]">{{ t('waiting') }}</span>
            <button v-if="isGm && !readonly" type="button" class="h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" :aria-label="t('cancel')" @click="cancelPending(req.id)">
              <X class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      <!-- Animated 2.5D Dice Result Stage -->
      <div v-if="latestRoll" class="space-y-2">
        <DfDiceTray
          :key="latestRoll.id"
          :rolls="latestRoll.rolls"
          :sides="latestRoll.sides"
          :outcome="latestRoll.outcome"
        />
        <div class="flex items-center justify-between text-xs px-1">
          <span class="font-mono text-[var(--text-secondary)]">
            {{ latestRoll.formula }}
            <span v-if="latestRoll.reason" class="text-[var(--text-muted)]">· {{ latestRoll.reason }}</span>
          </span>
          <strong class="df-display text-base font-bold text-[var(--accent-strong)] tabular-nums">= {{ latestRoll.total }}</strong>
        </div>
      </div>

      <!-- Multi-click Dice Pool & Special Presets -->
      <div class="space-y-2">
        <div class="flex items-center justify-between">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('quickDicePool') }}</label>
          <div class="flex items-center gap-1">
            <button type="button" class="h-6 px-2 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] font-mono text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" @click="adjustModifier(-2)">-2</button>
            <button type="button" class="h-6 px-2 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] font-mono text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" @click="adjustModifier(-1)">-1</button>
            <button type="button" class="h-6 px-2 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] font-mono text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" @click="adjustModifier(1)">+1</button>
            <button type="button" class="h-6 px-2 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] font-mono text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" @click="adjustModifier(2)">+2</button>
            <button type="button" class="h-6 w-6 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" :aria-label="t('reset')" @click="resetFormula">
              <RotateCcw class="h-3 w-3" />
            </button>
          </div>
        </div>
        <div class="grid grid-cols-7 gap-1.5">
          <button
            v-for="sides in DIE_FACES"
            :key="sides"
            type="button"
            class="h-9 rounded-lg border font-mono text-xs font-bold transition-colors cursor-pointer"
            :class="rollFormula.toLowerCase().includes(`d${sides}`)
              ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--text-primary)]'"
            @click="clickDieFace(sides)"
          >
            d{{ sides }}
          </button>
        </div>
        <div class="flex flex-wrap gap-1.5">
          <button type="button" class="h-7 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" @click="rollFormula = '2d20kh1'">{{ t('rollAdvantage') }}</button>
          <button type="button" class="h-7 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" @click="rollFormula = '2d20kl1'">{{ t('rollDisadvantage') }}</button>
          <button type="button" class="h-7 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] cursor-pointer" @click="rollFormula = '4d6kh3'">{{ t('rollStatArray') }}</button>
        </div>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('diceFormula') }}</label>
          <DfInput v-model="rollFormula" placeholder="1d20+5" @keydown.enter.prevent="doFreeRoll()" />
        </div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('reason') }}</label>
          <DfInput v-model="rollReason" :placeholder="t('optional')" @keydown.enter.prevent="doFreeRoll()" />
        </div>
      </div>

      <!-- Visibility + Include in AI Context -->
      <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
        <div class="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-0.5 text-xs">
          <button
            type="button"
            class="h-7 px-2.5 rounded-md inline-flex items-center gap-1 cursor-pointer"
            :class="rollVisibility === 'party' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
            @click="rollVisibility = 'party'"
          >
            <Eye class="h-3 w-3" /><span>{{ t('rollVisibilityParty') }}</span>
          </button>
          <button
            type="button"
            class="h-7 px-2.5 rounded-md inline-flex items-center gap-1 cursor-pointer"
            :class="rollVisibility === 'private' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
            @click="rollVisibility = 'private'"
          >
            <EyeOff class="h-3 w-3" /><span>{{ t('rollVisibilityPrivate') }}</span>
          </button>
        </div>
        <label class="inline-flex items-center gap-2 text-xs text-[var(--text-secondary)] cursor-pointer select-none">
          <input v-model="includeInAi" type="checkbox" class="accent-[var(--accent)]" />
          <span>{{ t('rollIncludeInAi') }}</span>
        </label>
      </div>

      <!-- Recent 5 Rolls History -->
      <div v-if="rollHistory.length" class="space-y-1.5 pt-2 border-t border-[var(--border-subtle)]">
        <span class="text-[11px] font-semibold text-[var(--text-muted)]">{{ t('rollHistoryTitle') }}</span>
        <div class="space-y-1">
          <div
            v-for="item in rollHistory"
            :key="item.id"
            class="flex items-center justify-between gap-2 rounded-lg bg-[var(--bg-surface-2)]/70 px-2.5 py-1.5 text-xs"
          >
            <span class="font-mono text-[var(--text-secondary)] truncate">
              {{ item.formula }} = <strong class="text-[var(--accent-strong)]">{{ item.total }}</strong>
              <span v-if="item.reason" class="font-sans text-[var(--text-muted)] ml-1.5">{{ item.reason }}</span>
            </span>
            <button
              v-if="!readonly"
              type="button"
              class="shrink-0 text-[11px] text-[var(--accent-strong)] hover:underline cursor-pointer"
              @click="doFreeRoll(item.formula, item.reason)"
            >
              {{ t('rollAction') }}
            </button>
          </div>
        </div>
      </div>
    </div>
    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('close') }}</DfButton>
      <DfButton variant="primary" :loading="rollBusy" :disabled="readonly" @click="doFreeRoll()">
        <Dices class="h-3.5 w-3.5" />
        <span>{{ t('rollAction') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>
