<script setup lang="ts">
import { computed } from 'vue'
import { AlertTriangle, BookMarked, Download, ScrollText, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { JsonRecord } from '@/features/rulesets/api'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  data: JsonRecord | null
  isGm: boolean
  busy: boolean
}>()

const emit = defineEmits<{
  generate: [kind: 'plan' | 'finale']
  action: [kind: 'advance' | 'carry']
  'adventure-draft': []
  export: []
}>()

const { t } = useAppLocale()

const story = computed<JsonRecord>(() => {
  const s = props.data?.story
  return s && typeof s === 'object' ? (s as JsonRecord) : {}
})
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
const finale = computed<JsonRecord>(() => {
  const f = props.data?.finale
  return f && typeof f === 'object' ? (f as JsonRecord) : {}
})
</script>

<template>
  <div class="space-y-4">
    <div v-if="isGm" class="flex flex-wrap gap-2">
      <DfButton size="xs" variant="outline" :loading="busy" @click="emit('generate', 'plan')">
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ t('runStoryPlan') }}</span>
      </DfButton>
      <DfButton size="xs" variant="outline" :loading="busy" @click="emit('generate', 'finale')">
        <BookMarked class="h-3.5 w-3.5" />
        <span>{{ t('runStoryFinale') }}</span>
      </DfButton>
      <DfButton size="xs" variant="outline" :loading="busy" @click="emit('action', 'advance')">
        {{ t('profileAdvance') }}
      </DfButton>
      <DfButton size="xs" variant="outline" :loading="busy" @click="emit('action', 'carry')">
        {{ t('runStoryCarry') }}
      </DfButton>
      <DfButton size="xs" variant="outline" :loading="busy" @click="emit('adventure-draft')">
        {{ t('runStoryAdventureDraft') }}
      </DfButton>
      <DfButton size="xs" variant="primary" @click="emit('export')">
        <Download class="h-3.5 w-3.5" />
        <span>{{ t('runStoryExport') }}</span>
      </DfButton>
    </div>

    <div v-if="!data" class="py-8 text-center text-xs text-[var(--text-muted)]">{{ t('noData') }}</div>
    <div v-else class="space-y-3 text-xs">
      <div v-if="finale.status" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-3.5 py-2.5 flex items-center justify-between">
        <span class="text-[var(--text-muted)]">{{ t('status') }}</span>
        <strong class="font-mono text-[var(--accent-strong)]">{{ finale.status }}</strong>
      </div>

      <div v-if="plan" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3.5 space-y-2">
        <div class="flex items-center justify-between gap-2">
          <strong class="inline-flex items-center gap-1.5 text-[var(--accent-strong)]">
            <ScrollText class="h-3.5 w-3.5" />
            <span>{{ plan.theme || t('playDeepTabRunStory') }}</span>
          </strong>
          <span v-if="plan.mode" class="px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[10.5px] text-[var(--text-muted)]">{{ plan.mode }}</span>
        </div>
        <p v-if="plan.party_goal" class="text-[var(--text-secondary)] leading-relaxed">{{ plan.party_goal }}</p>
      </div>

      <div v-if="currentScene" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/30 p-3.5 space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <strong class="text-[var(--text-primary)]">{{ currentScene.title || currentScene.id }}</strong>
          <span class="text-[10.5px] font-mono text-[var(--accent-strong)]">{{ currentScene.kind || '' }}</span>
        </div>
        <p v-if="currentScene.objective" class="text-[var(--text-secondary)]">{{ currentScene.objective }}</p>
        <p v-if="story.exit || currentScene.exit" class="text-[11px] text-[var(--text-muted)]">{{ story.exit || currentScene.exit }}</p>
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
  </div>
</template>
