<script setup lang="ts">
import { computed } from 'vue'
import { CheckCircle2, Compass, GitBranch, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { JsonRecord } from '@/features/rulesets/api'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  data: JsonRecord | null
  isGm: boolean
  busy: boolean
}>()

const emit = defineEmits<{
  'complete-node': [nodeId: string]
  'choose-branch': [nodeId: string, choiceId: string]
  'dismiss-suggestion': [proposalId: string]
}>()

const { t } = useAppLocale()

const adventureObj = computed<JsonRecord | null>(() => {
  if (!props.data) return null
  const inner = props.data.adventure
  return (inner && typeof inner === 'object' ? inner : props.data) as JsonRecord
})

const projection = computed<JsonRecord | null>(() => {
  const p = adventureObj.value?.projection
  return p && typeof p === 'object' ? (p as JsonRecord) : null
})

const binding = computed<JsonRecord>(() => {
  const b = adventureObj.value?.binding
  return b && typeof b === 'object' ? (b as JsonRecord) : {}
})

const progress = computed<JsonRecord>(() => {
  const pr = projection.value?.progress
  return pr && typeof pr === 'object' ? (pr as JsonRecord) : {}
})

const activeNodeIds = computed(() => new Set<string>(
  Array.isArray(progress.value.active_nodes) ? progress.value.active_nodes.map(String) : [],
))

const chapters = computed<JsonRecord[]>(() =>
  Array.isArray(projection.value?.chapters) ? (projection.value!.chapters as JsonRecord[]) : [],
)

const nodes = computed<JsonRecord[]>(() =>
  Array.isArray(projection.value?.nodes) ? (projection.value!.nodes as JsonRecord[]) : [],
)

const suggestions = computed<JsonRecord[]>(() =>
  Array.isArray(progress.value.completion_suggestions) ? (progress.value.completion_suggestions as JsonRecord[]) : [],
)

const goals = computed<JsonRecord[]>(() => {
  const objs = Array.isArray(projection.value?.objectives) ? (projection.value!.objectives as JsonRecord[]) : []
  const miles = Array.isArray(projection.value?.milestones) ? (projection.value!.milestones as JsonRecord[]) : []
  return [...objs, ...miles]
})

function nodesInChapter(chapterId: string): JsonRecord[] {
  return nodes.value.filter(n => String(n.chapter_id || '') === chapterId)
}

const ungroupedNodes = computed(() => nodes.value.filter(n => !n.chapter_id))

function transitionsOf(node: JsonRecord): JsonRecord[] {
  return Array.isArray(node.transitions) ? (node.transitions as JsonRecord[]).filter(tr => tr && typeof tr === 'object' && tr.choice_id) : []
}
</script>

