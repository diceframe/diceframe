<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Flag } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { campaignEnumLabel, type CampaignMapSummary } from './campaignSupport'
import CampaignSessionZeroCard from './CampaignSessionZeroCard.vue'

const props = withDefaults(defineProps<{
  campaign: JsonRecord
  session: JsonRecord
  tutorial: JsonRecord | null
  actions: JsonRecord[]
  isGm?: boolean
  busy?: boolean
  combatActive?: boolean
  sceneName?: string
  worldName?: string
  map?: CampaignMapSummary | null
}>(), {
  isGm: false,
  busy: false,
  combatActive: false,
  sceneName: '',
  worldName: '',
  map: null,
})

const emit = defineEmits<{
  submit: [payload: JsonRecord]
  navigate: [target: 'combat']
  'open-map': []
}>()

const { t } = useAppLocale()
const partyChoiceId = ref('')

const findAction = (type: string) => props.actions.find(a => String(a.type || '') === type) || null
const sessionLocked = computed(() => props.session.status === 'locked')
const tutorialStatus = computed(() => String(props.tutorial?.status || ''))
const adventure = computed<JsonRecord | null>(() => (
  props.tutorial?.adventure && typeof props.tutorial.adventure === 'object'
    ? (props.tutorial.adventure as JsonRecord)
    : null
))
const hasAdventure = computed(() => Boolean(adventure.value?.id))
const currentStep = computed<JsonRecord | null>(() => (
  props.tutorial?.current_step && typeof props.tutorial.current_step === 'object'
    ? (props.tutorial.current_step as JsonRecord)
    : null
))
const requirementMet = computed(() => Boolean(props.tutorial?.requirement_met))
const worldBinding = computed<JsonRecord | null>(() => (
  props.campaign.world_binding && typeof props.campaign.world_binding === 'object'
    ? (props.campaign.world_binding as JsonRecord)
    : null
))
const adventureBinding = computed<JsonRecord | null>(() => (
  props.campaign.adventure_binding && typeof props.campaign.adventure_binding === 'object'
    ? (props.campaign.adventure_binding as JsonRecord)
    : null
))
const partyDecision = computed<JsonRecord | null>(() => (
  props.campaign.party_decision && typeof props.campaign.party_decision === 'object'
    ? (props.campaign.party_decision as JsonRecord)
    : null
))
const partyWindowOpen = computed(() => partyDecision.value?.status === 'open')
const partyResolveAction = computed(() => findAction('party_decision.resolve'))
const partyChoices = computed<JsonRecord[]>(() => {
  if (Array.isArray(partyDecision.value?.choices)) return partyDecision.value.choices as JsonRecord[]
  if (Array.isArray(currentStep.value?.choices)) return currentStep.value.choices as JsonRecord[]
  return []
})
const tutorialChoices = computed<JsonRecord[]>(() => (
  Array.isArray(currentStep.value?.choices) ? (currentStep.value.choices as JsonRecord[]) : []
))
const chapterSummaries = computed<JsonRecord[]>(() => (
  Array.isArray(props.campaign.chapter_summaries) ? (props.campaign.chapter_summaries as JsonRecord[]) : []
))
const objectives = computed<string[]>(() => {
  const raw = props.campaign.objectives || props.campaign.quests
  if (!Array.isArray(raw)) return []
  return raw
    .map(item => (
      typeof item === 'string'
        ? item
        : String((item as JsonRecord).title || (item as JsonRecord).name || '')
    ))
    .filter(Boolean)
})
const showAdventure = computed(() => sessionLocked.value && tutorialStatus.value !== 'unavailable')
const showSandbox = computed(() => sessionLocked.value && !showAdventure.value)
const sceneLabel = computed(() => props.sceneName.trim() || t('campaignWhereFallback'))
const worldLabel = computed(() => (
  props.worldName.trim() || String(worldBinding.value?.world_id || '') || t('campaignMapFallback')
))
const mapLabel = computed(() => (
  String(props.map?.active_map?.name || '').trim() || t('campaignMapFallback')
))
const locationLabel = computed(() => {
  const currentId = String(props.map?.current_location_id || '')
  return (props.map?.locations || []).find(item => String(item.id || '') === currentId)?.name
    || t('campaignLocationFallback')
})
const hasMap = computed(() => Boolean(props.map?.active_map || props.map?.locations?.length))
const sandboxDifficultyLabel = computed(() => {
  const locked = props.session.agreement
  const difficulty = locked && typeof locked === 'object' ? (locked as JsonRecord).difficulty : ''
  return campaignEnumLabel('difficulty', difficulty, t)
})

