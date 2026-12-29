<script setup lang="ts">
import { computed, ref } from 'vue'
import { BookCheck, Download, Hourglass, ScrollText } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { errorMessage } from '@/api/client'
import type { GameDetail } from '@/api/types'
import { playDeepApi, type JsonRecord } from '@/features/rulesets/api'
import { downloadResponse } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  gameKey: string
  game: GameDetail | null
}>()

const emit = defineEmits<{
  'open-finale': []
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const exporting = ref(false)

const lifecycleStatus = computed(() => {
  const raw = (props.game as unknown as JsonRecord | null)?.run_lifecycle
  if (raw && typeof raw === 'object') {
    return String((raw as JsonRecord).status || 'playing')
  }
  return props.game?.state === 'ended' ? 'ended' : 'playing'
})

const visible = computed(() => lifecycleStatus.value === 'preparing' || lifecycleStatus.value === 'ended')
const isEnded = computed(() => lifecycleStatus.value === 'ended')

async function handleExport() {
  if (!props.gameKey || !isEnded.value || exporting.value) return
  exporting.value = true
  try {
    const res = await playDeepApi.runStoryExport(props.gameKey)
    await downloadResponse(res, `${props.gameKey}-run-recap.json`)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    exporting.value = false
  }
}
</script>

<template>
  <div
    v-if="visible"
    class="shrink-0 px-4 md:px-6 pt-2 z-20"
    data-testid="play-lifecycle-banner"
    role="status"
  >
    <div
      class="mx-auto w-full max-w-[840px] rounded-2xl border px-4 py-2.5 flex flex-wrap items-center justify-between gap-2.5 text-xs"
      :class="isEnded
        ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/50 text-[var(--text-primary)]'
        : 'border-[var(--warning)]/45 bg-[var(--warning-soft)]/60 text-[var(--text-primary)]'"
    >
      <div class="flex items-center gap-2 min-w-0">
        <BookCheck v-if="isEnded" class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
        <Hourglass v-else class="h-4 w-4 text-[var(--warning)] shrink-0" />
        <div class="min-w-0">
          <strong class="block text-[var(--text-primary)]">
            {{ isEnded ? t('runLifecycleEndedTitle') : t('runLifecyclePreparingTitle') }}
          </strong>
          <p class="text-[11px] text-[var(--text-secondary)]">
            {{ isEnded ? t('runLifecycleEndedHint') : t('runLifecyclePreparingHint') }}
          </p>
        </div>
      </div>

      <div class="flex items-center gap-1.5 shrink-0">
        <DfButton size="xs" variant="outline" data-testid="lifecycle-open-finale-btn" @click="emit('open-finale')">
          <ScrollText class="h-3.5 w-3.5" />
          <span>{{ t('runLifecycleViewFinale') }}</span>
        </DfButton>
        <DfButton
          v-if="isEnded"
          size="xs"
          variant="primary"
          :loading="exporting"
          data-testid="lifecycle-export-btn"
          @click="handleExport"
        >
          <Download class="h-3.5 w-3.5" />
          <span>{{ t('runStoryExport') }}</span>
        </DfButton>
      </div>
    </div>
  </div>
</template>
