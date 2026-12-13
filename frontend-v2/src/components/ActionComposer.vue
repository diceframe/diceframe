<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { NIcon } from 'naive-ui'
import { ArrowRight, Compass, Eye, MessageCircle, Swords } from 'lucide-vue-next'
import { MicOutline, StopCircleOutline, CloseOutline, ChevronDownOutline, ChevronUpOutline } from '@vicons/ionicons5'
import { api, ApiError } from '@/api/client'
import type { ActionSubmitResponse, GameDetail, Player } from '@/api/types'
import { useLocale } from '@/composables/useLocale'
import { hasFinePointer, primaryModifierLabel } from '@/utils/platformKey'
import { appendDictated, asrLanguageFor, initializeAsr, useVoiceInput, voiceInputSupported } from '@/utils/asr'
import ActionRecoveryBanner from '@/features/play/recovery/ActionRecoveryBanner.vue'
import ActionCheckOptions from '@/features/play/ActionCheckOptions.vue'
import ActionHandFan, { type ActionHandItem } from '@/features/play/shell/ActionHandFan.vue'
import { useActionSkill } from '@/features/play/useActionSkill'
import { useQuickActionVisibility } from '@/features/play/preferences/useQuickActionVisibility'
import { gamePreferencesCopy } from '@/features/game-preferences/copy'
import { composerDetailsLabel } from '@/features/play/surface/copy'
import {
  actionRecoveryMessage,
  actionRecoveryConfirmedMessage,
  type ActionRecoveryCode,
} from '@/features/play/recovery/copy'
import {
  clearActionRecovery,
  useActionRecovery,
  type ActionRecoveryIdentity,
  type ActionRecoveryRecord,
  type ActionRecoverySnapshot,
} from '@/features/play/recovery/useActionRecovery'

const props = defineProps<{ gameKey: string; userId: string; detail: GameDetail; player?: Player; disabled?: boolean; recoveryRefreshToken?: string }>()
const emit = defineEmits<{
  refresh: [token?: string]
  processing: [value: boolean]
  'recovery-status': [value: { count: number; message: string }]
}>()
const { t, locale } = useLocale()
const c = computed(() => gamePreferencesCopy(locale.value))
const { visible: suggestionsVisible, toggle: toggleSuggestions } = useQuickActionVisibility(
  computed(() => props.gameKey), computed(() => props.userId), computed(() => props.detail.quick_actions_enabled !== false),
)

const text = ref(''), busy = ref(false), notice = ref('')
const textarea = ref<HTMLTextAreaElement | null>(null)
const recoveryBanner = ref<HTMLElement | null>(null)
const identity = computed<ActionRecoveryIdentity>(() => ({
  gameKey: props.gameKey,
  runId: String(props.detail.run_id || ''),
  actorId: props.userId,
  round: Math.max(0, Number(props.detail.round_number || 0)),
}))
const { snapshot, save, read } = useActionRecovery(identity)
const recovery = computed(() => snapshot.value?.recovery || null)
const requiresRefresh = computed(() => recovery.value?.kind === 'refresh')
const identityKey = computed(() => JSON.stringify(identity.value))
const { skills, selectedSkill, clear: clearSelectedSkill } = useActionSkill(identityKey, computed(() => props.player))
let submitSerial = 0
let activeAttempt: { serial: number; identityKey: string } | null = null
let disposed = false

const own = computed(() => props.detail.multiplayer?.submitted_actions?.find(a => a.user_id === props.userId))
const hint = computed(() => props.detail.solo_mode ? t('soloHint') : own.value ? t('submittedHint', { count: own.value.revision_count || 1 }) : t('defaultHint'))
// 桌面端把键盘提交方式写进占位符；触屏设备没有物理键盘，保持原文案。
const submitModifier = primaryModifierLabel()
const actionPlaceholder = computed(() => (hasFinePointer()
  ? t('actionPlaceholderShortcut', { modifier: submitModifier })
  : t('actionPlaceholder')))
const defaultQuickActions = computed<ActionHandItem[]>(() => {
  const base: ActionHandItem[] = [
    { text: t('quickObserve'), icon: Eye, medallion: 'explore' },
    { text: t('quickExplore'), icon: Compass, medallion: 'scene' },
    { text: t('quickTalk'), icon: MessageCircle, medallion: 'talk' },
    { text: t('quickPrepareCombat'), icon: Swords, medallion: 'combat' },
  ]
  return base.map(action => ({ ...action, text: action.text.toLocaleLowerCase(locale.value) }))
})
// Generated suggestions have no semantic action ID: never guess from their order or translated text.
const quickActions = computed<ActionHandItem[]>(() => props.detail.quick_actions?.length
  ? props.detail.quick_actions.map(text => ({ text, icon: ArrowRight, medallion: 'dice' }))
  : defaultQuickActions.value)
