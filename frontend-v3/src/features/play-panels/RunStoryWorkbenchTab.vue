<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertTriangle, ArrowRight, Check, ScrollText, Sparkles, Trash2 } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import type { JsonRecord } from '@/features/rulesets/api'
import { useAppLocale } from '@/lib/i18n'
import RunStoryFinaleSection from './RunStoryFinaleSection.vue'

const props = withDefaults(defineProps<{
  data: JsonRecord | null
  isGm: boolean
  busy: boolean
  latestRound?: number
  planDraft?: JsonRecord | null
  finaleDraft?: { epilogue?: string; recap?: string } | null
}>(), {
  latestRound: 0,
  planDraft: null,
  finaleDraft: null,
})

const emit = defineEmits<{
  'generate-plan': [instructions: string]
  'adopt-plan': [payload: JsonRecord]
  'discard-plan': []
  'advance-scene': [payload: JsonRecord]
  'prepare-finale': []
  'generate-finale': [jobId: string]
  'save-materials': [payload: JsonRecord]
  'commit-finale': [payload: JsonRecord]
  'cancel-finale': [jobId: string]
  'settle-intermission': [receiptId: string]
  carry: []
  'adventure-draft': []
  export: []
}>()

const { t } = useAppLocale()
const planInstructions = ref('')
const evidenceInput = ref('')

const runId = computed(() => String(props.data?.run_id || ''))
const adventureBound = computed(() => Boolean(props.data?.adventure_bound))
const story = computed<JsonRecord>(() => {
  const s = props.data?.story
  return s && typeof s === 'object' ? (s as JsonRecord) : {}
})
const finale = computed<JsonRecord>(() => {
  const f = props.data?.finale
  return f && typeof f === 'object' ? (f as JsonRecord) : {}
})
const finaleStatus = computed(() =>
  String(finale.value.status || (finale.value.archive ? 'ended' : finale.value.job ? 'preparing' : 'playing')),
)
const runReadonly = computed(() => finaleStatus.value === 'preparing' || finaleStatus.value === 'ended')
const canCreatePlan = computed(() => props.isGm && !adventureBound.value && !runReadonly.value)

const plan = computed<JsonRecord | null>(() => {
  const p = story.value.plan
  return p && typeof p === 'object' ? (p as JsonRecord) : null
})
const scenes = computed<JsonRecord[]>(() =>
  Array.isArray(plan.value?.scenes) ? (plan.value!.scenes as JsonRecord[]) : [],
)
const currentId = computed(() => String(story.value.current_id || ''))
const currentScene = computed(() => scenes.value.find(s => String(s.id) === currentId.value) || null)
const warnings = computed<string[]>(() =>
  Array.isArray(story.value.warnings) ? story.value.warnings.map(String) : [],
)

const draftPlan = computed<JsonRecord | null>(() => {
  const raw = props.planDraft?.plan
  return raw && typeof raw === 'object' ? (raw as JsonRecord) : null
})
const draftScenes = computed<JsonRecord[]>(() =>
  Array.isArray(draftPlan.value?.scenes) ? (draftPlan.value!.scenes as JsonRecord[]) : [],
)

const nextSceneCandidates = computed<Array<{ id: string; title: string }>>(() => {
  const possible = story.value.possible_next_nodes
  if (Array.isArray(possible) && possible.length) {
    return (possible as JsonRecord[])
      .filter(item => item && item.id)
      .map(item => ({ id: String(item.id), title: String(item.name || item.title || item.id) }))
  }
  const nextIds = Array.isArray(currentScene.value?.next_ids)
    ? (currentScene.value!.next_ids as unknown[]).map(String).filter(Boolean)
    : []
  if (nextIds.length) {
    return nextIds.map((id) => {
      const match = scenes.value.find(sc => String(sc.id) === id)
      return { id, title: String(match?.title || id) }
    })
  }
  return scenes.value
    .filter(sc => String(sc.id) && String(sc.id) !== currentId.value)
    .map(sc => ({ id: String(sc.id), title: String(sc.title || sc.id) }))
})

watch(
  () => [story.value.candidate, props.latestRound],
  () => {
    const candidate = story.value.candidate as JsonRecord | undefined
    const rounds = Array.isArray(candidate?.evidence_rounds)
      ? candidate!.evidence_rounds.map(Number).filter(n => Number.isInteger(n) && n > 0)
      : []
    if (rounds.length) {
      evidenceInput.value = rounds.join(', ')
    } else if (!evidenceInput.value.trim() && props.latestRound > 0) {
      evidenceInput.value = String(props.latestRound)
    }
  },
  { immediate: true },
)

