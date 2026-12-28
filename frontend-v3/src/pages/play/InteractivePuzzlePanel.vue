<script setup lang="ts">
import { computed, inject, toRef } from 'vue'
import { BookOpenCheck, KeyRound } from 'lucide-vue-next'
import type { PlayViewerQuery } from '@/api/modules/games'
import type { PlayerSeat } from '@/api/types'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { playPuzzlesKey } from '@/features/play/usePlayInvestigation'
import { useInteractivePuzzles } from '@/features/play/useInteractivePuzzles'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  gameKey: string
  players: PlayerSeat[]
  activeUserId?: string
  viewerQuery?: PlayViewerQuery
  refreshVersion?: number
  readonly?: boolean
  showEpilogueStandalone?: boolean
}>(), {
  readonly: false,
  showEpilogueStandalone: false,
})

const { t } = useAppLocale()
const {
  puzzles,
  answerDrafts,
  feedbackById,
  busyId,
  epilogueOpen,
  epilogueData,
  epilogueBusy,
  submitAnswer,
  openPersonalEpilogue,
} = inject(playPuzzlesKey, null) ?? useInteractivePuzzles({
  gameKey: toRef(props, 'gameKey'),
  activeUserId: toRef(props, 'activeUserId'),
  viewerQuery: toRef(props, 'viewerQuery'),
  refreshVersion: toRef(props, 'refreshVersion'),
})

const isSeated = computed(() => Boolean(
  props.activeUserId && props.players.some(p => p.user_id && p.user_id === props.activeUserId),
))

function updateDraft(puzzleId: string, val: string) {
  answerDrafts.value = { ...answerDrafts.value, [puzzleId]: val }
}
</script>

<template>
  <!-- 04-UX.md UX-01: Render nothing when no active puzzles exist and epilogue entry is not requested. -->
  <section
    v-if="puzzles.length || (showEpilogueStandalone && isSeated)"
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 overflow-hidden text-xs"
    data-testid="interactive-puzzle-panel"
  >
    <div class="px-3 py-2 flex items-center justify-between gap-2" :class="puzzles.length ? 'border-b border-[var(--border-subtle)]' : ''">
      <span class="inline-flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
        <KeyRound class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ puzzles.length ? t('puzzlePanelTitle') : t('personalEpilogueModalTitle') }}</span>
      </span>
      <DfButton
        v-if="isSeated"
        size="sm"
        variant="ghost"
        class="!h-6 !px-2 text-[11px]"
        data-testid="personal-epilogue-btn"
        :disabled="epilogueBusy"
        @click="openPersonalEpilogue"
      >
        <BookOpenCheck class="h-3 w-3 mr-1" />
        {{ t('personalEpilogueBtn') }}
      </DfButton>
    </div>

    <div v-if="puzzles.length" class="divide-y divide-[var(--border-subtle)]">
      <div
        v-for="puz in puzzles"
        :key="puz.puzzle_id"
        class="p-2.5 space-y-1.5"
        :data-testid="`puzzle-item-${puz.puzzle_id}`"
      >
        <div class="flex items-center justify-between gap-2">
          <strong class="font-medium text-[var(--text-primary)] truncate">{{ puz.title }}</strong>
          <span class="text-[10.5px] font-mono text-[var(--text-muted)] shrink-0">
            {{ puz.status === 'solved' ? t('puzzleStatusSolved') : puz.status === 'locked' ? t('puzzleStatusLocked') : `${puz.attempts_used}/${puz.max_attempts || '∞'}` }}
          </span>
        </div>
        <p v-if="puz.prompt" class="text-[11.5px] text-[var(--text-secondary)] leading-relaxed">
          {{ puz.prompt }}
        </p>

        <form
          v-if="!readonly && isSeated && puz.status === 'active'"
          class="flex items-center gap-1.5 pt-0.5"
          @submit.prevent="submitAnswer(puz)"
        >
          <DfInput
            :model-value="answerDrafts[puz.puzzle_id] || ''"
            size="sm"
            class="flex-1"
            :placeholder="t('puzzleAnswerPlaceholder')"
            @update:model-value="val => updateDraft(puz.puzzle_id, String(val ?? ''))"
          />
          <DfButton
            type="submit"
            size="sm"
            variant="outline"
            :data-testid="`puzzle-submit-${puz.puzzle_id}`"
            :disabled="busyId === puz.puzzle_id || !(answerDrafts[puz.puzzle_id] || '').trim()"
          >
            {{ t('puzzleSubmitBtn') }}
          </DfButton>
        </form>

        <div
          v-if="feedbackById[puz.puzzle_id] === 'wrong'"
          class="text-[11px] text-[var(--warning)]"
          :data-testid="`puzzle-wrong-${puz.puzzle_id}`"
        >
          {{ t('puzzleWrongAttempt') }}
        </div>
        <div
          v-else-if="feedbackById[puz.puzzle_id] === 'solved'"
          class="text-[11px] text-[var(--success)]"
          :data-testid="`puzzle-solved-${puz.puzzle_id}`"
        >
          {{ t('puzzleSolvedNotice') }}
        </div>
        <div
          v-else-if="feedbackById[puz.puzzle_id] === 'locked'"
          class="text-[11px] text-[var(--danger)]"
          :data-testid="`puzzle-locked-${puz.puzzle_id}`"
        >
          {{ t('puzzleLockedNotice') }}
        </div>
        <div
          v-else-if="feedbackById[puz.puzzle_id] === 'error'"
          class="text-[11px] text-[var(--danger)]"
          :data-testid="`puzzle-error-${puz.puzzle_id}`"
        >
          {{ t('puzzleErrorNotice') }}
        </div>
      </div>
    </div>

    <DfModal v-model:open="epilogueOpen" :title="t('personalEpilogueModalTitle')" size="md">
      <div v-if="epilogueData" class="space-y-3 text-xs" data-testid="personal-epilogue-modal">
        <div class="font-semibold text-[var(--text-primary)]">{{ epilogueData.character_name }}</div>
        <div class="text-[var(--text-secondary)]">
          {{ t('personalEpilogueStats', { evidence: epilogueData.discovered_evidence.length, puzzles: epilogueData.solved_puzzles.length }) }}
        </div>
        <ul v-if="epilogueData.discovered_evidence.length" class="space-y-1.5">
          <li
            v-for="ev in epilogueData.discovered_evidence"
            :key="ev.item_id"
            class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2"
          >
            <div class="font-medium text-[var(--text-primary)]">{{ ev.title }}</div>
            <div v-for="f in ev.facets" :key="f.facet_id" class="text-[11px] text-[var(--text-secondary)]">
              {{ f.label }}: {{ f.text }}
            </div>
          </li>
        </ul>
      </div>
    </DfModal>
  </section>
</template>
