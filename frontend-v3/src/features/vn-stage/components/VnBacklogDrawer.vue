<script setup lang="ts">
import { computed } from 'vue'
import { History, Volume2 } from 'lucide-vue-next'
import type { LogEntry } from '@/api/types'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { useAppLocale } from '@/lib/i18n'
import { normalizeEmotion, type CanonicalEmotion, type VnBacklogEntry, type VnStorySegmentInput } from '../engine/types'

const props = withDefaults(defineProps<{
  open: boolean
  entries: LogEntry[]
  speakingKey?: string
}>(), {
  speakingKey: '',
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  replay: [payload: { key: string; text: string; speakerId?: string; voiceProfile?: string }]
}>()

const { t } = useAppLocale()

const EMOTION_LABEL_KEYS: Record<CanonicalEmotion, string> = {
  neutral: 'vnStageEmotionNeutral',
  happy: 'vnStageEmotionHappy',
  shy: 'vnStageEmotionShy',
  angry: 'vnStageEmotionAngry',
  sad: 'vnStageEmotionSad',
  surprised: 'vnStageEmotionSurprised',
  serious: 'vnStageEmotionSerious',
  smug: 'vnStageEmotionSmug',
}

const backlogItems = computed<VnBacklogEntry[]>(() => {
  const result: VnBacklogEntry[] = []
  props.entries.forEach((entry, entryIdx) => {
    const round = Number(entry.round ?? entryIdx + 1)
    const rawSegments = (entry.story?.segments ?? []) as VnStorySegmentInput[]
    if (rawSegments.length) {
      rawSegments.forEach((seg, segIdx) => {
        if (!seg || typeof seg.text !== 'string' || !seg.text.trim()) return
        const key = `bl-r${round}-s${segIdx}-${seg.id || ''}`
        result.push({
          key,
          round,
          sourceEntry: entry,
          beat: {
            id: seg.id || key,
            round,
            index: segIdx,
            kind: seg.kind === 'dialogue' ? 'dialogue' : 'narration',
            text: seg.text,
            speakerId: seg.speaker_id || undefined,
            speakerName: seg.speaker_name || undefined,
            emotion: normalizeEmotion(seg.emotion),
            portrait: seg.portrait ?? null,
            voiceProfile: typeof seg.voice_profile === 'string' ? seg.voice_profile : undefined,
          },
        })
      })
    } else if (typeof entry.gm_response === 'string' && entry.gm_response.trim()) {
      const key = `bl-r${round}-raw`
      result.push({
        key,
        round,
        sourceEntry: entry,
        beat: {
          id: key,
          round,
          index: 0,
          kind: 'narration',
          text: entry.gm_response.trim(),
          emotion: 'neutral',
        },
      })
    }
  })
  return result.reverse()
})

function onReplay(item: VnBacklogEntry) {
  emit('replay', {
    key: item.key,
    text: item.beat.text,
    speakerId: item.beat.speakerId,
    voiceProfile: item.beat.voiceProfile,
  })
}
</script>

<template>
  <DfModal
    :open="open"
    :title="t('vnStageBacklogTitle')"
    :subtitle="t('vnStageBacklogSubtitle')"
    size="lg"
    @update:open="emit('update:open', $event)"
  >
    <DfEmptyState
      v-if="!backlogItems.length"
      :icon="History"
      :title="t('vnStageBacklogEmpty')"
      :description="t('vnStageBacklogEmptyHint')"
    />

    <ol v-else class="space-y-3">
      <li
        v-for="item in backlogItems"
        :key="item.key"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/85 px-4 py-3 space-y-1.5"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-2 min-w-0">
            <DfBadge variant="neutral" size="sm">
              {{ t('vnStageRoundLabel', { round: item.round }) }}
            </DfBadge>
            <span
              v-if="item.beat.kind === 'dialogue' && (item.beat.speakerName || item.beat.speakerId)"
              class="text-[13.5px] font-semibold text-[var(--accent-strong)] truncate"
            >
              {{ item.beat.speakerName || item.beat.speakerId }}
            </span>
            <span v-else class="text-[12px] text-[var(--text-muted)]">
              {{ t('vnStageNarrationLabel') }}
            </span>
            <DfBadge
              v-if="item.beat.kind === 'dialogue' && item.beat.emotion !== 'neutral'"
              variant="accent"
              size="sm"
            >
              {{ t(EMOTION_LABEL_KEYS[item.beat.emotion]) }}
            </DfBadge>
          </div>

          <DfButton
            :variant="speakingKey === item.key ? 'accent-soft' : 'ghost'"
            size="xs"
            :aria-label="speakingKey === item.key ? t('vnStageStopVoice') : t('vnStageReplayVoice')"
            @click="onReplay(item)"
          >
            <Volume2 class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span class="hidden sm:inline">
              {{ speakingKey === item.key ? t('vnStageStopVoice') : t('vnStageReplayVoice') }}
            </span>
          </DfButton>
        </div>

        <p
          class="text-[14.5px] leading-relaxed whitespace-pre-wrap break-words"
          :class="item.beat.kind === 'dialogue' ? 'text-[var(--text-primary)]' : 'text-[var(--text-secondary)]'"
        >
          {{ item.beat.text }}
        </p>
      </li>
    </ol>
  </DfModal>
</template>
