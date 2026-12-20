<script setup lang="ts">
import { computed } from 'vue'
import { Bot } from 'lucide-vue-next'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import {
  campaignEnumLabel,
  campaignOptionKeyLabel,
  campaignOptionValueLabel,
  campaignRulesRowDisabled,
  campaignRulesSummary,
} from './campaignSupport'

const props = withDefaults(defineProps<{
  campaign: JsonRecord
  session: JsonRecord
  actions: JsonRecord[]
  isGm?: boolean
  busy?: boolean
}>(), {
  isGm: false,
  busy: false,
})

const emit = defineEmits<{
  submit: [payload: JsonRecord]
}>()

const { t } = useAppLocale()
const MODES = ['auto', 'assist', 'manual'] as const
const MODE_LABEL_KEYS: Record<string, string> = {
  auto: 'campaignAutoMode',
  assist: 'campaignAssistMode',
  manual: 'campaignManualMode',
}
const MODE_HINT_KEYS: Record<string, string> = {
  auto: 'campaignAutoHint',
  assist: 'campaignAssistHint',
  manual: 'campaignManualHint',
}

const findAction = (type: string) => props.actions.find(a => String(a.type || '') === type) || null
const sessionLocked = computed(() => props.session.status === 'locked')
const lockedAgreement = computed<JsonRecord | null>(() => (
  props.session.agreement && typeof props.session.agreement === 'object'
    ? (props.session.agreement as JsonRecord)
    : null
))
const automationMode = computed(() => String((props.campaign.automation as JsonRecord | undefined)?.mode || 'assist'))
const automationAction = computed(() => findAction('automation.set'))
const rulesOptions = computed<JsonRecord[]>(() => (
  Array.isArray(props.campaign.rules_options) ? (props.campaign.rules_options as JsonRecord[]) : []
))
const rulesAction = computed(() => findAction('rules.option.set'))
const rulesLocked = computed(() => Boolean(rulesAction.value?.locked))
const flankingMode = computed(() => String(
  rulesOptions.value.find(r => r.key === 'dnd2024.combat.flanking.mode')?.value ?? 'off',
))
const rulesSummary = computed(() => campaignRulesSummary(rulesOptions.value, t))

function ruleDisabled(row: JsonRecord): boolean {
  return campaignRulesRowDisabled(row, {
    busy: props.busy,
    isGm: props.isGm,
    hasAction: Boolean(rulesAction.value),
    locked: rulesLocked.value,
    flankingMode: flankingMode.value,
  })
}

function setRuleOption(row: JsonRecord, raw: string): void {
  const value = row.kind === 'int' ? Number(raw) : raw
  if (value === row.value) return
  emit('submit', { type: 'rules.option.set', option_key: String(row.key), value })
}
</script>

<template>
  <div class="space-y-3 text-xs">
    <template v-if="sessionLocked">
      <!-- Locked Session 0 agreement summary -->
      <div v-if="lockedAgreement" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2" data-testid="campaign-agreement-locked">
        <div class="flex items-center justify-between gap-2">
          <strong class="text-[var(--text-primary)]">{{ t('campaignSessionZeroTitle') }}</strong>
          <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] bg-[var(--bg-surface-2)] text-[var(--text-muted)]">
            {{ t('campaignSessionLocked') }} · {{ t('campaignRevisionLabel') }} {{ session.revision ?? 0 }}
          </span>
        </div>
        <div class="flex flex-wrap gap-1.5">
          <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">{{ campaignEnumLabel('tone', lockedAgreement.tone, t) }}</span>
          <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">{{ campaignEnumLabel('difficulty', lockedAgreement.difficulty, t) }}</span>
          <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">{{ campaignEnumLabel('rating', lockedAgreement.content_rating, t) }}</span>
          <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">{{ lockedAgreement.session_length_minutes }} {{ t('campaignMinutesShort') }}</span>
        </div>
      </div>

      <!-- AI GM Automation Mode -->
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5" data-testid="campaign-automation-card">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
            <Bot class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('campaignAutomationTitle') }}</span>
          </div>
          <span class="text-[11px] text-[var(--text-secondary)]">{{ t(MODE_LABEL_KEYS[automationMode] || 'campaignAssistMode') }}</span>
        </div>
        <p class="text-[11px] text-[var(--text-muted)] leading-relaxed">{{ t('campaignAutomationIntro') }}</p>
        <div class="grid grid-cols-3 gap-2">
          <button
            v-for="mode in MODES"
            :key="mode"
            type="button"
            :disabled="busy || !isGm || !automationAction"
            class="rounded-lg border p-2.5 text-left cursor-pointer disabled:opacity-50 space-y-0.5"
            :class="automationMode === mode ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
            @click="mode !== automationMode && emit('submit', { type: 'automation.set', mode })"
          >
            <strong class="block">{{ t(MODE_LABEL_KEYS[mode]) }}</strong>
            <span class="block text-[11px] leading-snug">{{ t(MODE_HINT_KEYS[mode]) }}</span>
          </button>
        </div>
      </div>

      <!-- Table Rules Switches -->
      <div v-if="rulesOptions.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5" data-testid="campaign-rules-card">
        <div class="flex items-center justify-between gap-2">
          <div class="font-semibold text-[var(--text-primary)]">{{ t('campaignTableRulesSwitches') }}</div>
          <span class="text-[11px] text-[var(--text-secondary)] text-right">{{ rulesSummary || t('campaignTableRulesDefault') }}</span>
        </div>
        <p class="text-[11px] text-[var(--text-muted)] leading-relaxed">{{ t('campaignTableRulesIntro') }}</p>
        <p v-if="rulesLocked" class="text-[11px] text-[var(--danger)]">{{ t('campaignTableRulesLocked') }}</p>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <label v-for="row in rulesOptions" :key="String(row.key)" class="space-y-1 text-[var(--text-muted)]">
            <span>{{ campaignOptionKeyLabel(row.key, t) }}</span>
            <select
              :value="row.value"
              :disabled="ruleDisabled(row)"
              class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)] disabled:opacity-50"
              @change="setRuleOption(row, ($event.target as HTMLSelectElement).value)"
            >
              <option
                v-for="val in (Array.isArray(row.values) ? row.values : [])"
                :key="String(val)"
                :value="val"
                :disabled="Array.isArray(row.supported) && !row.supported.includes(val)"
              >
                {{ campaignOptionValueLabel(val, t) }}{{ Array.isArray(row.supported) && !row.supported.includes(val) ? t('campaignTableRulesUnsupported') : '' }}
              </option>
            </select>
            <small v-if="row.degraded" class="block text-[11px] text-[var(--danger)]">{{ t('campaignTableRulesDegraded') }}</small>
          </label>
        </div>
      </div>
    </template>
    <p v-else class="text-[var(--text-muted)] py-3 text-center">{{ t('campaignSessionIntro') }}</p>
  </div>
</template>
