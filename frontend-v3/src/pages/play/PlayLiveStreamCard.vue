<script setup lang="ts">
import { computed } from 'vue'
import { Sparkles } from 'lucide-vue-next'
import PortraitImage from '@/components/PortraitImage.vue'
import type { GameDetail, PlayerSeat, StorySequence } from '@/api/types'
import { buildNarrativeLore, renderNarrativeMarkdown, useNarrativeHighlightPref } from '@/lib/narrativeHighlight'
import { useAppLocale } from '@/lib/i18n'
import { resolveNpcGender } from './usePlayChronicleMotion'

const props = defineProps<{
  gmTitle: string
  game?: GameDetail | null
  players?: PlayerSeat[]
  ruleId?: string
  npcs?: Array<Record<string, unknown>>
  compact?: boolean
  busy?: boolean
  liveStory?: StorySequence | null
  liveNarration?: string
  streamResetReason?: string
  smoothLiveNarration: string
  isLiveProseTyping: boolean
  smoothLiveSegText: string
  isLiveSegTyping: boolean
}>()

const emit = defineEmits<{
  flush: []
  'open-image': [src: string, alt?: string]
}>()

function onProseClick(event: MouseEvent) {
  const target = event.target
  const img = target instanceof HTMLElement ? target.closest('img') : null
  const url = img?.getAttribute('src') || ''
  if (!url) return
  event.preventDefault()
  event.stopPropagation()
  emit('open-image', url, img?.getAttribute('alt') || '')
}

const { t } = useAppLocale()
const { enabled: narrativeHighlight } = useNarrativeHighlightPref()
const narrativeLore = computed(() => buildNarrativeLore(props.game ?? null, props.players, props.npcs))
const npcGenderOf = (speakerName?: string, speakerId?: string) => resolveNpcGender(props.npcs, speakerName, speakerId)

function renderProse(source: string): string {
  return renderNarrativeMarkdown(source, {
    enabled: narrativeHighlight.value,
    lore: narrativeLore.value,
  })
}

const RETRY_LABEL_KEYS: Record<string, string> = {
  length_retry: 'streamRetryLength',
  story_retry: 'streamRetryStory',
  protocol_retry: 'streamRetryProtocol',
  dice_retry: 'streamRetryDice',
  quality_retry: 'streamRetryQuality',
}
const busyStatusLabel = computed(() => {
  const key = props.streamResetReason ? RETRY_LABEL_KEYS[props.streamResetReason] : ''
  return key ? t(key) : t('gmThinking')
})
</script>

<template>
  <!-- Live Streaming Story (Dialogue Mode) & Smooth Typewriter Narration Card (P0-22) -->
  <article
    v-if="liveStory?.segments?.length || liveNarration"
    class="df-chronicle-enter mx-auto w-full rounded-2xl border border-[var(--accent-border)] bg-[var(--glass-bg)] backdrop-blur-md px-5 md:px-6 py-4 space-y-3 shadow-sm"
    :class="compact ? 'max-w-full' : 'max-w-[820px]'"
    @click="emit('flush')"
  >
    <div class="flex items-center gap-2.5 text-xs text-[var(--accent-strong)] font-semibold">
      <span class="df-medallion h-7 w-7 rounded-full grid place-items-center text-[10.5px] font-bold shrink-0">{{ gmTitle.slice(0, 2) }}</span>
      <Sparkles class="h-3.5 w-3.5 animate-pulse" />
      <span>{{ gmTitle }} · {{ t('sseLiveStreaming') }}</span>
    </div>
    <div v-if="liveStory?.segments?.length" class="space-y-2.5">
      <div
        v-for="(seg, sIdx) in liveStory.segments"
        :key="`${sIdx}-${seg.kind}`"
        class="df-chronicle-enter"
        :class="seg.kind === 'dialogue' ? 'rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-4 py-3 flex items-start gap-3' : 'df-prose'"
        @click="seg.kind !== 'dialogue' && onProseClick($event)"
      >
        <PortraitImage
          v-if="seg.kind === 'dialogue'"
          :portrait="seg.portrait"
          :rule-id="ruleId"
          :seed="seg.speaker_id || seg.speaker_name"
          :name="seg.speaker_name || gmTitle"
          :gender="npcGenderOf(seg.speaker_name, seg.speaker_id)"
          :context-text="liveStory.segments.map(s => s.text).join('\n')"
          fallback-mode="silhouette"
          :size="34"
          class="mt-0.5 shrink-0"
        />
        <div class="min-w-0 flex-1 space-y-1">
          <strong v-if="seg.kind === 'dialogue'" class="block text-xs font-bold text-[var(--accent-strong)]">{{ seg.speaker_name || gmTitle }}</strong>
          <div class="df-prose" :class="seg.kind === 'dialogue' ? '' : 'df-prose-narrative'" @click="onProseClick">
            <span v-html="renderProse(sIdx === liveStory.segments.length - 1 ? smoothLiveSegText : seg.text)" />
            <span v-if="sIdx === liveStory.segments.length - 1 && isLiveSegTyping" class="df-stream-caret" aria-hidden="true" />
          </div>
        </div>
      </div>
    </div>
    <div v-else class="df-prose df-prose-narrative" @click="onProseClick">
      <span v-html="renderProse(smoothLiveNarration)" />
      <span v-if="isLiveProseTyping || busy" class="df-stream-caret" aria-hidden="true" />
    </div>
  </article>

  <!-- GM Thinking Placeholder Card (P1-11) -->
  <article
    v-else-if="busy"
    class="df-chronicle-enter mx-auto w-full rounded-2xl border border-[var(--border-subtle)] bg-[var(--glass-bg)] backdrop-blur-md px-5 py-4 space-y-2.5"
    :class="compact ? 'max-w-full' : 'max-w-[820px]'"
    data-testid="gm-thinking-card"
  >
    <div class="flex items-center gap-2.5 text-xs text-[var(--accent-strong)] font-semibold">
      <span class="df-medallion h-7 w-7 rounded-full grid place-items-center text-[10.5px] font-bold shrink-0 animate-pulse">{{ gmTitle.slice(0, 2) }}</span>
      <Sparkles class="h-3.5 w-3.5 animate-pulse" />
      <span>{{ gmTitle }} · {{ busyStatusLabel }}</span>
    </div>
    <div class="space-y-2 animate-pulse">
      <div class="h-3 w-4/5 rounded bg-[var(--bg-surface-3)]/70" />
      <div class="h-3 w-3/5 rounded bg-[var(--bg-surface-3)]/55" />
    </div>
  </article>
</template>
