<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Check, Lock } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import {
  campaignEnumLabel,
  campaignSplitLines,
  campaignToneOptions,
  canonicalTableRule,
  localizeTableRule,
} from './campaignSupport'

const props = withDefaults(defineProps<{
  campaign: JsonRecord
  session: JsonRecord
  actions: JsonRecord[]
  isGm?: boolean
  busy?: boolean
  hasAdventure?: boolean
}>(), {
  isGm: false,
  busy: false,
  hasAdventure: false,
})

const emit = defineEmits<{
  submit: [payload: JsonRecord]
}>()

const { t } = useAppLocale()
const responseComment = ref('')
const initializedRevision = ref(-1)

const agreement = reactive({
  tone: 'Heroic adventure',
  difficulty: 'standard',
  content_rating: 'teen',
  session_length_minutes: 120,
  pvp_policy: 'consent',
  lines: '',
  veils: '',
  table_rules: '',
})

const findAction = (type: string) => props.actions.find(a => String(a.type || '') === type) || null
const quickStartAction = computed(() => findAction('session_zero.quick_start'))
const sessionLocked = computed(() => props.session.status === 'locked')
const activeAgreement = computed<JsonRecord | null>(() => (
  (props.session.pending_agreement || props.session.agreement || null) as JsonRecord | null
))
const responses = computed<Array<{ uid: string; response?: unknown; comment?: unknown }>>(() => {
  const raw = props.session.responses
  if (!raw || typeof raw !== 'object') return []
  return Object.entries(raw as Record<string, unknown>).map(([uid, value]) => ({
    uid,
    ...((value && typeof value === 'object' ? value : {}) as Record<string, unknown>),
  }))
})
const toneOptions = computed(() => campaignToneOptions(agreement.tone))

watch(() => props.session, (val) => {
  if (!val) return
  const rev = Number(val.revision || 0)
  if (initializedRevision.value === rev) return
  const src = activeAgreement.value || (props.campaign.session_zero_defaults as JsonRecord | undefined)
  if (src) {
    agreement.tone = String(src.tone || 'Heroic adventure')
    agreement.difficulty = String(src.difficulty || 'standard')
    agreement.content_rating = String(src.content_rating || 'teen')
    agreement.session_length_minutes = Number(src.session_length_minutes || 120)
    agreement.pvp_policy = String(src.pvp_policy || 'consent')
    agreement.lines = Array.isArray(src.lines) ? src.lines.map(String).join('\n') : ''
    agreement.veils = Array.isArray(src.veils) ? src.veils.map(String).join('\n') : ''
    agreement.table_rules = Array.isArray(src.table_rules)
      ? src.table_rules.map(item => localizeTableRule(String(item), t)).join('\n')
      : ''
  }
  initializedRevision.value = rev
}, { immediate: true })

function proposeSession(): void {
  emit('submit', {
    type: 'session_zero.propose',
    agreement: {
      tone: agreement.tone,
      difficulty: agreement.difficulty,
      content_rating: agreement.content_rating,
      session_length_minutes: Number(agreement.session_length_minutes),
      pvp_policy: agreement.pvp_policy,
      safety_tool: 'pause_and_check',
      lines: campaignSplitLines(agreement.lines),
      veils: campaignSplitLines(agreement.veils),
      table_rules: campaignSplitLines(agreement.table_rules).map(line => canonicalTableRule(line, t)),
    },
  })
}

function respondSession(response: 'accept' | 'request_changes'): void {
  emit('submit', { type: 'session_zero.respond', response, comment: responseComment.value })
  responseComment.value = ''
}

// Mirrors Vue's v-model.number: numeric strings become numbers, empty/invalid input stays a string.
function numberInput(raw: string | number): number {
  if (typeof raw === 'number') return raw
  const parsed = parseFloat(raw)
  return (Number.isNaN(parsed) ? raw : parsed) as unknown as number
}

function setAgreementString(key: 'tone' | 'difficulty' | 'content_rating' | 'pvp_policy', raw: string | number): void {
  agreement[key] = String(raw)
}
</script>