const locked = computed(() => props.disabled || busy.value || requiresRefresh.value)

function hydrateRecovery() {
  const current = read()
  text.value = current?.draft || ''
}

function draftChanged(value: string) {
  const current = snapshot.value
  if (!value.trim() && !current?.recovery) {
    clearActionRecovery(identity.value)
    return
  }
  save(value, current?.recovery || null)
}

function codeOf(error: unknown): ActionRecoveryCode {
  const code = typeof ApiError === 'function' && error instanceof ApiError
    ? error.code
    : error && typeof error === 'object' && 'code' in error
      ? String((error as { code?: unknown }).code || '')
      : ''
  if (code === 'ROUND_PROCESSING_FAILED' || code === 'ROUND_POST_COMMIT_FAILED' || code === 'ROUND_NOT_PROCESSED' || code === 'CHECK_MODEL_NOT_CONFIGURED' || code === 'ROUND_ROLLBACK_FAILED') return code
  return 'UNKNOWN'
}

function showRecovery(error: unknown) {
  const code = codeOf(error)
  const kind: ActionRecoveryRecord['kind'] = code === 'ROUND_PROCESSING_FAILED' ? 'editable' : 'refresh'
  const record: ActionRecoveryRecord = {
    code,
    message: actionRecoveryMessage(locale.value, code),
    kind,
    createdAt: Date.now(),
  }
  save(text.value, record)
}

function sameIdentityKey(key: string) { return key === identityKey.value }

function clearRecovery(attemptIdentityKey = identityKey.value) {
  if (!sameIdentityKey(attemptIdentityKey)) return
  clearActionRecovery(identity.value)
  snapshot.value = null
}

function recoveryToken(value: ActionRecoverySnapshot | null = snapshot.value): string {
  if (!value?.recovery) return ''
  return JSON.stringify({
    identity: value.identity,
    updatedAt: value.updatedAt,
    code: value.recovery.code,
    createdAt: value.recovery.createdAt,
  })
}

function requestRecoveryRefresh() {
  const token = recoveryToken()
  if (token) emit('refresh', token)
}

watch(identity, () => {
  if (activeAttempt && !sameIdentityKey(activeAttempt.identityKey)) {
    submitSerial++
    activeAttempt = null
    if (busy.value) { busy.value = false; emit('processing', false) }
  }
  hydrateRecovery()
}, { immediate: true })
watch(text, value => { draftChanged(value) })
watch(recovery, value => emit('recovery-status', { count: value ? 1 : 0, message: value?.message || '' }), { immediate: true })
watch(() => props.recoveryRefreshToken, value => {
  const current = recovery.value
  if (!value || !current || !requiresRefresh.value || value !== recoveryToken()) return
  if (current.code === 'ROUND_POST_COMMIT_FAILED') {
    text.value = ''
    clearSelectedSkill()
    clearRecovery()
    return
  }
  save(text.value, { ...current, kind: 'editable', message: actionRecoveryConfirmedMessage(locale.value), createdAt: Date.now() })
})

const micAvailable = computed(() => voiceInputSupported())
const {
  recording, transcribing, errorCode, serverMessage, elapsedSeconds,
  toggle: toggleVoice, release: releaseVoice,
} = useVoiceInput({
  gameKey: props.gameKey,
  lang: () => asrLanguageFor(locale.value),
  onText: chunk => { text.value = appendDictated(text.value, chunk) },
})

const dictationError = computed(() => {
  if (errorCode.value === 'asr-mic-denied') return t('asrMicDenied')
  if (errorCode.value === 'asr-record-failed') return t('asrRecordFailed')
  if (errorCode.value === 'asr-failed') return t('asrFailed')
  return serverMessage.value
})

// 用户可手动关掉错误条；新错误出现时重新显示
const dictationErrorDismissed = ref(false)
watch(dictationError, value => { if (!value) dictationErrorDismissed.value = false })
function dismissDictationError() { dictationErrorDismissed.value = true }

onMounted(() => { void initializeAsr() })