<template>
  <div v-if="!adventureObj" class="py-8 text-center text-xs text-[var(--text-muted)]">
    {{ t('adventurePanelNone') }}
  </div>
  <div v-else-if="adventureObj.available === false" class="rounded-xl border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-4 text-xs space-y-1.5">
    <strong class="text-[var(--danger)]">{{ t('adventurePanelUnavailable') }}</strong>
    <p v-if="binding.adventure_id" class="text-[var(--text-secondary)] font-mono">{{ binding.adventure_id }} · {{ binding.version || '' }}</p>
  </div>
  <div v-else-if="!projection" class="py-8 text-center text-xs text-[var(--text-muted)]">
    {{ t('adventurePanelFreeformHint') }}
  </div>
  <div v-else class="space-y-4">
    <div v-if="binding.adventure_id" class="flex flex-wrap items-center justify-between gap-2 text-xs">
      <span class="inline-flex items-center gap-1.5 font-semibold text-[var(--accent-strong)]">
        <Compass class="h-3.5 w-3.5" />
        <span>{{ binding.adventure_id }}</span>
      </span>
      <span v-if="binding.version" class="font-mono text-[11px] text-[var(--text-muted)]">v{{ binding.version }}</span>
    </div>

    <!-- Completion Suggestions (GM only) -->
    <div v-if="isGm && suggestions.length" class="space-y-2 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/35 p-3">
      <div class="text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ t('adventureSuggestionsTitle', { count: suggestions.length }) }}</span>
      </div>
      <div v-for="sug in suggestions" :key="String(sug.proposal_id)" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div class="min-w-0 flex-1">
          <strong class="text-[var(--text-primary)]">{{ sug.node_id }}</strong>
          <p class="text-[11px] text-[var(--text-secondary)] mt-0.5">{{ sug.reason }}</p>
        </div>
        <div class="flex gap-1.5 shrink-0">
          <DfButton size="xs" variant="primary" :loading="busy" @click="emit('complete-node', String(sug.node_id))">
            {{ t('adventureCompleteNode') }}
          </DfButton>
          <DfButton size="xs" variant="ghost" :loading="busy" @click="emit('dismiss-suggestion', String(sug.proposal_id))">
            {{ t('adventureSuggestionIgnore') }}
          </DfButton>
        </div>
      </div>
    </div>

    <!-- Chapters & Nodes -->
    <div v-for="ch in chapters" :key="String(ch.id)" class="space-y-2">
      <h4 class="text-xs font-bold text-[var(--text-secondary)] uppercase tracking-wider">{{ ch.name || ch.id }}</h4>
      <div class="space-y-2">
        <article
          v-for="node in nodesInChapter(String(ch.id))"
          :key="String(node.id)"
          class="rounded-xl border p-3 space-y-2 text-xs"
          :class="activeNodeIds.has(String(node.id)) ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/25' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60'"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0">
              <strong class="text-[var(--text-primary)] truncate">{{ node.name || node.id }}</strong>
              <span class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] text-[10px] font-mono text-[var(--text-muted)]">{{ node.type }}</span>
              <span v-if="activeNodeIds.has(String(node.id))" class="px-1.5 py-0.5 rounded-full bg-[var(--accent-soft)] text-[10px] font-semibold text-[var(--accent-strong)]">{{ t('statusActive') }}</span>
            </div>
            <DfButton
              v-if="isGm && activeNodeIds.has(String(node.id))"
              size="xs"
              variant="primary"
              :loading="busy"
              @click="emit('complete-node', String(node.id))"
            >
              <CheckCircle2 class="h-3.5 w-3.5" />
              <span>{{ t('adventureCompleteNode') }}</span>
            </DfButton>
          </div>
          <p v-if="node.description" class="text-[var(--text-secondary)] leading-relaxed">{{ node.description }}</p>
          <div v-if="activeNodeIds.has(String(node.id)) && transitionsOf(node).length" class="flex flex-wrap gap-1.5 pt-1">
            <DfButton
              v-for="tr in transitionsOf(node)"
              :key="String(tr.choice_id)"
              size="xs"
              variant="outline"
              :loading="busy"
              @click="emit('choose-branch', String(node.id), String(tr.choice_id))"
            >
              <GitBranch class="h-3 w-3" />
              <span>{{ tr.choice_label || tr.choice_id }}</span>
            </DfButton>
          </div>
        </article>
      </div>
    </div>

    <div v-if="ungroupedNodes.length" class="space-y-2">
      <h4 class="text-xs font-bold text-[var(--text-secondary)]">{{ t('adventureUnsortedNodes') }}</h4>
      <article
        v-for="node in ungroupedNodes"
        :key="String(node.id)"
        class="rounded-xl border p-3 space-y-2 text-xs"
        :class="activeNodeIds.has(String(node.id)) ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/25' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60'"
      >
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <strong class="text-[var(--text-primary)] truncate">{{ node.name || node.id }}</strong>
            <span v-if="activeNodeIds.has(String(node.id))" class="px-1.5 py-0.5 rounded-full bg-[var(--accent-soft)] text-[10px] font-semibold text-[var(--accent-strong)]">{{ t('statusActive') }}</span>
          </div>
          <DfButton v-if="isGm && activeNodeIds.has(String(node.id))" size="xs" variant="primary" :loading="busy" @click="emit('complete-node', String(node.id))">
            {{ t('adventureCompleteNode') }}
          </DfButton>
        </div>
        <p v-if="node.description" class="text-[var(--text-secondary)]">{{ node.description }}</p>
        <div v-if="activeNodeIds.has(String(node.id)) && transitionsOf(node).length" class="flex flex-wrap gap-1.5 pt-1">
          <DfButton
            v-for="tr in transitionsOf(node)"
            :key="String(tr.choice_id)"
            size="xs"
            variant="outline"
            :loading="busy"
            @click="emit('choose-branch', String(node.id), String(tr.choice_id))"
          >
            <GitBranch class="h-3 w-3" />
            <span>{{ tr.choice_label || tr.choice_id }}</span>
          </DfButton>
        </div>
      </article>
    </div>

    <div v-if="goals.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-1.5 text-xs">
      <strong class="text-[var(--accent-strong)]">{{ t('adventureGoals') }}</strong>
      <div v-for="g in goals" :key="String(g.id)" class="text-[var(--text-secondary)]">
        {{ g.name || g.id }}
      </div>
    </div>
  </div>
</template>
