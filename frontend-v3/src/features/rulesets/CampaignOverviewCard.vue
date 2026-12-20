<script setup lang="ts">
import { computed, ref } from 'vue'
import { BookOpen, Clock, Compass, Flag, MapPin, Sliders } from 'lucide-vue-next'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import type { CampaignMapSummary } from './campaign/campaignSupport'
import CampaignProgressPane from './campaign/CampaignProgressPane.vue'
import CampaignRecordsPane from './campaign/CampaignRecordsPane.vue'
import CampaignRulesPane from './campaign/CampaignRulesPane.vue'

const props = withDefaults(defineProps<{
  campaign: JsonRecord
  isGm?: boolean
  actions?: JsonRecord[]
  busy?: boolean
  combatActive?: boolean
  sceneName?: string
  worldName?: string
  map?: CampaignMapSummary | null
  latestNotice?: string
}>(), {
  isGm: false,
  actions: () => [],
  busy: false,
  combatActive: false,
  sceneName: '',
  worldName: '',
  map: null,
  latestNotice: '',
})

const emit = defineEmits<{
  submit: [payload: JsonRecord]
  navigate: [target: 'combat']
  'open-map': []
}>()

const { t } = useAppLocale()
const activeTab = ref<'progress' | 'records' | 'rules'>('progress')

const session = computed<JsonRecord | null>(() => (
  props.campaign.session_zero && typeof props.campaign.session_zero === 'object'
    ? (props.campaign.session_zero as JsonRecord)
    : null
))
const sessionRecord = computed<JsonRecord>(() => session.value || {})
const tutorial = computed<JsonRecord | null>(() => (
  props.campaign.tutorial && typeof props.campaign.tutorial === 'object'
    ? (props.campaign.tutorial as JsonRecord)
    : null
))
const hasAdventure = computed(() => {
  const adventure = tutorial.value?.adventure
  return Boolean(adventure && typeof adventure === 'object' && (adventure as JsonRecord).id)
})
const pendingProposals = computed<JsonRecord[]>(() => (
  Array.isArray(props.campaign.proposals)
    ? (props.campaign.proposals as JsonRecord[]).filter(p => p.status === 'pending')
    : []
))
const eyebrow = computed(() => (
  hasAdventure.value ? t('campaignEyebrowAdventure') : t('campaignEyebrowStandard')
))
const title = computed(() => (
  String(props.campaign.title || props.campaign.name || '')
  || (hasAdventure.value ? t('campaignTitleAdventure') : t('campaignTitleStandard'))
))
const summary = computed(() => String(props.campaign.summary || props.campaign.description || ''))
const location = computed(() => String(props.campaign.location || props.campaign.current_location || ''))
const clock = computed(() => {
  const c = props.campaign.clock || props.campaign.world_clock
  if (typeof c === 'string') return c
  if (c && typeof c === 'object') {
    const rec = c as JsonRecord
    return [rec.day ? `Day ${rec.day}` : '', rec.time || rec.hour !== undefined ? `${rec.hour ?? 0}:00` : ''].filter(Boolean).join(' · ')
  }
  return ''
})
const notice = computed(() => props.latestNotice.trim())

const tabs = computed(() => ([
  { id: 'progress' as const, label: t('campaignTabProgress'), icon: Flag, badge: 0 },
  { id: 'records' as const, label: t('campaignTabRecords'), icon: BookOpen, badge: pendingProposals.value.length },
  { id: 'rules' as const, label: t('campaignTabRules'), icon: Sliders, badge: 0 },
]))
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3.5" data-testid="campaign-overview-card">
    <!-- Header: eyebrow, title, location & clock -->
    <div class="flex flex-wrap items-start justify-between gap-2">
      <div class="min-w-0 space-y-0.5">
        <p class="text-[11px] font-semibold uppercase tracking-wider text-[var(--accent-strong)]" data-testid="campaign-eyebrow">{{ eyebrow }}</p>
        <div class="flex items-center gap-2 text-sm font-bold text-[var(--text-primary)]">
          <Compass class="h-4 w-4 text-[var(--accent-strong)]" />
          <h2 class="text-sm font-bold">{{ title }}</h2>
        </div>
      </div>
      <div class="flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-secondary)]">
        <span v-if="location" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)]">
          <MapPin class="h-3 w-3 text-[var(--accent-strong)]" />
          <span>{{ location }}</span>
        </span>
        <span v-if="clock" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono">
          <Clock class="h-3 w-3 text-[var(--accent-strong)]" />
          <span>{{ clock }}</span>
        </span>
      </div>
    </div>

    <p v-if="summary" class="text-xs text-[var(--text-secondary)] leading-relaxed">{{ summary }}</p>

    <template v-if="session">
      <!-- Sub-tabs when interactive campaign state is present -->
      <div class="flex flex-wrap gap-1.5 pb-2 border-b border-[var(--border-subtle)]" role="tablist" data-testid="campaign-tabs">
        <button
          v-for="tab in tabs"
          :key="tab.id"
          type="button"
          role="tab"
          :aria-selected="activeTab === tab.id"
          :data-campaign-tab="tab.id"
          class="inline-flex items-center gap-1.5 h-7 px-2.5 rounded-lg text-xs font-medium cursor-pointer"
          :class="activeTab === tab.id ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)]' : 'bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[var(--text-secondary)]'"
          @click="activeTab = tab.id"
        >
          <component :is="tab.icon" class="h-3.5 w-3.5" />
          <span>{{ tab.label }}</span>
          <span v-if="tab.badge" class="px-1.5 rounded-full bg-[var(--accent-strong)] text-white text-[10px] font-mono">{{ tab.badge }}</span>
        </button>
      </div>

      <!-- TAB 1: Progress, Session 0, Adventure & Sandbox -->
      <div v-if="activeTab === 'progress'" data-campaign-pane="progress">
        <CampaignProgressPane
          :campaign="campaign"
          :session="sessionRecord"
          :tutorial="tutorial"
          :actions="actions"
          :is-gm="isGm"
          :busy="busy"
          :combat-active="combatActive"
          :scene-name="sceneName"
          :world-name="worldName"
          :map="map"
          @submit="emit('submit', $event)"
          @navigate="emit('navigate', $event)"
          @open-map="emit('open-map')"
        />
      </div>

      <!-- TAB 2: Campaign Records & Proposals -->
      <div v-else-if="activeTab === 'records'" data-campaign-pane="records">
        <CampaignRecordsPane
          :campaign="campaign"
          :session="sessionRecord"
          :actions="actions"
          :is-gm="isGm"
          :busy="busy"
          @submit="emit('submit', $event)"
        />
      </div>

      <!-- TAB 3: Table Rules & AI Automation -->
      <div v-else data-campaign-pane="rules">
        <CampaignRulesPane
          :campaign="campaign"
          :session="sessionRecord"
          :actions="actions"
          :is-gm="isGm"
          :busy="busy"
          @submit="emit('submit', $event)"
        />
      </div>
    </template>

    <p v-if="notice" class="sr-only" aria-live="polite" data-testid="campaign-notice">{{ t('campaignLatestAction') }}: {{ notice }}</p>
  </div>
</template>
