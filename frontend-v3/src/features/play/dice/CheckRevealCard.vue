<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { HelpCircle, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfPopover from '@/components/ui/DfPopover.vue'
import type { CheckResult } from '@/api/types'
import { playDeepApi } from '@/features/rulesets/api'
import { suggestPushRisk } from '@/features/play/pushRisk'
import { pushDecisionPermissions } from '@/pages/play/playActionPermissions'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import CocDiceFaces from './CocDiceFaces.vue'
import DiceTray from './DiceTray.vue'

interface CheckRevealInfo {
  by?: string
  at?: string
}

const props = withDefaults(defineProps<{
  check: CheckResult
  gameKey?: string
  runId?: string
  roundNumber?: number
  actorId?: string
  isGm?: boolean
  pushQuickConfirm?: boolean
  scene?: string
  readonly?: boolean
  animate?: boolean
  canDecideLuck?: boolean
  busy?: boolean
  clickMode?: boolean
  reveal?: CheckRevealInfo | null
  canReveal?: boolean
  revealerName?: string
}>(), {
  animate: false,
  canDecideLuck: false,
  busy: false,
  clickMode: false,
  pushQuickConfirm: true,
  scene: '',
  reveal: null,
  canReveal: true,
  revealerName: '',
})

const emit = defineEmits<{
  luck: [check: CheckResult, spend: boolean]
  reveal: [check: CheckResult]
  refresh: []
}>()

const { locale, t } = useAppLocale()
const toast = useToastStore()

const pendingClickReveal = computed(() => props.clickMode && !props.reveal)
const revealed = ref(!props.animate && !pendingClickReveal.value)
const trayExpanded = ref(false)
const recentReveal = ref(false)
const pushDraft = ref('')
const pushRiskDraft = ref('')
const pushAiBusy = ref(false)
const pushBusy = ref(false)
let revealTimer: number | undefined
let trayTimer: number | undefined

const pendingDecision = computed(() =>
  props.check.luck_decision === 'pending'
  || Boolean(props.check.push && ['pending', 'requested', 'offered'].includes(String(props.check.push.status))),
)
const showTray = computed(() => !revealed.value || pendingDecision.value || recentReveal.value || trayExpanded.value)

function stopTimers() {
  if (revealTimer !== undefined) {
    window.clearTimeout(revealTimer)
    revealTimer = undefined
  }
  if (trayTimer !== undefined) {
    window.clearTimeout(trayTimer)
    trayTimer = undefined
  }
}

function startRevealTimer() {
  if (revealTimer !== undefined) window.clearTimeout(revealTimer)
  revealed.value = false
  const reduced = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  revealTimer = window.setTimeout(() => {
    revealed.value = true
    revealTimer = undefined
  }, reduced ? 0 : 1050)
}

watch(revealed, (value, previous) => {
  if (trayTimer !== undefined) window.clearTimeout(trayTimer)
  recentReveal.value = value && !previous
  if (recentReveal.value) {
    trayExpanded.value = true
    trayTimer = window.setTimeout(() => {
      recentReveal.value = false
      trayTimer = undefined
    }, 7000)
  }
})

watch(pendingClickReveal, (pending) => {
  if (pending) {
    if (revealTimer !== undefined) window.clearTimeout(revealTimer)
    revealed.value = false
    return
  }
  if (props.animate) startRevealTimer()
  else revealed.value = true
})

function toggleTray() {
  const open = !showTray.value
  recentReveal.value = false
  trayExpanded.value = open
}

const status = computed<'critical' | 'fumble' | 'success' | 'failure' | 'unknown'>(() => {
  const code = String(props.check.verdict_code || '').toLowerCase()
  if (props.check.is_critical || code === 'critical_success') return 'critical'
  if (props.check.is_fumble || code === 'critical_failure' || code === 'fumble') return 'fumble'
  if (code.includes('success')) return 'success'
  if (code.includes('fail')) return 'failure'
  return 'unknown'
})

const statusLabel = computed(() => {
  if (status.value === 'unknown') return String(props.check.verdict || '')
  return {
    critical: t('criticalSuccess'),
    fumble: t('criticalFailure'),
    success: t('checkSuccess'),
    failure: t('checkFailure'),
    unknown: '',
  }[status.value]
})

const displayScore = computed(() => {
  if (typeof props.check.threshold !== 'number' && typeof props.check.total === 'number') return props.check.total
  return props.check.roll
})

const natBadge = computed(() => {
  if (!revealed.value || typeof props.check.threshold === 'number') return ''
  if (!props.check.dice || !/^(?:1)?d20$/i.test(String(props.check.dice).trim())) return ''
  if (props.check.roll === 20) return 'NAT 20'
  if (props.check.roll === 1) return 'NAT 1'
  return ''
})

const mathParts = computed(() => {
  const chk = props.check
  if (typeof chk.threshold === 'number') {
    return {
      roll: `${chk.dice || 'd100'}=${chk.roll ?? ''}`,
      modifier: '',
      total: '',
      target: ` (≤ ${chk.threshold})`,
      isLowWins: true,
    }
  }
  const modifier = Number(chk.modifier || 0)
  const modifierText = modifier ? ` ${modifier > 0 ? '+' : '-'} ${Math.abs(modifier)}` : ''
  const total = typeof chk.total === 'number' ? ` = ${chk.total}` : ''
  return {
    roll: `${chk.dice || 'd20'}=${chk.roll ?? ''}`,
    modifier: modifierText,
    total,
    target: typeof chk.dc === 'number' ? ` vs DC ${chk.dc}` : '',
    isLowWins: false,
  }
})

const mathText = computed(() => `${mathParts.value.roll}${mathParts.value.modifier}${mathParts.value.total}${mathParts.value.target}`)

const diceChips = computed<Array<{ value: number; taken: boolean }>>(() => {
  const rolls = (props.check.rolls?.length ? props.check.rolls : [props.check.roll])
    .filter((value): value is number => typeof value === 'number')
  if (rolls.length < 2) return []
  const takenIndex = rolls.findIndex(value => value === props.check.roll)
  return rolls.map((value, index) => ({ value, taken: index === takenIndex }))
})

const modeBadge = computed(() => {
  const mode = String(props.check.advantage_mode || '')
  if (props.check.dice_mechanic === 'coc_bonus_penalty') {
    if (mode === 'advantage') return t('diceBonusDie')
    if (mode === 'disadvantage') return t('dicePenaltyDie')
  }
  if (mode === 'advantage') return t('checkModeAdvantage')
  if (mode === 'disadvantage') return t('checkModeDisadvantage')
  return ''
})

const plannerSources = computed(() => {
  const chk = props.check
  return [
    chk.dc_reason ? t('checkDcReason', { detail: chk.dc_reason }) : '',
    chk.advantage_reason ? t('checkAdvantageReason', { detail: chk.advantage_reason }) : '',
    chk.modifier_reason ? t('checkModifierReason', { detail: chk.modifier_reason }) : '',
  ].filter(Boolean).join(' · ')
})

const canPushAct = computed(() => !props.readonly && Boolean(props.gameKey && props.check.check_id))
const pushPerms = computed(() => pushDecisionPermissions(
  props.check as Record<string, unknown>, props.actorId || '', Boolean(props.isGm), props.pushQuickConfirm !== false,
))
const quickSelf = computed(() => canPushAct.value && pushPerms.value.canSelf)
watch(() => props.check.check_id, () => { pushDraft.value = ''; pushRiskDraft.value = '' })

async function suggestRisk() {
  if (!props.gameKey || pushAiBusy.value) return
  const reason = pushDraft.value.trim()
  if (!reason) return
  pushAiBusy.value = true
  try {
    const text = await suggestPushRisk({
      locale: locale.value,
      skill: String(props.check.skill || props.check.label || ''),
      actorName: String(props.check.actor_name || ''),
      reason,
      scene: props.scene || '',
    })
    if (!text) {
      toast.error(t('pushQuickAiFailed'))
      return
    }
    pushRiskDraft.value = text
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    pushAiBusy.value = false
  }
}

async function runPushOp(op: 'request' | 'offer' | 'reject' | 'confirm' | 'decline' | 'self') {
  if (!props.gameKey || !props.check.check_id || pushBusy.value) return
  const pushRec = (props.check.push || {}) as Record<string, unknown>
  pushBusy.value = true
  try {
    const res = await playDeepApi.pushDecision(props.gameKey, String(props.check.check_id), op, {
      run_id: String(pushRec.run_id || props.runId || ''),
      round_number: Number(pushRec.round ?? props.roundNumber ?? 1),
      expected_revision: Number(pushRec.revision ?? 0),
      ...(op === 'request' || op === 'reject' ? { reason: pushDraft.value.trim() } : {}),
      ...(op === 'offer' ? { consequence: pushDraft.value.trim() } : {}),
      ...(op === 'self' ? { reason: pushDraft.value.trim(), consequence: pushRiskDraft.value.trim() } : {}),
    })
    if (res?.ok === false) throw new Error(res.error || t('requestFailed'))
    pushDraft.value = ''
    pushRiskDraft.value = ''
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    pushBusy.value = false
  }
}

onMounted(() => {
  if (!pendingClickReveal.value && props.animate) startRevealTimer()
})
onBeforeUnmount(stopTimers)
</script>

<template>
  <article
    class="rounded-xl border border-l-[3px] px-3.5 py-2.5 space-y-2 transition-colors"
    :class="{
      'border-[var(--accent-strong)]/60 border-l-[var(--accent-strong)] bg-[var(--accent-soft)]/35 shadow-[0_0_18px_var(--accent-glow)]': revealed && status === 'critical',
      'border-[var(--danger)]/55 border-l-[var(--danger)] bg-[var(--danger-soft)]/60': revealed && status === 'fumble',
      'border-[var(--success)]/45 border-l-[var(--success)] bg-[var(--success-soft)]/45': revealed && status === 'success',
      'border-[var(--danger)]/35 border-l-[var(--danger)] bg-[var(--bg-surface-2)]/85': revealed && status === 'failure',
      'border-[var(--border-subtle)] border-l-[var(--accent)] bg-[var(--bg-surface-2)]/80': !revealed || status === 'unknown',
    }"
    data-testid="check-reveal-card"
  >
    <div class="flex items-center gap-3">
      <span
        class="relative h-11 w-11 shrink-0 rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-1)] grid place-items-center df-display text-lg font-black tabular-nums text-[var(--accent-strong)]"
        :class="{ 'animate-spin': !revealed && !pendingClickReveal }"
      >
        <Sparkles v-if="!revealed" class="h-4 w-4 text-[var(--accent-strong)]" />
        <span v-else>{{ displayScore }}</span>
        <em
          v-if="natBadge"
          class="not-italic absolute -bottom-1.5 left-1/2 -translate-x-1/2 px-1 rounded text-[8px] font-extrabold tracking-wide whitespace-nowrap"
          :class="natBadge === 'NAT 1' ? 'bg-[var(--danger)] text-white' : 'bg-[var(--accent-strong)] text-[var(--accent-fg)]'"
        >
          {{ natBadge }}
        </em>
      </span>

      <div class="min-w-0 flex-1 space-y-0.5">
        <div class="flex flex-wrap items-center gap-1.5">
          <strong class="text-xs font-bold text-[var(--text-primary)] truncate">
            {{ check.actor_name ? `${check.actor_name} · ` : '' }}{{ check.label || check.skill || check.attribute || t('checkLabel') }}
          </strong>
          <span
            v-if="modeBadge"
            class="px-1.5 py-0.5 rounded-full border text-[10px] font-semibold"
            :class="check.advantage_mode === 'advantage'
              ? 'border-[var(--success)]/50 bg-[var(--success-soft)] text-[var(--success)]'
              : 'border-[var(--danger)]/50 bg-[var(--danger-soft)] text-[var(--danger)]'"
          >
            {{ modeBadge }}
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-[var(--text-muted)]">
          <span>{{ check.dice || 'd20' }} · {{ check.attribute || check.skill || t('checkAttribute') }}</span>
          <span v-if="revealed" class="font-mono text-[var(--text-secondary)]">
            <span class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[var(--text-primary)] font-semibold">{{ mathParts.roll }}</span>
            <span>{{ mathParts.modifier }}</span>
            <strong v-if="mathParts.total" class="text-[var(--accent-strong)]">{{ mathParts.total }}</strong>
            <span>{{ mathParts.target }}</span>
          </span>
        </div>
      </div>

      <div class="shrink-0 flex items-center gap-1.5">
        <DfPopover v-if="revealed" align="end" width="w-64">
          <template #trigger>
            <button
              type="button"
              class="h-8 w-8 sm:h-6 sm:w-6 rounded-full grid place-items-center text-[var(--text-muted)] hover:text-[var(--accent-strong)] hover:bg-[var(--bg-hover)] cursor-pointer"
              :title="t('checkExplainTitle')"
            >
              <HelpCircle class="h-3.5 w-3.5" />
            </button>
          </template>
          <div class="space-y-1.5 text-[11.5px] leading-relaxed">
            <strong class="block text-[var(--text-primary)]">{{ t('checkExplainTitle') }}</strong>
            <p class="text-[var(--text-secondary)]">
              {{ mathParts.isLowWins ? t('checkExplainLowWins') : t('checkExplainHighWins') }}
            </p>
            <p class="text-[11px] text-[var(--accent-strong)]">{{ t('playbookDiceTip') }}</p>
          </div>
        </DfPopover>
        <span
          class="px-2.5 py-1 rounded-full border text-[11px] font-bold whitespace-nowrap"
          :class="revealed && status === 'critical'
            ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : revealed && status === 'success'
              ? 'border-[var(--success)]/50 bg-[var(--success-soft)] text-[var(--success)]'
              : revealed && (status === 'failure' || status === 'fumble')
                ? 'border-[var(--danger)]/50 bg-[var(--danger-soft)] text-[var(--danger)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
        >
          {{ revealed ? statusLabel : (pendingClickReveal ? t('checkRevealPending') : t('diceRolling')) }}
        </span>
      </div>
    </div>

    <div v-show="showTray">
      <DiceTray :check="check" :revealed="revealed" :rolling="!revealed && !pendingClickReveal" :animate-reveal="recentReveal" />
    </div>

    <div v-if="pendingClickReveal" class="flex justify-center pt-1">
      <DfButton v-if="canReveal" size="xs" variant="primary" :disabled="busy" @click="emit('reveal', check)">
        {{ t('checkRevealAction') }}
      </DfButton>
      <span v-else class="text-[11px] text-[var(--text-muted)]">{{ t('checkRevealWaiting') }}</span>
    </div>

    <div v-if="revealed && check.luck_decision === 'pending'" class="flex flex-wrap items-center gap-2 pt-1">
      <template v-if="canDecideLuck && !readonly">
        <DfButton size="xs" variant="primary" :disabled="busy" @click="emit('luck', check, true)">
          {{ t('spendLuckForSuccess', { cost: check.luck_cost || 0 }) }}
        </DfButton>
        <DfButton size="xs" variant="ghost" :disabled="busy" @click="emit('luck', check, false)">
          {{ t('keepFailure') }}
        </DfButton>
      </template>
      <span v-else class="text-[11px] text-[var(--text-muted)]">
        {{ t('waitLuckDecision', { name: check.actor_name || check.actor_uid || '' }) }}
      </span>
    </div>
    <p v-else-if="revealed && check.luck_decision === 'spent' && check.luck_spent" class="text-[11px] text-[var(--accent-strong)] font-medium">
      {{ t('luckSpent', { cost: check.luck_spent }) }}
    </p>
    <p v-else-if="revealed && check.luck_decision === 'declined'" class="text-[11px] text-[var(--text-muted)]">
      {{ t('luckDeclined') }}
    </p>

    <!-- Inline Push Decision Controls -->
    <div
      v-if="revealed && check.push && ['pending', 'requested', 'offered'].includes(String(check.push.status))"
      class="rounded-lg border border-[var(--accent-border)]/70 bg-[var(--bg-surface-1)]/80 p-2.5 space-y-2 text-xs"
    >
      <div class="flex items-center justify-between gap-2">
        <strong class="text-[var(--accent-strong)]">
          {{ check.push.status === 'requested' ? t('pushStatusRequested') : check.push.status === 'offered' ? t('pushStatusOffered') : t('pushStatusPending') }}
        </strong>
        <span class="text-[10.5px] font-mono text-[var(--text-muted)]">{{ check.push.status }}</span>
      </div>
      <p v-if="check.push.reason" class="text-[var(--text-secondary)]">{{ t('pushReasonLabel') }}: {{ check.push.reason }}</p>
      <p v-if="check.push.consequence" class="text-[var(--warning)]">{{ t('pushRiskLabel') }}: {{ check.push.consequence }}</p>
      <div v-if="canPushAct && quickSelf" class="space-y-1.5">
        <p class="text-[11px] text-[var(--text-muted)]">{{ t('pushQuickHint') }}</p>
        <input
          v-model="pushDraft"
          type="text"
          :placeholder="t('pushReasonLabel')"
          class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[16px] sm:text-xs text-[var(--text-primary)] outline-none"
        >
        <textarea
          v-model="pushRiskDraft"
          rows="2"
          :placeholder="t('pushRiskLabel')"
          class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 py-1.5 text-[16px] sm:text-xs text-[var(--text-primary)] outline-none resize-y"
        />
        <div class="flex flex-wrap gap-1.5">
          <DfButton size="xs" variant="outline" :loading="pushAiBusy" :disabled="pushBusy || !pushDraft.trim()" @click="suggestRisk">
            {{ t('pushQuickAiBtn') }}
          </DfButton>
          <DfButton size="xs" variant="primary" :loading="pushBusy" :disabled="!pushDraft.trim() || !pushRiskDraft.trim()" @click="runPushOp('self')">
            {{ t('pushConfirmBtn') }}
          </DfButton>
          <DfButton size="xs" variant="ghost" :loading="pushBusy" @click="runPushOp('decline')">
            {{ t('pushDeclineBtn') }}
          </DfButton>
        </div>
      </div>
      <div v-else-if="canPushAct && pushPerms.actionable" class="space-y-1.5">
        <input
          v-if="pushPerms.canDraft"
          v-model="pushDraft"
          type="text"
          :placeholder="pushPerms.canRequest ? t('pushReasonLabel') : t('pushRiskLabel')"
          class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-[16px] sm:text-xs text-[var(--text-primary)] outline-none"
        >
        <div class="flex flex-wrap gap-1.5">
          <DfButton v-if="pushPerms.canRequest" size="xs" variant="primary" :loading="pushBusy" :disabled="!pushDraft.trim()" @click="runPushOp('request')">
            {{ t('pushRequestBtn') }}
          </DfButton>
          <DfButton v-if="pushPerms.canOffer" size="xs" variant="outline" :loading="pushBusy" :disabled="!pushDraft.trim()" @click="runPushOp('offer')">
            {{ t('pushOfferBtn') }}
          </DfButton>
          <DfButton v-if="pushPerms.canReject" size="xs" variant="danger" :loading="pushBusy" :disabled="!pushDraft.trim()" @click="runPushOp('reject')">
            {{ t('pushRejectBtn') }}
          </DfButton>
          <DfButton v-if="pushPerms.canConfirm" size="xs" variant="primary" :loading="pushBusy" @click="runPushOp('confirm')">
            {{ t('pushConfirmBtn') }}
          </DfButton>
          <DfButton v-if="pushPerms.canDecline" size="xs" variant="ghost" :loading="pushBusy" @click="runPushOp('decline')">
            {{ t('pushDeclineBtn') }}
          </DfButton>
        </div>
      </div>
    </div>

    <div v-if="revealed" class="flex flex-wrap items-center justify-between gap-2 pt-1.5 border-t border-[var(--border-subtle)]/70 text-[11px] text-[var(--text-muted)]">
      <details class="flex-1 min-w-0">
        <summary class="cursor-pointer hover:text-[var(--text-primary)]">{{ t('checkDetails') }}</summary>
        <div class="mt-1.5 space-y-1 text-[var(--text-secondary)]">
          <CocDiceFaces v-if="check.dice_mechanic === 'coc_bonus_penalty' && check.percentile_dice" :dice="check.percentile_dice" />
          <div v-else-if="diceChips.length" class="flex flex-wrap gap-1.5">
            <span
              v-for="(chip, index) in diceChips"
              :key="index"
              class="inline-flex items-baseline gap-1 px-2 py-0.5 rounded-md border font-mono text-[11px]"
              :class="chip.taken ? 'border-[var(--accent-strong)] text-[var(--accent-strong)] font-bold bg-[var(--accent-soft)]' : 'border-dashed border-[var(--border-subtle)] text-[var(--text-muted)]'"
            >
              <span>{{ chip.value }}</span>
              <small v-if="chip.taken" class="font-sans text-[10px]">{{ t('checkDiceTaken') }}</small>
            </span>
          </div>
          <p class="font-mono">{{ t('checkCalculation', { calculation: mathText }) }}</p>
          <p v-if="typeof check.hard_threshold === 'number'">
            {{ t('checkSuccessLevels', { normal: check.threshold ?? 0, hard: check.hard_threshold ?? 0, extreme: check.extreme_threshold ?? 0 }) }}
          </p>
          <p v-if="check.modifier_breakdown">{{ t('checkModifierBreakdown', { detail: check.modifier_breakdown }) }}</p>
          <p v-if="plannerSources">{{ plannerSources }}</p>
        </div>
      </details>
      <div class="flex items-center gap-2 shrink-0">
        <span v-if="clickMode && reveal" class="text-[10.5px] text-[var(--text-muted)]">
          {{ t('checkRevealBy', { name: revealerName || reveal.by || '' }) }}
        </span>
        <button
          v-if="!pendingDecision"
          type="button"
          class="px-2.5 py-0.5 rounded-full border border-[var(--border-subtle)] text-[10.5px] text-[var(--text-muted)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] cursor-pointer"
          data-testid="dice-tray-toggle"
          :aria-expanded="showTray"
          @click="toggleTray"
        >
          {{ showTray ? t('diceTrayHide') : t('diceTrayShow') }}
        </button>
      </div>
    </div>
  </article>
</template>