<template>
  <div class="space-y-3">
    <!-- Quick Start (Session 0 not locked yet) -->
    <div
      v-if="!sessionLocked"
      class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3.5 space-y-2 text-xs"
      data-testid="campaign-quick-start"
    >
      <div class="text-[11px] font-semibold uppercase tracking-wider text-[var(--accent-strong)]">{{ t('campaignStepOne') }}</div>
      <div class="font-bold text-[var(--accent-strong)]">{{ hasAdventure ? t('campaignQuickTitle') : t('campaignSessionZeroQuickTitle') }}</div>
      <p class="text-[var(--text-secondary)] leading-relaxed">
        {{ quickStartAction ? (hasAdventure ? t('campaignQuickIntro') : t('campaignSandboxIntro')) : t('campaignMultiplayerSteps') }}
      </p>
      <DfButton
        v-if="quickStartAction"
        size="xs"
        variant="primary"
        :disabled="busy"
        :loading="busy"
        @click="emit('submit', { type: 'session_zero.quick_start' })"
      >
        {{ t('campaignSessionZeroQuickBtn') }}
      </DfButton>
    </div>

    <!-- Session 0 Agreement (editable until locked) -->
    <div
      v-if="!sessionLocked"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5 text-xs"
      data-testid="campaign-session-zero"
    >
      <div class="flex items-center justify-between gap-2">
        <strong class="text-[var(--text-primary)]">{{ t('campaignManualSetup') }}</strong>
        <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] bg-[var(--bg-surface-2)] text-[var(--accent-strong)]">
          <span>{{ t('campaignSessionPending') }} · {{ t('campaignRevisionLabel') }} {{ session.revision ?? 0 }}</span>
        </span>
      </div>
      <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('campaignSessionIntro') }}</p>

      <div v-if="isGm" class="grid grid-cols-1 sm:grid-cols-2 gap-2" data-testid="campaign-agreement-grid">
        <DfField for-id="campaign-agreement-tone" :label="t('campaignToneLabel')" :hint="t('campaignToneHint')" class="space-y-1">
          <template #default="{ id, hintId }">
            <DfSelect
              :id="id"
              size="xs"
              class="rounded-lg text-xs"
              :aria-describedby="hintId"
              :model-value="agreement.tone"
              @update:model-value="setAgreementString('tone', $event)"
            >
              <option v-for="value in toneOptions" :key="value" :value="value">{{ campaignEnumLabel('tone', value, t) }}</option>
            </DfSelect>
          </template>
        </DfField>
        <DfField for-id="campaign-agreement-difficulty" :label="t('campaignDifficultyLabel')" :hint="t('campaignDifficultyHint')" class="space-y-1">
          <template #default="{ id, hintId }">
            <DfSelect
              :id="id"
              size="xs"
              class="rounded-lg text-xs"
              :aria-describedby="hintId"
              :model-value="agreement.difficulty"
              @update:model-value="setAgreementString('difficulty', $event)"
            >
              <option v-for="value in ['story', 'standard', 'challenging', 'lethal']" :key="value" :value="value">{{ campaignEnumLabel('difficulty', value, t) }}</option>
            </DfSelect>
          </template>
        </DfField>
        <DfField for-id="campaign-agreement-rating" :label="t('campaignRatingLabel')" :hint="t('campaignRatingHint')" class="space-y-1">
          <template #default="{ id, hintId }">
            <DfSelect
              :id="id"
              size="xs"
              class="rounded-lg text-xs"
              :aria-describedby="hintId"
              :model-value="agreement.content_rating"
              @update:model-value="setAgreementString('content_rating', $event)"
            >
              <option v-for="value in ['family', 'teen', 'mature']" :key="value" :value="value">{{ campaignEnumLabel('rating', value, t) }}</option>
            </DfSelect>
          </template>
        </DfField>
        <DfField for-id="campaign-agreement-minutes" :label="t('campaignMinutesLabel')" class="space-y-1">
          <template #default="{ id }">
            <DfInput
              :id="id"
              type="number"
              min="30"
              max="480"
              step="30"
              :model-value="agreement.session_length_minutes"
              class="h-8 rounded-lg px-2 text-xs"
              @update:model-value="agreement.session_length_minutes = numberInput($event)"
            />
          </template>
        </DfField>
        <DfField for-id="campaign-agreement-pvp" :label="t('campaignPvpLabel')" :hint="t('campaignPvpHint')" class="space-y-1">
          <template #default="{ id, hintId }">
            <DfSelect
              :id="id"
              size="xs"
              class="rounded-lg text-xs"
              :aria-describedby="hintId"
              :model-value="agreement.pvp_policy"
              @update:model-value="setAgreementString('pvp_policy', $event)"
            >
              <option v-for="value in ['disabled', 'consent', 'enabled']" :key="value" :value="value">{{ campaignEnumLabel('pvp', value, t) }}</option>
            </DfSelect>
          </template>
        </DfField>
        <DfField for-id="campaign-agreement-lines" :label="t('campaignLinesLabel')" class="sm:col-span-2 space-y-1">
          <template #default="{ id }">
            <DfTextarea :id="id" v-model="agreement.lines" rows="2" maxlength="2500" class="rounded-lg p-2 text-xs" />
          </template>
        </DfField>
        <DfField for-id="campaign-agreement-veils" :label="t('campaignVeilsLabel')" class="sm:col-span-2 space-y-1">
          <template #default="{ id }">
            <DfTextarea :id="id" v-model="agreement.veils" rows="2" maxlength="2500" class="rounded-lg p-2 text-xs" />
          </template>
        </DfField>
        <DfField for-id="campaign-agreement-table-rules" :label="t('campaignTableRulesLabel')" class="sm:col-span-2 space-y-1">
          <template #default="{ id }">
            <DfTextarea :id="id" v-model="agreement.table_rules" rows="2" maxlength="2500" class="rounded-lg p-2 text-xs" />
          </template>
        </DfField>
        <div v-if="findAction('session_zero.propose')" class="sm:col-span-2">
          <DfButton size="xs" variant="primary" :disabled="busy || !agreement.tone" :loading="busy" @click="proposeSession">
            {{ t('campaignProposeAgreement') }}
          </DfButton>
        </div>
      </div>

      <div v-if="activeAgreement" class="flex flex-wrap gap-1.5" data-testid="campaign-agreement-preview">
        <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">{{ campaignEnumLabel('tone', activeAgreement.tone, t) }}</span>
        <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">{{ campaignEnumLabel('difficulty', activeAgreement.difficulty, t) }}</span>
        <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">{{ campaignEnumLabel('rating', activeAgreement.content_rating, t) }}</span>
        <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">{{ activeAgreement.session_length_minutes }} {{ t('campaignMinutesShort') }}</span>
      </div>

      <div v-if="session.status === 'pending'" class="space-y-2 pt-2 border-t border-[var(--border-subtle)]" data-testid="campaign-responses">
        <div class="font-semibold text-[var(--text-primary)]">{{ t('campaignResponsesTitle') }}</div>
        <ul v-if="responses.length" class="space-y-0.5 text-[var(--text-secondary)]">
          <li v-for="item in responses" :key="item.uid">
            <b>{{ item.uid }}</b> · {{ campaignEnumLabel('response', item.response, t) }} <small>{{ item.comment }}</small>
          </li>
        </ul>
        <div v-if="findAction('session_zero.respond')" class="flex flex-wrap items-center gap-2">
          <DfInput
            v-model="responseComment"
            :aria-label="t('campaignResponseComment')"
            :placeholder="t('campaignResponseComment')"
            maxlength="500"
            class="flex-1 min-w-[160px] w-auto h-8 rounded-lg px-2 text-xs"
          />
          <DfButton size="xs" variant="primary" :disabled="busy" :loading="busy" @click="respondSession('accept')">
            <Check class="h-3.5 w-3.5" /><span>{{ t('campaignAcceptAgreement') }}</span>
          </DfButton>
          <DfButton size="xs" variant="outline" :disabled="busy" :loading="busy" @click="respondSession('request_changes')">
            {{ t('campaignRequestChanges') }}
          </DfButton>
        </div>
        <DfButton
          v-if="findAction('session_zero.lock')"
          size="xs"
          variant="primary"
          :disabled="busy"
          :loading="busy"
          @click="emit('submit', { type: 'session_zero.lock' })"
        >
          <Lock class="h-3.5 w-3.5" /><span>{{ t('campaignLockAgreement') }}</span>
        </DfButton>
      </div>
    </div>
  </div>
</template>
