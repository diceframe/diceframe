<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { AlertCircle, Check, Dices, Sparkles, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { GameDetail } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { playDeepApi } from '@/features/rulesets/api'
import { suggestPushRisk } from '@/features/play/pushRisk'
import { canDecideLuckCheck, pushDecisionPermissions } from './playActionPermissions'

const props = withDefaults(defineProps<{
  gameKey: string
  game: GameDetail | null
  actorId?: string
  isGm?: boolean
  pushQuickConfirm?: boolean
}>(), { actorId: '', isGm: false, pushQuickConfirm: true })

const emit = defineEmits<{ refresh: [] }>()
const { locale, t } = useAppLocale()
const toast = useToastStore()
const busyId = ref('')
const pushAiBusyId = ref('')
const pushDrafts = reactive<Record<string, string>>({})
const pushRiskDrafts = reactive<Record<string, string>>({})

const rawGame = computed(() => (props.game || {}) as unknown as Record<string, unknown>)

const pendingLuckChecks = computed<Array<Record<string, unknown>>>(() => {
  const list = rawGame.value.pending_luck_decisions || rawGame.value.pending_luck_checks || rawGame.value.pending_checks
  return Array.isArray(list) ? (list as Array<Record<string, unknown>>) : []
})

const pendingPushChecks = computed<Array<Record<string, unknown>>>(() => {
  const list = rawGame.value.pending_push_decisions
  return Array.isArray(list) ? (list as Array<Record<string, unknown>>) : []
})

const pendingDecisions = computed<Array<Record<string, unknown>>>(() => {
  const list = rawGame.value.pending_decisions
  return Array.isArray(list) ? (list as Array<Record<string, unknown>>) : []
})

const hasAny = computed(() =>
  pendingLuckChecks.value.length > 0 || pendingPushChecks.value.length > 0 || pendingDecisions.value.length > 0,
)

function pushObj(chk: Record<string, unknown>): Record<string, unknown> {
  return (chk.push && typeof chk.push === 'object' ? chk.push : {}) as Record<string, unknown>
}

function canDecideLuck(chk: Record<string, unknown>): boolean {
  return canDecideLuckCheck(chk, props.actorId || '', Boolean(props.isGm))
}

function pushPerms(chk: Record<string, unknown>) {
  return pushDecisionPermissions(chk, props.actorId || '', Boolean(props.isGm), props.pushQuickConfirm !== false)
}

function pushKey(chk: Record<string, unknown>, idx: number): string {
  return String(chk.check_id || chk.id || idx)
}

async function handleLuck(checkId: string, spend: boolean) {
  busyId.value = checkId
  try {
    await gamesApi.checkLuck(props.gameKey, checkId, spend)
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyId.value = ''
  }
}

async function handlePushOp(
  chk: Record<string, unknown>,
  operation: 'request' | 'offer' | 'reject' | 'confirm' | 'decline' | 'self',
) {
  const checkId = String(chk.check_id || chk.id || '')
  if (!checkId) return
  const p = pushObj(chk)
  const draft = (pushDrafts[checkId] || '').trim()
  const risk = (pushRiskDrafts[checkId] || '').trim()
  busyId.value = checkId
  try {
    const res = await playDeepApi.pushDecision(props.gameKey, checkId, operation, {
      run_id: String(p.run_id || rawGame.value.run_id || ''),
      round_number: Number(p.round ?? rawGame.value.round_number ?? 1),
      expected_revision: Number(p.revision ?? 0),
      ...(operation === 'request' || operation === 'reject' ? { reason: draft } : {}),
      ...(operation === 'offer' ? { consequence: draft } : {}),
      ...(operation === 'self' ? { reason: draft, consequence: risk } : {}),
    })
    if (res?.ok === false) throw new Error(res.error || t('operationFailed'))
    pushDrafts[checkId] = ''
    pushRiskDrafts[checkId] = ''
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyId.value = ''
  }
}

async function suggestRisk(chk: Record<string, unknown>) {
  const checkId = String(chk.check_id || chk.id || '')
  if (!checkId || pushAiBusyId.value) return
  const reason = (pushDrafts[checkId] || '').trim()
  if (!reason) return
  pushAiBusyId.value = checkId
  try {
    const text = await suggestPushRisk({
      locale: locale.value,
      skill: String(chk.skill || chk.label || chk.formula || ''),
      actorName: String(chk.actor_name || ''),
      reason,
      scene: String(props.game?.scene || ''),
    })
    if (!text) {
      toast.error(t('pushQuickAiFailed'))
      return
    }
    pushRiskDrafts[checkId] = text
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    pushAiBusyId.value = ''
  }
}

async function handleDecision(decisionId: string, choice: unknown) {
  busyId.value = decisionId
  try {
    await gamesApi.resolveDecision(props.gameKey, decisionId, {
      choice,
      option: choice,
      approved: choice === true || choice === 'approve',
    })
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyId.value = ''
  }
}
</script>

<template>
  <div v-if="hasAny" class="shrink-0 px-4 md:px-6 pt-2.5">
    <div class="mx-auto w-full max-w-[840px] space-y-2">
      <!-- Pending Luck Checks -->
      <div
        v-for="(chk, idx) in pendingLuckChecks"
        :key="`luck-${String(chk.check_id || chk.id || idx)}`"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-4 py-2.5 flex flex-wrap items-center justify-between gap-2.5"
      >
        <div class="flex items-center gap-2 min-w-0 text-xs">
          <Dices class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
          <strong class="text-[var(--text-primary)] truncate">{{ chk.skill || chk.label || chk.formula || 'Check' }}</strong>
          <span v-if="chk.prompt || chk.summary" class="text-[var(--text-secondary)] truncate">{{ chk.prompt || chk.summary }}</span>
        </div>
        <div class="flex items-center gap-1.5 shrink-0">
          <template v-if="canDecideLuck(chk)">
            <DfButton size="xs" variant="primary" :loading="busyId === String(chk.check_id || chk.id)" @click="handleLuck(String(chk.check_id || chk.id), true)">
              <Sparkles class="h-3.5 w-3.5" />
              <span>{{ t('spendLuck') }}</span>
            </DfButton>
            <DfButton size="xs" variant="ghost" @click="handleLuck(String(chk.check_id || chk.id), false)">
              {{ t('skipLuck') }}
            </DfButton>
          </template>
          <span v-else class="text-[11px] text-[var(--text-muted)]">{{ t('waiting') }}</span>
        </div>
      </div>

      <!-- Pending 5-Step Push Decisions -->
      <div
        v-for="(chk, idx) in pendingPushChecks"
        :key="`push-${String(chk.check_id || chk.id || idx)}`"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)]/95 px-4 py-3 space-y-2.5 text-xs"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <Dices class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
            <strong class="text-[var(--text-primary)]">{{ chk.skill || chk.label || 'Check' }}</strong>
            <span class="text-[var(--text-muted)]">
              {{ pushObj(chk).status === 'requested'
                ? t('pushStatusRequested')
                : pushObj(chk).status === 'offered'
                  ? t('pushStatusOffered')
                  : t('pushStatusPending') }}
            </span>
          </div>
          <span v-if="pushObj(chk).status" class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] font-mono text-[10.5px]">
            {{ pushObj(chk).status }}
          </span>
        </div>

        <p v-if="pushObj(chk).reason" class="text-[var(--text-secondary)]">
          <strong>{{ t('pushReasonLabel') }}:</strong> {{ pushObj(chk).reason }}
        </p>
        <p v-if="pushObj(chk).consequence" class="text-[var(--warning)]">
          <strong>{{ t('pushRiskLabel') }}:</strong> {{ pushObj(chk).consequence }}
        </p>

        <div v-if="['pending', 'requested', 'offered'].includes(String(pushObj(chk).status || 'pending'))" class="space-y-2">
          <template v-if="pushPerms(chk).canSelf">
            <p class="text-[11px] text-[var(--text-muted)]">{{ t('pushQuickHint') }}</p>
            <input
              v-model="pushDrafts[pushKey(chk, idx)]"
              type="text"
              :placeholder="t('pushReasonLabel')"
              class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 text-xs text-[var(--text-primary)]"
            >
            <textarea
              v-model="pushRiskDrafts[pushKey(chk, idx)]"
              rows="2"
              :placeholder="t('pushRiskLabel')"
              class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-1.5 text-xs text-[var(--text-primary)] resize-y"
            />
            <div class="flex flex-wrap items-center gap-1.5">
              <DfButton
                size="xs"
                variant="outline"
                :loading="pushAiBusyId === pushKey(chk, idx)"
                :disabled="busyId === pushKey(chk, idx) || !String(pushDrafts[pushKey(chk, idx)] || '').trim()"
                @click="suggestRisk(chk)"
              >
                {{ t('pushQuickAiBtn') }}
              </DfButton>
              <DfButton
                size="xs"
                variant="primary"
                :loading="busyId === pushKey(chk, idx)"
                :disabled="!String(pushDrafts[pushKey(chk, idx)] || '').trim() || !String(pushRiskDrafts[pushKey(chk, idx)] || '').trim()"
                @click="handlePushOp(chk, 'self')"
              >
                {{ t('pushConfirmBtn') }}
              </DfButton>
              <DfButton
                size="xs"
                variant="ghost"
                :loading="busyId === pushKey(chk, idx)"
                @click="handlePushOp(chk, 'decline')"
              >
                {{ t('pushDeclineBtn') }}
              </DfButton>
            </div>
          </template>
          <template v-else>
            <input
              v-if="pushPerms(chk).canDraft"
              v-model="pushDrafts[String(chk.check_id || chk.id || idx)]"
              type="text"
              :placeholder="pushObj(chk).status === 'pending' ? t('pushReasonLabel') : t('pushRiskLabel')"
              class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 text-xs text-[var(--text-primary)]"
            >
            <div class="flex flex-wrap items-center gap-1.5">
              <DfButton
                v-if="pushPerms(chk).canRequest"
                size="xs"
                variant="primary"
                :loading="busyId === String(chk.check_id || chk.id)"
                @click="handlePushOp(chk, 'request')"
              >
                {{ t('pushRequestBtn') }}
              </DfButton>
              <DfButton
                v-if="pushPerms(chk).canOffer"
                size="xs"
                variant="outline"
                :loading="busyId === String(chk.check_id || chk.id)"
                @click="handlePushOp(chk, 'offer')"
              >
                {{ t('pushOfferBtn') }}
              </DfButton>
              <DfButton
                v-if="pushPerms(chk).canReject"
                size="xs"
                variant="danger"
                :loading="busyId === String(chk.check_id || chk.id)"
                @click="handlePushOp(chk, 'reject')"
              >
                {{ t('pushRejectBtn') }}
              </DfButton>
              <DfButton
                v-if="pushPerms(chk).canConfirm"
                size="xs"
                variant="primary"
                :loading="busyId === String(chk.check_id || chk.id)"
                @click="handlePushOp(chk, 'confirm')"
              >
                {{ t('pushConfirmBtn') }}
              </DfButton>
              <DfButton
                v-if="pushPerms(chk).canDecline"
                size="xs"
                variant="ghost"
                :loading="busyId === String(chk.check_id || chk.id)"
                @click="handlePushOp(chk, 'decline')"
              >
                {{ t('pushDeclineBtn') }}
              </DfButton>
              <span v-if="!pushPerms(chk).actionable" class="text-[11px] text-[var(--text-muted)]">{{ t('waiting') }}</span>
            </div>
          </template>
        </div>
      </div>

      <!-- Pending GM / Ruleset Decisions -->
      <div
        v-for="(dec, idx) in pendingDecisions"
        :key="`dec-${String(dec.id || dec.decision_id || idx)}`"
        class="rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface-2)]/90 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2.5"
      >
        <div class="flex items-center gap-2 min-w-0 text-xs">
          <AlertCircle class="h-4 w-4 text-[var(--warning)] shrink-0" />
          <strong class="text-[var(--text-primary)] truncate">{{ dec.title || dec.prompt || dec.kind || 'Decision' }}</strong>
        </div>
        <div class="flex flex-wrap items-center gap-1.5 shrink-0">
          <template v-if="Array.isArray(dec.options) && dec.options.length">
            <DfButton
              v-for="(opt, oIdx) in dec.options"
              :key="oIdx"
              size="xs"
              variant="outline"
              :loading="busyId === String(dec.id || dec.decision_id)"
              @click="handleDecision(String(dec.id || dec.decision_id), typeof opt === 'string' ? opt : (opt as Record<string, unknown>).id || (opt as Record<string, unknown>).value)"
            >
              {{ typeof opt === 'string' ? opt : (opt as Record<string, unknown>).label || (opt as Record<string, unknown>).name || opt }}
            </DfButton>
          </template>
          <template v-else>
            <DfButton size="xs" variant="primary" :loading="busyId === String(dec.id || dec.decision_id)" @click="handleDecision(String(dec.id || dec.decision_id), 'approve')">
              <Check class="h-3.5 w-3.5" />
              <span>{{ t('approve') }}</span>
            </DfButton>
            <DfButton size="xs" variant="danger" @click="handleDecision(String(dec.id || dec.decision_id), 'reject')">
              <X class="h-3.5 w-3.5" />
              <span>{{ t('reject') }}</span>
            </DfButton>
          </template>
        </div>
      </div>
    </div>
  </div>
</template>