const parsedEvidenceRounds = computed(() =>
  evidenceInput.value
    .split(/[,，\s]+/u)
    .map(s => Number(s.trim()))
    .filter(n => Number.isInteger(n) && n > 0),
)

function adoptDraftPlan() {
  if (!draftPlan.value || !props.planDraft) return
  emit('adopt-plan', {
    run_id: String(props.planDraft.run_id || runId.value),
    revision: Number(props.planDraft.revision ?? story.value.revision ?? 0),
    plan: draftPlan.value,
    source: String(props.planDraft.source || 'ai_original'),
  })
}

function advanceToScene(targetSceneId: string) {
  if (!targetSceneId || runReadonly.value) return
  const rounds = parsedEvidenceRounds.value.length
    ? parsedEvidenceRounds.value
    : (props.latestRound > 0 ? [props.latestRound] : [1])
  emit('advance-scene', {
    run_id: runId.value,
    confirmed: true,
    candidate: {
      format_version: 1,
      run_id: runId.value,
      revision: Number(story.value.revision ?? 0),
      from_id: currentId.value,
      to_id: targetSceneId,
      evidence_rounds: rounds,
    },
  })
}
</script>

<template>
  <div class="space-y-4">
    <div v-if="!data" class="py-8 text-center text-xs text-[var(--text-muted)]">{{ t('noData') }}</div>
    <template v-else>
      <!-- Plan Generation Controls (GM) -->
      <section v-if="isGm" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-2.5 text-xs">
        <DfAlert v-if="adventureBound" variant="info" data-testid="run-story-adventure-bound-hint">
          {{ t('runStoryAdventureBoundHint') }}
        </DfAlert>
        <DfAlert v-else-if="runReadonly" variant="warning">
          {{ t('runStoryReadonlyPlanHint') }}
        </DfAlert>

        <div class="flex flex-wrap items-end gap-2">
          <div class="flex-1 min-w-[200px]">
            <DfField :label="t('runStoryInstructionsLabel')">
              <template #default="{ id }">
                <DfInput
                  :id="id"
                  v-model="planInstructions"
                  type="text"
                  :disabled="busy || !canCreatePlan"
                  :placeholder="t('runStoryInstructionsPlaceholder')"
                  data-testid="run-story-instructions-input"
                />
              </template>
            </DfField>
          </div>
          <DfButton
            size="sm"
            variant="outline"
            :loading="busy"
            :disabled="!canCreatePlan"
            data-testid="run-story-generate-plan-btn"
            @click="emit('generate-plan', planInstructions.trim())"
          >
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('runStoryPlan') }}</span>
          </DfButton>
          <DfButton
            v-if="plan && !adventureBound"
            size="sm"
            variant="outline"
            :loading="busy"
            data-testid="run-story-adventure-draft-btn"
            @click="emit('adventure-draft')"
          >
            {{ t('runStoryAdventureDraft') }}
          </DfButton>
        </div>

        <!-- Generated Plan Draft Preview -->
        <div
          v-if="draftPlan"
          class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/25 p-3 space-y-2"
          data-testid="run-story-plan-draft"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <strong class="text-[var(--accent-strong)]">{{ t('runStoryDraftPreviewTitle') }}</strong>
            <div class="flex items-center gap-1.5">
              <DfButton size="xs" variant="primary" :loading="busy" data-testid="run-story-adopt-plan-btn" @click="adoptDraftPlan">
                <Check class="h-3.5 w-3.5" />
                <span>{{ t('runStoryAdoptPlan') }}</span>
              </DfButton>
              <DfButton size="xs" variant="ghost" :disabled="busy" data-testid="run-story-discard-plan-btn" @click="emit('discard-plan')">
                <Trash2 class="h-3.5 w-3.5" />
                <span>{{ t('runStoryDiscardDraft') }}</span>
              </DfButton>
            </div>
          </div>
          <p v-if="draftPlan.theme" class="font-semibold text-[var(--text-primary)]">{{ draftPlan.theme }}</p>
          <p v-if="draftPlan.party_goal" class="text-[var(--text-secondary)]">{{ draftPlan.party_goal }}</p>
          <ol v-if="draftScenes.length" class="space-y-1 pl-4 list-decimal text-[11px] text-[var(--text-secondary)]">
            <li v-for="(sc, idx) in draftScenes" :key="String(sc.id || idx)">
              <strong class="text-[var(--text-primary)]">{{ sc.title || sc.id }}</strong>
              <span v-if="sc.objective"> — {{ sc.objective }}</span>
            </li>
          </ol>
        </div>
      </section>

      <!-- Active Plan & Scene Progression -->
      <div v-if="plan" class="space-y-3 text-xs">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3.5 space-y-2">
          <div class="flex items-center justify-between gap-2">
            <strong class="inline-flex items-center gap-1.5 text-[var(--accent-strong)]">
              <ScrollText class="h-3.5 w-3.5" />
              <span>{{ plan.theme || t('playDeepTabRunStory') }}</span>
            </strong>
            <span v-if="plan.mode" class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[10.5px] text-[var(--text-muted)]">
              {{ plan.mode }}
            </span>
          </div>
          <p v-if="plan.party_goal" class="text-[var(--text-secondary)] leading-relaxed">{{ plan.party_goal }}</p>
        </div>

        <div v-if="currentScene" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/30 p-3.5 space-y-2">
          <div class="flex items-center justify-between gap-2">
            <strong class="text-[var(--text-primary)]">{{ currentScene.title || currentScene.id }}</strong>
            <span class="text-[10.5px] font-mono text-[var(--accent-strong)]">{{ currentScene.kind || '' }}</span>
          </div>
          <p v-if="currentScene.objective" class="text-[var(--text-secondary)]">{{ currentScene.objective }}</p>
          <p v-if="story.exit || currentScene.exit" class="text-[11px] text-[var(--text-muted)]">
            {{ story.exit || currentScene.exit }}
          </p>

          <!-- Next Scene Candidates (GM) -->
          <div v-if="isGm && !runReadonly && nextSceneCandidates.length" class="pt-2 border-t border-[var(--border-subtle)] space-y-2" data-testid="run-story-advance-box">
            <DfField :label="t('runStoryEvidenceRoundsLabel')">
              <template #default="{ id }">
                <DfInput
                  :id="id"
                  v-model="evidenceInput"
                  type="text"
                  :disabled="busy"
                  :placeholder="t('runStoryEvidenceRoundsPlaceholder')"
                  data-testid="run-story-evidence-input"
                />
              </template>
            </DfField>
            <div class="flex flex-wrap gap-1.5">
              <DfButton
                v-for="cand in nextSceneCandidates"
                :key="cand.id"
                size="xs"
                variant="primary"
                :loading="busy"
                :data-testid="`run-story-advance-${cand.id}`"
                @click="advanceToScene(cand.id)"
              >
                <ArrowRight class="h-3 w-3" />
                <span>{{ t('runStoryAdvanceTo', { scene: cand.title }) }}</span>
              </DfButton>
            </div>
          </div>
        </div>

        <div v-if="story.stall_hint" class="rounded-xl border border-[var(--warning)]/40 bg-[var(--warning-soft)] p-3 flex items-start gap-2 text-[var(--text-primary)]">
          <AlertTriangle class="h-4 w-4 text-[var(--warning)] shrink-0 mt-0.5" />
          <span>{{ story.stall_hint }}</span>
        </div>

        <div v-if="scenes.length" class="space-y-1.5">
          <div
            v-for="(sc, idx) in scenes"
            :key="String(sc.id || idx)"
            class="rounded-lg border px-3 py-2 flex items-center justify-between gap-2"
            :class="String(sc.id) === currentId ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/25' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]'"
          >
            <div class="min-w-0">
              <strong class="text-[var(--text-primary)] truncate block">{{ idx + 1 }}. {{ sc.title || sc.id }}</strong>
              <span v-if="sc.objective" class="text-[11px] text-[var(--text-muted)] truncate block">{{ sc.objective }}</span>
            </div>
            <span class="text-[10.5px] font-mono text-[var(--text-muted)] shrink-0">{{ sc.kind || '' }}</span>
          </div>
        </div>

        <div v-if="warnings.length" class="rounded-xl border border-[var(--warning)]/35 bg-[var(--warning-soft)] p-3 space-y-1">
          <p v-for="(w, i) in warnings" :key="i" class="text-[11.5px] text-[var(--text-primary)]">{{ w }}</p>
        </div>
      </div>

      <!-- Finale & Intermission Pipeline -->
      <RunStoryFinaleSection
        :data="data"
        :is-gm="isGm"
        :busy="busy"
        :finale-draft="finaleDraft"
        @prepare-finale="emit('prepare-finale')"
        @generate-finale="emit('generate-finale', $event)"
        @save-materials="emit('save-materials', $event)"
        @commit-finale="emit('commit-finale', $event)"
        @cancel-finale="emit('cancel-finale', $event)"
        @settle-intermission="emit('settle-intermission', $event)"
        @carry="emit('carry')"
        @export="emit('export')"
      />
    </template>
  </div>
</template>
