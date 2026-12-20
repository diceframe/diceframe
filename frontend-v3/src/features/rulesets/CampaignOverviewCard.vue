<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { BookOpen, Bot, Check, Clock, Compass, Flag, Lock, MapPin, Sliders, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  campaign: JsonRecord
  isGm?: boolean
  actions?: JsonRecord[]
  busy?: boolean
}>(), {
  isGm: false,
  actions: () => [],
  busy: false,
})

const emit = defineEmits<{
  submit: [payload: JsonRecord]
  navigate: [target: 'combat']
}>()

const { t } = useAppLocale()
const activeTab = ref<'progress' | 'records' | 'rules'>('progress')
const responseComment = ref('')
const partyChoiceId = ref('')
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

const proposal = reactive({
  kind: 'task',
  title: '',
  summary: '',
  visibility: 'public',
  target_id: '',
})

const findAction = (type: string) => props.actions.find(a => String(a.type || '') === type) || null
const session = computed<JsonRecord | null>(() => (
  props.campaign.session_zero && typeof props.campaign.session_zero === 'object'
    ? (props.campaign.session_zero as JsonRecord)
    : null
))
const tutorial = computed<JsonRecord | null>(() => (
  props.campaign.tutorial && typeof props.campaign.tutorial === 'object'
    ? (props.campaign.tutorial as JsonRecord)
    : null
))
const activeAgreement = computed<JsonRecord | null>(() => (
  (session.value?.pending_agreement || session.value?.agreement || null) as JsonRecord | null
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

const pendingProposals = computed<JsonRecord[]>(() => (
  Array.isArray(props.campaign.proposals)
    ? (props.campaign.proposals as JsonRecord[]).filter(p => p.status === 'pending')
    : []
))

const entityGroups = computed(() => {
  const raw = props.campaign.entities
  if (!raw || typeof raw !== 'object') return []
  return Object.entries(raw as Record<string, unknown>)
    .filter(([, vals]) => Array.isArray(vals) && vals.length > 0)
    .map(([kind, vals]) => [kind, vals as JsonRecord[]] as const)
})

const partyDecision = computed<JsonRecord | null>(() => (
  props.campaign.party_decision && typeof props.campaign.party_decision === 'object'
    ? (props.campaign.party_decision as JsonRecord)
    : null
))
const partyChoices = computed<JsonRecord[]>(() => (
  Array.isArray(partyDecision.value?.choices)
    ? (partyDecision.value.choices as JsonRecord[])
    : Array.isArray((tutorial.value?.current_step as JsonRecord | undefined)?.choices)
      ? ((tutorial.value?.current_step as JsonRecord).choices as JsonRecord[])
      : []
))

const title = computed(() => String(props.campaign.title || props.campaign.name || t('rulesetTabCampaign')))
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
const objectives = computed<string[]>(() => {
  const raw = props.campaign.objectives || props.campaign.quests
  if (!Array.isArray(raw)) return []
  return raw.map(item => typeof item === 'string' ? item : String((item as JsonRecord).title || (item as JsonRecord).name || '')).filter(Boolean)
})

watch(session, val => {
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
    agreement.table_rules = Array.isArray(src.table_rules) ? src.table_rules.map(String).join('\n') : ''
  }
  initializedRevision.value = rev
}, { immediate: true })

function splitLines(text: string): string[] {
  return text.split(/\r?\n/).map(s => s.trim()).filter(Boolean)
}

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
      lines: splitLines(agreement.lines),
      veils: splitLines(agreement.veils),
      table_rules: splitLines(agreement.table_rules),
    },
  })
}

function respondSession(response: 'accept' | 'request_changes'): void {
  emit('submit', { type: 'session_zero.respond', response, comment: responseComment.value })
  responseComment.value = ''
}

function submitProposal(autoConfirm: boolean): void {
  if (!proposal.title.trim() || !proposal.summary.trim()) return
  emit('submit', {
    type: 'campaign.propose',
    kind: proposal.kind,
    title: proposal.title.trim(),
    summary: proposal.summary.trim(),
    visibility: proposal.visibility,
    target_id: proposal.target_id.trim(),
    ...(autoConfirm ? { auto_confirm: true } : {}),
  })
  proposal.title = ''
  proposal.summary = ''
  proposal.target_id = ''
}

