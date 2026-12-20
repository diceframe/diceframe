<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, Compass, Copy, Dices, Eye, EyeOff, RotateCcw, Share2, Sparkles, X } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfQrCode from '@/components/common/DfQrCode.vue'
import DfDiceTray from '@/components/common/DfDiceTray.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { sampleGestureEntropy } from '@/lib/gestureEntropy'
import type { DiceSoundOutcome } from '@/features/play/dice/sound'
import { renderMarkdown } from '@/lib/markdown'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

interface RollResultEntry { id: number; formula: string; reason: string; rolls: number[]; sides: number; total: number; outcome: DiceSoundOutcome; visibility: 'party' | 'private' }

const props = withDefaults(defineProps<{
  gameKey: string
  runId?: string
  gmTitle: string
  activeUserId?: string
  isGm?: boolean
  rollOpen: boolean
  askGmOpen: boolean
  directorOpen: boolean
  recapOpen: boolean
  inviteOpen: boolean
}>(), { isGm: false })

const emit = defineEmits<{
  'update:rollOpen': [v: boolean]
  'update:askGmOpen': [v: boolean]
  'update:directorOpen': [v: boolean]
  'update:recapOpen': [v: boolean]
  'update:inviteOpen': [v: boolean]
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
const pendingRolls = ref<Array<{ id: string; label?: string; formula?: string; skill?: string; reason?: string; status?: string }>>([])

watch(() => props.gameKey, () => { latestRoll.value = null; rollHistory.value = []; pendingRolls.value = []; askGmAnswer.value = ''; recapText.value = '' })

const DIE_FACES = [4, 6, 8, 10, 12, 20, 100] as const

function parseSidesFromFormula(formula: string): number {
  const m = formula.toLowerCase().match(/d(\d+)/)
  return m ? Math.max(2, Number(m[1])) : 20
}

function clickDieFace(sides: number) {
  const cur = rollFormula.value.trim()
  const re = new RegExp(`^(\\d+)d${sides}([+-]\\d+)?$`, 'i')
  const match = cur.match(re)
  if (match) {
    const nextCount = Math.min(20, Number(match[1]) + 1)
    rollFormula.value = `${nextCount}d${sides}${match[2] || ''}`
  } else {
    rollFormula.value = `1d${sides}`
  }
}

function adjustModifier(delta: number) {
  const cur = rollFormula.value.trim() || '1d20'
  const match = cur.match(/^(.+?)([+-]\d+)$/)
  if (match) {
    const base = match[1]
    const nextMod = Number(match[2]) + delta
    rollFormula.value = nextMod === 0 ? base : `${base}${nextMod > 0 ? '+' : ''}${nextMod}`
  } else {
    rollFormula.value = `${cur}${delta > 0 ? '+' : ''}${delta}`
  }
}

function resetFormula() {
  rollFormula.value = '1d20'
}

function extractRollResult(res: Record<string, unknown>, formula: string): { rolls: number[]; total: number; sides: number; outcome: DiceSoundOutcome } {
  const r = (res.result && typeof res.result === 'object' ? res.result : res) as Record<string, unknown>
  const sides = parseSidesFromFormula(formula)
  const rawRolls = r.rolls || r.dice || r.values || r.individual_rolls
  let rolls: number[] = Array.isArray(rawRolls)
    ? rawRolls.map(n => Number(n)).filter(n => Number.isFinite(n))
    : []
  const total = Number(r.total ?? r.value ?? r.roll ?? (rolls.length ? rolls.reduce((a, b) => a + b, 0) : 0))
  if (!rolls.length && Number.isFinite(total)) rolls = [total]
  let outcome: DiceSoundOutcome = 'normal'
  const rawOutcome = String(r.outcome || r.tier || '').toLowerCase()
  if (rawOutcome.includes('crit') || (sides === 20 && rolls.length === 1 && rolls[0] === 20)) outcome = 'critical'
  else if (rawOutcome.includes('fumble') || (sides === 20 && rolls.length === 1 && rolls[0] === 1)) outcome = 'fumble'
  return { rolls, total: Number.isFinite(total) ? total : 0, sides, outcome }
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

async function resolvePending(id: string) {
  try {
    await gamesApi.resolveRoll(props.gameKey, id, {
      ...(props.runId ? { run_id: props.runId } : {}),
      ...(props.activeUserId ? { target_uid: props.activeUserId } : {}),
    })
    await loadPendingRolls()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function cancelPending(id: string) {
  try {
    await gamesApi.cancelRoll(props.gameKey, id, {
      ...(props.runId ? { run_id: props.runId } : {}),
    })
    await loadPendingRolls()
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

// 2. Ask GM + Negotiation / Appeal Flow
const askGmQuestion = ref('')
const askGmAnswer = ref('')
const askGmBusy = ref(false)
const negotiateProposal = ref('')
const negotiateReply = ref('')
const negotiateBusy = ref(false)

async function doAskGm() {
  if (!props.gameKey || !askGmQuestion.value.trim()) return
  askGmBusy.value = true
  negotiateReply.value = ''
  try {
    const res = await gamesApi.askGm(props.gameKey, askGmQuestion.value.trim(), props.activeUserId)
    askGmAnswer.value = res.answer || res.reply || res.text || ''
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    askGmBusy.value = false
  }
}

async function doNegotiateGm() {
  if (!props.gameKey || !negotiateProposal.value.trim()) return
  negotiateBusy.value = true
  try {
    const res = await gamesApi.negotiateGm(props.gameKey, {
      message: negotiateProposal.value.trim(),
      topic: askGmQuestion.value.trim(),
      history: [],
    })
    negotiateReply.value = String(res.answer || res.reply || res.decision || res.text || t('settingsSaved'))
    negotiateProposal.value = ''
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    negotiateBusy.value = false
  }
}

// 3. Director Steer (Localized presets)
const directorPreset = ref('')
const directorText = ref('')
const directorArmed = ref(false)
const directorBusy = ref(false)
const DIRECTOR_PRESETS = computed(() => [
  { id: 'escalate', label: t('directorPresetEscalate') },
  { id: 'investigate', label: t('directorPresetInvestigate') },
  { id: 'social', label: t('directorPresetSocial') },
  { id: 'breather', label: t('directorPresetBreather') },
  { id: 'twist', label: t('directorPresetTwist') },
])

async function loadDirector() {
  if (!props.gameKey) return
  try {
    const res = await gamesApi.directorGet(props.gameKey)
    directorArmed.value = Boolean(res.armed)
    directorPreset.value = res.preset || ''
    directorText.value = res.text || ''
  } catch { /* ignore */ }
}

async function armDirector() {
  if (!props.gameKey) return
  directorBusy.value = true
  try {
    await gamesApi.directorSet(props.gameKey, { preset: directorPreset.value, text: directorText.value.trim() })
    directorArmed.value = true
    toast.success(t('directorSteerActive'))
    emit('update:directorOpen', false)
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    directorBusy.value = false
  }
}

async function clearDirector() {
  if (!props.gameKey) return
  directorBusy.value = true
  try {
    await gamesApi.directorClear(props.gameKey)
    directorArmed.value = false
    directorPreset.value = ''
    directorText.value = ''
    toast.success(t('directorClear'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    directorBusy.value = false
  }
}

// 4. Story Recap
const recapText = ref('')
const recapBusy = ref(false)

async function generateRecap() {
  if (!props.gameKey) return
  recapBusy.value = true
  try {
    const res = await gamesApi.storyRecap(props.gameKey)
    recapText.value = res.recap || res.text || ''
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    recapBusy.value = false
  }
}

// 5. Multiplayer Invite with QR Code + Editable Origin
const inviteOrigin = ref(typeof window !== 'undefined' ? window.location.origin : '')
const inviteUrl = computed(() => {
  if (!props.gameKey) return ''
  const origin = (inviteOrigin.value || (typeof window !== 'undefined' ? window.location.origin : '')).replace(/\/+$/, '')
  return `${origin}/#/join?game=${encodeURIComponent(props.gameKey)}`
})

async function copyInvite() {
  try {
    await navigator.clipboard.writeText(inviteUrl.value)
    toast.success(t('copied'))
  } catch { /* ignore */ }
}

watch(() => props.rollOpen, (v) => { if (v) void loadPendingRolls() })
watch(() => props.directorOpen, (v) => { if (v) void loadDirector() })
watch(() => props.recapOpen, (v) => { if (v && !recapText.value) void generateRecap() })
</script>

<template>
  <!-- Interactive 2.5D Polyhedron Dice Tray + Pending Checks Modal -->
  <DfModal :open="rollOpen" :title="t('freeRoll')" width="max-w-xl" @close="emit('update:rollOpen', false)">
    <div class="space-y-4">
      <div v-if="pendingRolls.length" class="space-y-2 pb-3 border-b border-[var(--border-subtle)]">
        <p class="text-xs font-semibold text-[var(--accent-strong)]">{{ t('pendingRolls') }} ({{ pendingRolls.length }})</p>
        <div
          v-for="req in pendingRolls"
          :key="req.id"
          class="flex items-center justify-between gap-2 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3 py-2"
        >
          <div class="min-w-0">
            <strong class="block text-xs text-[var(--text-primary)] truncate">{{ req.label || req.skill || req.formula }}</strong>
            <span v-if="req.reason" class="text-[11px] text-[var(--text-muted)]">{{ req.reason }}</span>
          </div>
          <div class="flex items-center gap-1.5 shrink-0">
            <DfButton size="xs" variant="primary" @click="resolvePending(req.id)">
              <Dices class="h-3.5 w-3.5" />
              <span>{{ t('rollAction') }}</span>
            </DfButton>
            <button v-if="isGm" type="button" class="h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="cancelPending(req.id)">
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
            <button type="button" class="h-6 w-6 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" @click="resetFormula">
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
      <DfButton variant="ghost" @click="emit('update:rollOpen', false)">{{ t('close') }}</DfButton>
      <DfButton variant="primary" :loading="rollBusy" @click="doFreeRoll()">
        <Dices class="h-3.5 w-3.5" />
        <span>{{ t('rollAction') }}</span>
      </DfButton>
    </template>
  </DfModal>

  <!-- Ask GM Modal -->
  <DfModal :open="askGmOpen" :title="t('askGmWithTitle', { title: gmTitle })" width="max-w-xl" @close="emit('update:askGmOpen', false)">
    <div class="space-y-3">
      <textarea
        v-model="askGmQuestion"
        rows="3"
        :placeholder="t('askGmPlaceholder')"
        class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-[13.5px] text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
      />
      <div v-if="askGmAnswer" class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)] p-4 df-prose text-[13.5px]" v-html="renderMarkdown(askGmAnswer)" />
      <!-- Negotiation / Appeal Bar -->
      <div v-if="askGmAnswer" class="pt-2 border-t border-[var(--border-subtle)] space-y-2">
        <label class="text-xs font-semibold text-[var(--accent-strong)]">{{ t('kpNegotiateAction') }}</label>
        <div class="flex gap-2">
          <DfInput v-model="negotiateProposal" :placeholder="t('kpNegotiatePlaceholder')" @keydown.enter.prevent="doNegotiateGm" />
          <DfButton size="md" variant="outline" :loading="negotiateBusy" :disabled="!negotiateProposal.trim()" @click="doNegotiateGm">{{ t('send') }}</DfButton>
        </div>
        <div v-if="negotiateReply" class="rounded-xl border border-[var(--accent-border)]/60 bg-[var(--accent-soft)]/35 p-3 text-xs text-[var(--text-primary)]">
          {{ negotiateReply }}
        </div>
      </div>
    </div>
    <template #footer>
      <DfButton variant="ghost" @click="emit('update:askGmOpen', false)">{{ t('close') }}</DfButton>
      <DfButton variant="primary" :loading="askGmBusy" @click="doAskGm">{{ t('send') }}</DfButton>
    </template>
  </DfModal>

  <!-- Director Steer Modal (GM Only) -->
  <DfModal :open="directorOpen && isGm" :title="t('directorSteer')" width="max-w-lg" @close="emit('update:directorOpen', false)">
    <div class="space-y-4">
      <div v-if="directorArmed" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3.5 py-2.5 flex items-center justify-between gap-2 text-xs text-[var(--accent-strong)]">
        <span class="inline-flex items-center gap-1.5 font-semibold"><Compass class="h-4 w-4" />{{ t('directorSteerActive') }}</span>
        <button type="button" class="underline cursor-pointer" @click="clearDirector">{{ t('directorClear') }}</button>
      </div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="p in DIRECTOR_PRESETS"
          :key="p.id"
          type="button"
          class="h-8 px-3 rounded-lg border text-xs font-medium cursor-pointer"
          :class="directorPreset === p.id
            ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'"
          @click="directorPreset = directorPreset === p.id ? '' : p.id"
        >
          {{ p.label }}
        </button>
      </div>
      <textarea
        v-model="directorText"
        rows="4"
        :placeholder="t('directorSteerPlaceholder')"
        class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-[13.5px] text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
      />
    </div>
    <template #footer>
      <DfButton variant="ghost" @click="emit('update:directorOpen', false)">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="directorBusy" @click="armDirector">
        <Check class="h-3.5 w-3.5" />
        <span>{{ t('confirm') }}</span>
      </DfButton>
    </template>
  </DfModal>

  <!-- Story Recap Modal -->
  <DfModal :open="recapOpen" :title="t('storyRecap')" width="max-w-2xl" @close="emit('update:recapOpen', false)">
    <div class="space-y-3 min-h-[120px]">
      <p v-if="recapBusy" class="text-xs text-[var(--text-muted)]">{{ t('loading') }}…</p>
      <div v-else-if="recapText" class="df-prose text-[14px]" v-html="renderMarkdown(recapText)" />
      <p v-else class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
    </div>
    <template #footer>
      <DfButton variant="outline" :loading="recapBusy" @click="generateRecap">
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ t('refresh') }}</span>
      </DfButton>
      <DfButton variant="primary" @click="emit('update:recapOpen', false)">{{ t('close') }}</DfButton>
    </template>
  </DfModal>

  <!-- Multiplayer Invite Modal with Crisp QR Code -->
  <DfModal :open="inviteOpen" :title="t('multiplayerInvite')" width="max-w-lg" @close="emit('update:inviteOpen', false)">
    <div class="space-y-4">
      <p class="text-xs text-[var(--text-muted)]">{{ t('joinTableSubtitle') }}</p>
      <div class="flex justify-center py-1">
        <div class="p-3 rounded-2xl bg-white shadow-lg">
          <DfQrCode :value="inviteUrl" :size="184" />
        </div>
      </div>
      <div class="space-y-1.5">
        <label class="text-xs text-[var(--text-secondary)]">{{ t('publicBaseUrl') }}</label>
        <DfInput v-model="inviteOrigin" placeholder="http://192.168.x.x:18000" />
      </div>
      <div class="flex gap-2">
        <DfInput :model-value="inviteUrl" readonly />
        <DfButton variant="primary" @click="copyInvite">
          <Copy class="h-3.5 w-3.5" />
          <span>{{ t('copyInviteLink') }}</span>
        </DfButton>
      </div>
    </div>
    <template #footer>
      <DfButton variant="ghost" @click="emit('update:inviteOpen', false)">
        <Share2 class="h-3.5 w-3.5" />
        <span>{{ t('close') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>