watch(partyChoices, (choices) => {
  if (partyChoiceId.value && !choices.some(item => item.id === partyChoiceId.value)) {
    partyChoiceId.value = String(choices[0]?.id || '')
  }
}, { immediate: true })

function startTutorial(): void {
  emit('submit', { type: 'tutorial.start', adventure_id: adventure.value?.id })
}

function choose(item: JsonRecord): void {
  emit('submit', { type: 'tutorial.choose', choice_id: item.id })
}

function resolvePartyDecision(): void {
  emit('submit', {
    type: 'party_decision.resolve',
    ...(partyChoiceId.value ? { choice_id: partyChoiceId.value } : {}),
  })
}
</script>

<template>
  <div class="space-y-3">
    <!-- Session 0: quick start, agreement form, consent responses -->
    <CampaignSessionZeroCard
      v-if="!sessionLocked"
      :campaign="campaign"
      :session="session"
      :actions="actions"
      :is-gm="isGm"
      :busy="busy"
      :has-adventure="hasAdventure"
      @submit="emit('submit', $event)"
    />

    <!-- Adventure Card (session locked with guided adventure) -->
    <div
      v-if="showAdventure"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5 text-xs"
      data-testid="campaign-adventure-card"
    >
      <div class="flex items-start justify-between gap-2">
        <div class="min-w-0 space-y-0.5">
          <div class="font-semibold text-[var(--text-primary)]">{{ t('campaignAdventureTitle') }}</div>
          <p class="text-[var(--text-secondary)] leading-relaxed">{{ adventure?.summary }}</p>
        </div>
        <span v-if="adventure?.estimated_minutes" class="shrink-0 px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-muted)] font-mono">
          {{ adventure.estimated_minutes }} {{ t('campaignMinutesShort') }}
        </span>
      </div>

      <!-- Content binding note -->
      <div
        class="rounded-lg border p-2.5 space-y-1"
        :class="adventureBinding?.compatibility === 'review_required'
          ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]'
          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'"
        data-testid="campaign-binding-note"
      >
        <div class="font-semibold text-[var(--text-primary)]">{{ t('campaignBindingTitle') }}</div>
        <div class="font-mono text-[11px] text-[var(--text-muted)]">
          {{ worldBinding?.world_id || '—' }} · {{ adventureBinding?.adventure_id || adventure?.id || '—' }}
        </div>
        <p class="text-[var(--text-secondary)] leading-relaxed">
          {{ adventureBinding?.compatibility === 'review_required' ? t('campaignBindingReview') : t('campaignBindingHint') }}
        </p>
      </div>

      <!-- Shared game context -->
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2" data-testid="campaign-shared-context">
        <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 space-y-0.5 min-w-0">
          <div class="text-[11px] text-[var(--text-muted)]">{{ t('campaignSharedContext') }}</div>
          <div class="font-semibold text-[var(--text-primary)] truncate">{{ worldLabel }}</div>
          <p class="text-[11px] text-[var(--text-secondary)] leading-relaxed">{{ t('campaignSharedContextHint') }}</p>
        </div>
        <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 space-y-0.5 min-w-0">
          <div class="text-[11px] text-[var(--text-muted)]">{{ t('campaignMapLabel') }}</div>
          <div class="font-semibold text-[var(--text-primary)] truncate">{{ mapLabel }}</div>
          <div class="text-[11px] text-[var(--text-secondary)]">{{ locationLabel }}</div>
          <DfButton v-if="hasMap" size="xs" variant="outline" @click="emit('open-map')">{{ t('campaignOpenMap') }}</DfButton>
        </div>
      </div>

      <DfButton
        v-if="findAction('tutorial.start')"
        size="xs"
        variant="primary"
        :disabled="busy"
        :loading="busy"
        @click="startTutorial"
      >
        {{ t('campaignStartAdventure') }}
      </DfButton>

      <template v-else-if="tutorialStatus === 'active' && currentStep">
        <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 space-y-2" data-testid="campaign-adventure-status">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0 space-y-0.5">
              <div class="text-[11px] uppercase tracking-wider text-[var(--text-muted)]">{{ campaignEnumLabel('chapter', currentStep.chapter_id, t) }}</div>
              <div class="font-semibold text-[var(--text-primary)]">{{ currentStep.title }}</div>
            </div>
            <span class="shrink-0 px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] text-[var(--text-secondary)]">{{ campaignEnumLabel('status', tutorialStatus, t) }}</span>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <div class="space-y-0.5 min-w-0">
              <div class="text-[11px] text-[var(--text-muted)]">{{ t('campaignWhereAreYou') }}</div>
              <div class="font-semibold text-[var(--text-primary)]">{{ sceneLabel }}</div>
            </div>
            <div class="space-y-0.5 min-w-0">
              <div class="text-[11px] text-[var(--text-muted)]">{{ t('campaignObjectiveLabel') }}</div>
              <div class="font-semibold text-[var(--text-primary)]">{{ currentStep.objective }}</div>
            </div>
          </div>
          <p v-if="!requirementMet" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-1.5 text-[var(--text-secondary)] leading-relaxed">
            {{ t('campaignRequirementHint') }}
          </p>
        </div>

        <!-- Collapsed GM recovery path -->
        <details
          v-if="isGm && (findAction('tutorial.choose') || partyResolveAction)"
          class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5"
          data-testid="campaign-gm-fallback"
        >
          <summary class="cursor-pointer space-y-0.5">
            <strong class="block text-[var(--text-primary)]">{{ t('campaignGmFallback') }}</strong>
            <span class="block text-[11px] text-[var(--text-muted)] leading-relaxed">{{ t('campaignGmFallbackHint') }}</span>
          </summary>
          <div class="pt-2 space-y-2">
            <div v-if="isGm && partyResolveAction && partyWindowOpen" class="flex flex-wrap items-end gap-2" data-testid="campaign-party-resolve">
              <label class="flex-1 min-w-[180px] space-y-1 text-[var(--text-muted)]">
                <span>{{ t('campaignResolveChoice') }}</span>
                <select v-model="partyChoiceId" class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]">
                  <option value="">{{ t('campaignMajorityChoice') }}</option>
                  <option v-for="item in partyChoices" :key="`resolve-${item.id}`" :value="String(item.id)">{{ item.label }}</option>
                </select>
              </label>
              <DfButton
                size="xs"
                variant="primary"
                :disabled="busy || !requirementMet"
                :loading="busy"
                @click="resolvePartyDecision"
              >
                {{ t('campaignResolvePartyDecision') }}
              </DfButton>
            </div>
            <div v-else class="grid grid-cols-1 sm:grid-cols-2 gap-2" data-testid="campaign-choice-grid">
              <button
                v-for="item in tutorialChoices"
                :key="String(item.id)"
                type="button"
                :disabled="busy || !requirementMet"
                class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 text-left cursor-pointer disabled:opacity-50"
                @click="choose(item)"
              >
                <strong class="block text-[var(--text-primary)]">{{ item.label }}</strong>
                <span class="block text-[11px] text-[var(--text-secondary)]">{{ item.description }}</span>
              </button>
            </div>
          </div>
        </details>
      </template>

      <p v-else-if="tutorialStatus === 'completed'" class="rounded-lg bg-[var(--accent-soft)] px-2.5 py-2 text-[var(--text-primary)]" role="status">
        {{ t('campaignAdventureCompleted') }}
      </p>

      <ol v-if="chapterSummaries.length" class="list-decimal pl-5 space-y-1 text-[var(--text-secondary)]" data-testid="campaign-chapter-summaries">
        <li v-for="item in chapterSummaries" :key="String(item.summary_id)">{{ item.summary }}</li>
      </ol>
    </div>

    <!-- Sandbox Card (session locked, standard free play) -->
    <div
      v-else-if="showSandbox"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2 text-xs"
      data-testid="campaign-sandbox-card"
    >
      <div class="font-semibold text-[var(--text-primary)]">{{ t('campaignSandboxTitle') }}</div>
      <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('campaignSandboxIntro') }}</p>
      <div class="flex flex-wrap gap-1.5">
        <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">{{ worldLabel }}</span>
        <span class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-2)] text-[var(--text-secondary)]">{{ sandboxDifficultyLabel }}</span>
      </div>
    </div>

    <!-- Active combat redirect -->
    <div
      v-if="sessionLocked && combatActive"
      class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3.5 space-y-2 text-xs"
      data-testid="campaign-combat-redirect"
    >
      <div class="font-bold text-[var(--accent-strong)]">{{ t('campaignCombatRedirectTitle') }}</div>
      <p class="text-[var(--text-secondary)] leading-relaxed">{{ t('campaignCombatRedirectHint') }}</p>
      <DfButton size="xs" variant="primary" @click="emit('navigate', 'combat')">{{ t('campaignOpenCombatTools') }}</DfButton>
    </div>

    <!-- Objectives / Quests -->
    <div v-if="objectives.length" class="space-y-1.5">
      <div class="text-[11px] font-semibold text-[var(--text-muted)] inline-flex items-center gap-1">
        <Flag class="h-3 w-3 text-[var(--accent-strong)]" />
        <span>{{ t('activeQuests') }}</span>
      </div>
      <ul class="space-y-1">
        <li v-for="(obj, i) in objectives" :key="i" class="text-xs text-[var(--text-primary)] px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)]">
          {{ obj }}
        </li>
      </ul>
    </div>
  </div>
</template>