watch(locked, value => { if (value) releaseVoice() })

function resetSubmissionState() {
  notice.value = ''
}

const ownSignature = computed(() => own.value
  ? JSON.stringify([own.value.text, own.value.revision_count])
  : '')

watch(
  [() => props.detail.round_number, ownSignature],
  ([roundNumber, signature], [previousRoundNumber, previousSignature]) => {
    if (roundNumber !== previousRoundNumber || (previousSignature && !signature)) {
      resetSubmissionState()
    }
  },
)

const lastAppliedQuickAction = ref('')

function applyQuickAction(actionText: string) {
  const current = text.value.trim()
  if (
    !current
    || current === lastAppliedQuickAction.value
    || quickActions.value.some(item => item.text.trim() === current)
  ) {
    text.value = actionText
  } else if (!current.includes(actionText)) {
    text.value = `${text.value.trimEnd()}\n${actionText}`
  }
  lastAppliedQuickAction.value = actionText
  textarea.value?.focus()
}

async function submit() {
  const action = text.value.trim()
  if (!action || locked.value) return
  releaseVoice()
  const attemptIdentityKey = identityKey.value
  const serial = ++submitSerial
  activeAttempt = { serial, identityKey: attemptIdentityKey }
  busy.value = true; notice.value = ''; clearRecovery(attemptIdentityKey); emit('processing', true)
  try {
    const r = await api<ActionSubmitResponse>(`/games/${encodeURIComponent(props.gameKey)}/action`, { method: 'POST', body: JSON.stringify({ text: action, ...(selectedSkill.value ? { selected_skill: selectedSkill.value } : {}) }) })
    if (disposed || activeAttempt?.serial !== serial || !sameIdentityKey(attemptIdentityKey)) return
    text.value = ''
    clearSelectedSkill()
    notice.value = r.phase === 'luck' ? t('luckDecisionRequired') : t('actionRecorded')
    emit('refresh')
  } catch (e: unknown) {
    if (disposed || activeAttempt?.serial !== serial || !sameIdentityKey(attemptIdentityKey)) return
    showRecovery(e)
  } finally {
    if (disposed || activeAttempt?.serial !== serial || !sameIdentityKey(attemptIdentityKey)) return
    activeAttempt = null; busy.value = false; emit('processing', false)
  }
}

function focusComposer() { textarea.value?.focus() }
function focusRecovery() {
  const target = requiresRefresh.value
    ? recoveryBanner.value?.querySelector<HTMLElement>('button')
    : textarea.value
  if (!target) return
  target.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
  target.focus()
}
defineExpose({ focusRecovery })

onUnmounted(() => {
  disposed = true; submitSerial++; activeAttempt = null
  emit('recovery-status', { count: 0, message: '' })
  if (busy.value) emit('processing', false)
})
</script>