function ruleDisabled(row: JsonRecord): boolean {
  if (props.busy || !props.isGm || !rulesAction.value || rulesLocked.value) return true
  const supported = Array.isArray(row.supported) ? row.supported : []
  if (supported.length <= 1) return true
  const key = String(row.key || '')
  if (key.startsWith('dnd2024.combat.flanking.') && key !== 'dnd2024.combat.flanking.mode') {
    return flankingMode.value === 'off'
  }
  return false
}

function setRuleOption(row: JsonRecord, raw: string): void {
  const value = row.kind === 'int' ? Number(raw) : raw
  if (value === row.value) return
  emit('submit', { type: 'rules.option.set', option_key: String(row.key), value })
}
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3.5" data-testid="campaign-overview-card">
    <!-- Header -->
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2 text-sm font-bold text-[var(--text-primary)]">
        <Compass class="h-4 w-4 text-[var(--accent-strong)]" />
        <span>{{ title }}</span>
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

    <!-- Sub-tabs when interactive campaign state is present -->
    <div v-if="session || rulesOptions.length || pendingProposals.length || entityGroups.length" class="flex flex-wrap gap-1.5 pb-2 border-b border-[var(--border-subtle)]">
      <button
        v-for="tab in ([
          { id: 'progress', label: t('campaignTabProgress'), icon: Flag },
          { id: 'records', label: t('campaignTabRecords'), icon: BookOpen, badge: pendingProposals.length },
          { id: 'rules', label: t('campaignTabRules'), icon: Sliders },
        ] as const)"
        :key="tab.id"
        type="button"
        class="inline-flex items-center gap-1.5 h-7 px-2.5 rounded-lg text-xs font-medium cursor-pointer"
        :class="activeTab === tab.id ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] border border-[var(--accent-border)]' : 'bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[var(--text-secondary)]'"
        @click="activeTab = tab.id"
      >
        <component :is="tab.icon" class="h-3.5 w-3.5" />
        <span>{{ tab.label }}</span>
        <span v-if="'badge' in tab && tab.badge" class="px-1.5 rounded-full bg-[var(--accent-strong)] text-white text-[10px] font-mono">{{ tab.badge }}</span>
      </button>
    </div>

    <!-- TAB 1: Progress & Session 0 -->
    <div v-if="activeTab === 'progress'" class="space-y-3">
      <!-- Quick Start Session 0 -->
      <div v-if="session && session.status !== 'locked' && findAction('session_zero.quick_start')" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3.5 space-y-2">
        <div class="text-xs font-bold text-[var(--accent-strong)]">{{ t('campaignSessionZeroQuickTitle') }}</div>
        <p class="text-xs text-[var(--text-secondary)]">{{ t('campaignSessionZeroQuickHint') }}</p>
        <DfButton size="xs" variant="primary" :loading="busy" @click="emit('submit', { type: 'session_zero.quick_start' })">
          {{ t('campaignSessionZeroQuickBtn') }}
        </DfButton>
      </div>

      <!-- Session 0 Agreement Form & Consent -->
      <div v-if="session" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5 text-xs">
        <div class="flex items-center justify-between gap-2">
          <strong class="text-[var(--text-primary)]">{{ t('campaignSessionZeroTitle') }}</strong>
          <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] bg-[var(--bg-surface-2)] text-[var(--accent-strong)]">
            <Lock v-if="session.status === 'locked'" class="h-3 w-3" />
            <span>{{ session.status === 'locked' ? t('campaignSessionLocked') : t('campaignSessionPending') }} · v{{ session.revision ?? 0 }}</span>
          </span>
        </div>

        <div v-if="isGm && findAction('session_zero.propose')" class="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <label class="space-y-1 text-[var(--text-muted)]">
            <span>{{ t('campaignToneLabel') }}</span>
            <input v-model="agreement.tone" type="text" class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]">
          </label>
          <label class="space-y-1 text-[var(--text-muted)]">
            <span>{{ t('campaignDifficultyLabel') }}</span>
            <select v-model="agreement.difficulty" class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]">
              <option v-for="d in ['story', 'standard', 'challenging', 'lethal']" :key="d" :value="d">{{ d }}</option>
            </select>
          </label>
          <label class="space-y-1 text-[var(--text-muted)]">
            <span>{{ t('campaignRatingLabel') }}</span>
            <select v-model="agreement.content_rating" class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]">
              <option v-for="r in ['family', 'teen', 'mature']" :key="r" :value="r">{{ r }}</option>
            </select>
          </label>
          <label class="space-y-1 text-[var(--text-muted)]">
            <span>{{ t('campaignPvpLabel') }}</span>
            <select v-model="agreement.pvp_policy" class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]">
              <option v-for="p in ['disabled', 'consent', 'enabled']" :key="p" :value="p">{{ p }}</option>
            </select>
          </label>
          <label class="sm:col-span-2 space-y-1 text-[var(--text-muted)]">
            <span>{{ t('campaignTableRulesLabel') }}</span>
            <textarea v-model="agreement.table_rules" rows="2" class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2 text-xs text-[var(--text-primary)]" />
          </label>
          <div class="sm:col-span-2">
            <DfButton size="xs" variant="primary" :disabled="busy || !agreement.tone" :loading="busy" @click="proposeSession">
              {{ t('campaignProposeAgreement') }}
            </DfButton>
          </div>
        </div>

        <!-- Pending Consent Actions -->
        <div v-if="session.status === 'pending'" class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
          <div v-if="findAction('session_zero.respond')" class="flex flex-wrap items-center gap-2">
            <input v-model="responseComment" type="text" :placeholder="t('campaignResponseComment')" class="flex-1 min-w-[160px] h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs">
            <DfButton size="xs" variant="primary" :loading="busy" @click="respondSession('accept')"><Check class="h-3.5 w-3.5" /><span>{{ t('campaignAcceptAgreement') }}</span></DfButton>
            <DfButton size="xs" variant="outline" :loading="busy" @click="respondSession('request_changes')">{{ t('campaignRequestChanges') }}</DfButton>
          </div>
          <DfButton v-if="findAction('session_zero.lock')" size="xs" variant="primary" :loading="busy" @click="emit('submit', { type: 'session_zero.lock' })">
            <Lock class="h-3.5 w-3.5" />
            <span>{{ t('campaignLockAgreement') }}</span>
          </DfButton>
        </div>
      </div>

      <!-- Party Decision Resolve (GM) -->
      <div v-if="isGm && findAction('party_decision.resolve') && partyDecision?.status === 'open'" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2 text-xs">
        <strong class="text-[var(--text-primary)]">{{ t('campaignResolvePartyDecision') }}</strong>
        <div class="flex flex-wrap gap-2">
          <select v-model="partyChoiceId" class="flex-1 min-w-[160px] h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs">
            <option value="">{{ t('campaignMajorityChoice') }}</option>
            <option v-for="c in partyChoices" :key="String(c.id)" :value="String(c.id)">{{ c.label }}</option>
          </select>
          <DfButton size="xs" variant="primary" :loading="busy" @click="emit('submit', { type: 'party_decision.resolve', ...(partyChoiceId ? { choice_id: partyChoiceId } : {}) })">
            {{ t('campaignResolvePartyDecision') }}
          </DfButton>
        </div>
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

    <!-- TAB 2: Campaign Records & Proposals -->
    <div v-else-if="activeTab === 'records'" class="space-y-3 text-xs">
      <div v-if="isGm && findAction('campaign.propose')" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2">
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <select v-model="proposal.kind" class="h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs">
            <option v-for="k in ['task', 'clue', 'fact', 'item', 'relationship']" :key="k" :value="k">{{ k }}</option>
          </select>
          <select v-model="proposal.visibility" class="h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs">
            <option value="public">{{ t('campaignVisPublic') }}</option>
            <option value="gm">{{ t('campaignVisGm') }}</option>
          </select>
          <input v-model="proposal.title" type="text" :placeholder="t('campaignRecordTitle')" class="sm:col-span-2 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs">
          <textarea v-model="proposal.summary" rows="2" :placeholder="t('campaignRecordSummary')" class="sm:col-span-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2 text-xs" />
        </div>
        <div class="flex flex-wrap gap-2">
          <DfButton size="xs" variant="primary" :disabled="busy || !proposal.title || !proposal.summary" :loading="busy" @click="submitProposal(true)">
            {{ t('campaignCommitNow') }}
          </DfButton>
          <DfButton size="xs" variant="outline" :disabled="busy || !proposal.title || !proposal.summary" :loading="busy" @click="submitProposal(false)">
            {{ t('campaignAddProposal') }}
          </DfButton>
        </div>
      </div>

      <!-- Pending Proposals -->
      <div v-if="pendingProposals.length" class="space-y-2">
        <div v-for="item in pendingProposals" :key="String(item.proposal_id)" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] p-3 flex flex-wrap items-center justify-between gap-2">
          <div class="space-y-0.5 min-w-0">
            <strong class="text-[var(--text-primary)]">{{ item.title }}</strong>
            <p class="text-[var(--text-secondary)]">{{ item.summary }}</p>
          </div>
          <div v-if="isGm" class="flex gap-1.5">
            <DfButton size="xs" variant="primary" :loading="busy" @click="emit('submit', { type: 'campaign.proposal.resolve', proposal_id: item.proposal_id, option: 'confirm' })"><Check class="h-3.5 w-3.5" /></DfButton>
            <DfButton size="xs" variant="danger" :loading="busy" @click="emit('submit', { type: 'campaign.proposal.resolve', proposal_id: item.proposal_id, option: 'reject' })"><X class="h-3.5 w-3.5" /></DfButton>
          </div>
        </div>
      </div>

      <!-- Confirmed Entities -->
      <div v-if="entityGroups.length" class="space-y-2">
        <div v-for="[kind, values] in entityGroups" :key="kind" class="space-y-1">
          <div class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ kind }}</div>
          <div v-for="ent in values" :key="String(ent.id)" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5">
            <strong class="text-[var(--text-primary)]">{{ ent.title }}</strong>
            <p class="text-[var(--text-secondary)] mt-0.5">{{ ent.summary }}</p>
          </div>
        </div>
      </div>
      <p v-else class="text-[var(--text-muted)] py-3 text-center">{{ t('noData') }}</p>
    </div>

    <!-- TAB 3: Table Rules & AI Automation -->
    <div v-else class="space-y-3 text-xs">
      <!-- AI GM Automation Mode -->
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5">
        <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
          <Bot class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('campaignAutomationTitle') }}</span>
        </div>
        <div class="grid grid-cols-3 gap-2">
          <button
            v-for="mode in (['auto', 'assist', 'manual'] as const)"
            :key="mode"
            type="button"
            :disabled="busy || !isGm || !automationAction"
            class="rounded-lg border p-2.5 text-left cursor-pointer disabled:opacity-50"
            :class="automationMode === mode ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
            @click="mode !== automationMode && emit('submit', { type: 'automation.set', mode })"
          >
            <strong class="block">{{ mode === 'auto' ? t('campaignAutoMode') : mode === 'assist' ? t('campaignAssistMode') : t('campaignManualMode') }}</strong>
          </button>
        </div>
      </div>

      <!-- Table Rules Switches -->
      <div v-if="rulesOptions.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5">
        <div class="font-semibold text-[var(--text-primary)]">{{ t('campaignTableRulesSwitches') }}</div>
        <p v-if="rulesLocked" class="text-[11px] text-[var(--danger)]">{{ t('campaignTableRulesLocked') }}</p>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <label v-for="row in rulesOptions" :key="String(row.key)" class="space-y-1 text-[var(--text-muted)]">
            <span>{{ String(row.key).split('.').slice(-2).join(' · ') }}</span>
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
                {{ typeof val === 'number' ? `d${val}` : String(val).replaceAll('_', ' ') }}
              </option>
            </select>
          </label>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
</style>