<template>
  <div class="composer">
    <div class="composer-head">
      <div class="composer-title-row">
        <strong>{{ t('composerTitle') }}</strong>
        <details v-if="hint" class="composer-guidance">
          <summary>{{ composerDetailsLabel(locale) }}</summary>
          <p>{{ hint }}</p>
        </details>
      </div>
      <div class="composer-tools">
        <button type="button" class="quick-actions-toggle" data-testid="quick-actions-toggle"
          :aria-expanded="suggestionsVisible" :aria-label="suggestionsVisible ? c.hideSuggestions : c.showSuggestions"
          :title="c.personalSuggestionsHint" @click="toggleSuggestions">
          {{ c.suggestions }}<NIcon :component="suggestionsVisible ? ChevronUpOutline : ChevronDownOutline" />
        </button>
        <slot name="tools" />
      </div>
    </div>
    <ActionHandFan
      v-if="suggestionsVisible"
      :items="quickActions"
      :generated="Boolean(detail.quick_actions?.length)"
      :disabled="locked"
      :label="t('quickActions')"
      @select="applyQuickAction"
    />
    <div v-if="dictationError && !dictationErrorDismissed" class="dictation-status error">
      <span class="dictation-error-copy">{{ dictationError }}</span>
      <button type="button" class="dictation-error-close" :aria-label="t('close')" @click="dismissDictationError">
        <NIcon :component="CloseOutline" />
      </button>
    </div>
    <div v-else-if="recording" class="dictation-status">{{ t('asrRecording', { seconds: elapsedSeconds }) }}</div>
    <div v-else-if="transcribing" class="dictation-status">{{ t('asrTranscribing') }}</div>
    <div v-if="recovery" ref="recoveryBanner">
      <ActionRecoveryBanner
        :message="recovery.message"
        :requires-refresh="requiresRefresh"
        @refresh="requestRecoveryRefresh"
        @focus="focusComposer"
      />
    </div>
    <!-- 宿主级提示条（如房主预览模式）；紧贴输入框，而不是藏在顶部工具栏。 -->
    <slot name="before-input" />
    <div class="composer-row" :class="{ 'has-dictation': micAvailable, 'has-skill': skills.length > 0 }">
      <div class="composer-input" data-testid="composer-input">
        <div class="composer-description">
          <textarea ref="textarea" v-model="text" :disabled="locked" :placeholder="actionPlaceholder" @keydown.ctrl.enter.prevent="submit()" @keydown.meta.enter.prevent="submit()" />
          <button
            v-if="micAvailable"
            type="button"
            class="dictation-toggle"
            :class="{ active: recording }"
            :title="recording ? t('asrStop') : t('asrVoice')"
            :aria-label="recording ? t('asrStop') : t('asrVoice')"
            :aria-pressed="recording"
            :disabled="transcribing || (locked && !recording)"
            @click="toggleVoice()"
          >
            <NIcon :component="recording ? StopCircleOutline : MicOutline" />
          </button>
        </div>
        <div class="composer-input-actions">
          <ActionCheckOptions v-model="selectedSkill" :skills="skills" :disabled="locked" />
          <button class="primary" @click="submit()" :disabled="locked || !text.trim()">{{ busy ? t('processing') : t('action') }}</button>
        </div>
      </div>
    </div>
    <div v-if="notice" class="notice">{{ notice }}</div>
  </div>
</template>

<style scoped>
.composer .composer-head { align-items: center; }
.composer .composer-title-row { flex: 1; flex-wrap: wrap; align-items: center; }
.composer .composer-title-row > strong { flex-shrink: 0; white-space: nowrap; }
.composer-guidance { min-width: 0; color: var(--df-text-muted); font-size: 12.5px; }
.composer-guidance[open] { flex-basis: 100%; }
.composer-guidance summary {
  display: inline-flex; align-items: center; gap: 6px;
  min-height: 26px; padding: 2px 10px; margin-left: 2px;
  border: 1px solid var(--df-border-soft); border-radius: 999px;
  background: color-mix(in srgb, var(--df-surface-2) 55%, transparent);
  line-height: 1.2; cursor: pointer; list-style: none;
}
.composer-guidance summary::-webkit-details-marker { display: none; }
.composer-guidance summary::before {
  content: ''; width: 0; height: 0;
  border-left: 5px solid currentColor;
  border-top: 4px solid transparent;
  border-bottom: 4px solid transparent;
  transition: transform .15s ease;
}
.composer-guidance[open] summary::before { transform: rotate(90deg); }
.composer-guidance summary:hover { color: var(--df-text); border-color: color-mix(in srgb, var(--df-interactive) 45%, var(--df-border-soft)); }
.composer-guidance summary:focus-visible { outline: 2px solid var(--df-interactive); outline-offset: 2px; }
.composer-guidance p { margin: 8px 0 8px; line-height: 1.5; overflow-wrap: anywhere; }
.composer-tools { display: flex; align-items: center; gap: 6px; flex-shrink: 0; margin-left: auto; }
.quick-actions-toggle { display: inline-flex; align-items: center; justify-content: center; gap: 5px; height: 34px; min-height: 34px; padding: 0 12px; border-radius: 8px; font-size: 12px; line-height: 1; white-space: nowrap; color: var(--df-interactive-strong); border-color: color-mix(in srgb, var(--df-interactive) 36%, var(--df-border-soft)); background: color-mix(in srgb, var(--df-interactive) 9%, var(--df-control-bg)); }
.composer { container: action-composer / inline-size; }
.composer .quick-actions {
  display: flex;
  flex-wrap: nowrap;
  gap: 8px;
  margin-bottom: 8px;
  padding: 4px;
  overflow: auto;
  scrollbar-width: thin;
}
.composer .quick-actions.is-generated { flex-wrap: wrap; max-height: 176px; }
.composer .quick-actions::-webkit-scrollbar { width: 6px; height: 6px; }
.composer .quick-actions button {
  display: inline-flex;
  flex: 0 1 auto;
  align-items: center;
  justify-content: flex-start;
  gap: 8px;
  min-width: 0;
  max-width: 100%;
  min-height: 44px;
  padding: 8px 12px;
  border-radius: 999px;
  font-size: 14px;
  line-height: 1.4;
  text-align: start;
  white-space: normal;
}
.composer .quick-actions button > svg { flex: none; color: currentColor; }
.quick-action-label { min-width: 0; overflow-wrap: anywhere; }
.composer .quick-actions button:focus-visible { outline: 2px solid var(--df-interactive); outline-offset: 2px; }
@container action-composer (max-width: 480px) {
  .composer .quick-actions:not(.is-generated) { gap: 4px; }
  .composer .quick-actions:not(.is-generated) button { flex: 1 1 0; justify-content: center; gap: 4px; padding-inline: 4px; font-size: 12px; }
  .composer .quick-actions.is-generated button { flex-basis: 100%; border-radius: var(--df-radius-md); }
}

.composer .composer-row {
  grid-template-columns: minmax(0, 1fr);
  align-items: stretch;
}

.composer-input {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 64px;
  gap: 6px;
  min-width: 0;
  padding: 6px;
  border: 1px solid color-mix(in srgb, var(--df-interactive) 36%, var(--df-border-soft));
  border-radius: var(--df-radius-md);
  background: var(--df-control-bg);
  box-shadow: inset 0 1px 12px color-mix(in srgb, var(--df-canvas) 18%, transparent);
}

.composer-input:focus-within { border-color: var(--df-interactive); }
.composer .has-skill .composer-input { grid-template-columns: minmax(0, 1fr) 80px; }
.composer-description { display: flex; flex-direction: column; min-width: 0; }
.composer .composer-description > textarea {
  flex: 1;
  box-sizing: border-box;
  width: 100%;
  height: 88px;
  min-height: 88px;
  padding: 6px;
  border: 0;
  outline: 0;
  background: transparent;
  box-shadow: none;
  resize: vertical;
}
.composer .has-dictation .composer-description > textarea { height: 52px; min-height: 52px; }
.composer-input-actions { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.composer-input-actions > .primary { flex: 1; width: 100%; min-width: 0; min-height: 38px; padding-inline: 6px; }
.composer .composer-description .dictation-toggle { flex: none; align-self: flex-start; width: 32px; min-width: 32px; height: 32px; min-height: 32px; margin-top: 4px; }
.composer-row .action-check-options { flex: none; align-self: stretch; min-width: 0; }

.dictation-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 44px;
  padding: 0;
  border: 1px solid color-mix(in srgb, var(--df-interactive) 38%, var(--df-border-soft));
  border-radius: var(--df-radius-md);
  color: var(--df-text-secondary);
  background: color-mix(in srgb, var(--df-interactive) 10%, var(--df-control-bg));
  font-size: 19px;
}

.dictation-toggle.active {
  border-color: color-mix(in srgb, var(--df-danger) 55%, var(--df-border-soft));
  color: var(--df-danger-strong);
  background: color-mix(in srgb, var(--df-danger) 12%, transparent);
}

.dictation-toggle:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.dictation-status {
  margin-bottom: 7px;
  padding: 6px 10px;
  border: 1px solid color-mix(in srgb, var(--df-interactive) 32%, var(--df-border-soft));
  border-radius: 6px;
  color: var(--df-text);
  background: color-mix(in srgb, var(--df-interactive) 8%, transparent);
  font-size: 12px;
  line-height: 1.5;
}

.dictation-status.error {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  border-color: color-mix(in srgb, var(--df-danger) 38%, var(--df-border-soft));
  color: var(--df-danger-strong);
  background: color-mix(in srgb, var(--df-danger) 8%, transparent);
}

.dictation-error-copy {
  min-width: 0;
  overflow-wrap: anywhere;
}

.dictation-error-close {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: inherit;
  cursor: pointer;
  font-size: 14px;
}

.dictation-error-close:hover {
  background: color-mix(in srgb, var(--df-danger) 16%, transparent);
}

@media (pointer: coarse), (max-width: 800px) {
  .composer-guidance summary, .quick-actions-toggle, .quick-actions button { min-height: 44px; }
}

@container action-composer (max-width: 260px) {
  .composer-input { grid-template-columns: minmax(0, 1fr) 56px; }
  .composer .has-skill .composer-input { grid-template-columns: minmax(0, 1fr) 72px; }
}
</style>
