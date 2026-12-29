<script setup lang="ts">
import { computed } from 'vue'
import {
  ArrowLeft, CheckCircle2, Eye, FileCode2, Package, PanelRightOpen,
  Play, RotateCcw, Upload, Wrench,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfMoreMenu from '@/components/ui/DfMoreMenu.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
import { useAppLocale } from '@/lib/i18n'

export type StudioToolbarAction = 'compile' | 'validate' | 'build' | 'install' | 'playtest' | 'undo' | 'submission'

const props = defineProps<{
  projectName: string
  readinessDone: number
  readinessTotal: number
  runningAction: string
  aiOpen: boolean
  draftPreviewOpen?: boolean
}>()

const emit = defineEmits<{
  back: []
  action: [action: StudioToolbarAction]
  'open-ai': []
  'toggle-draft-preview': []
}>()

const { t } = useAppLocale()

const mobileOverflowItems = computed<DfMoreMenuItem[]>(() => {
  const disabled = Boolean(props.runningAction)
  return [
    { id: 'compile', label: t('compileProject'), icon: Wrench, disabled, busy: props.runningAction === 'compile', onSelect: () => emit('action', 'compile') },
    { id: 'install', label: t('installProject'), icon: Upload, disabled, busy: props.runningAction === 'install', onSelect: () => emit('action', 'install') },
    { id: 'build', label: t('buildProject'), icon: Package, disabled, busy: props.runningAction === 'build', onSelect: () => emit('action', 'build') },
    { id: 'submission', label: t('creatorSubmissionBtn'), icon: FileCode2, disabled, busy: props.runningAction === 'submission', onSelect: () => emit('action', 'submission') },
    { id: 'undo', label: t('undoChange'), icon: RotateCcw, disabled, busy: props.runningAction === 'undo', dividerBefore: true, onSelect: () => emit('action', 'undo') },
  ]
})
</script>

<template>
  <header data-guide-target="studio-header" class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/95 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2.5">
    <div class="flex items-center gap-2.5 min-w-0">
      <DfButton size="xs" variant="ghost" @click="emit('back')">
        <ArrowLeft class="h-3.5 w-3.5" /><span>{{ t('creatorStudio') }}</span>
      </DfButton>
      <span class="h-4 w-px bg-[var(--border-subtle)]" />
      <div class="flex items-center gap-2 min-w-0">
        <h1 class="df-display text-sm md:text-base font-bold text-[var(--text-primary)] truncate">{{ projectName }}</h1>
        <span class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[10.5px] font-semibold text-[var(--accent-strong)] shrink-0">
          {{ readinessDone }}/{{ readinessTotal }}
        </span>
      </div>
    </div>

    <div class="flex flex-wrap items-center gap-1.5">
      <div class="hidden md:contents">
        <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'compile'" @click="emit('action', 'compile')"><Wrench class="h-3.5 w-3.5" /><span>{{ t('compileProject') }}</span></DfButton>
      </div>
      <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'validate'" @click="emit('action', 'validate')"><CheckCircle2 class="h-3.5 w-3.5 text-[var(--success)]" /><span>{{ t('creatorValidate') }}</span></DfButton>
      <DfButton size="xs" :variant="draftPreviewOpen ? 'accent-soft' : 'outline'" :aria-pressed="Boolean(draftPreviewOpen)" data-testid="creator-toggle-draft-preview-btn" @click="emit('toggle-draft-preview')"><Eye class="h-3.5 w-3.5" /><span>{{ t('creatorDraftPreviewBtn') }}</span></DfButton>
      <DfButton size="xs" variant="accent-soft" :disabled="Boolean(runningAction)" :loading="runningAction === 'playtest'" @click="emit('action', 'playtest')"><Play class="h-3.5 w-3.5" /><span>{{ t('playtestProject') }}</span></DfButton>
      <div class="hidden md:contents">
        <DfButton size="xs" variant="primary" :disabled="Boolean(runningAction)" :loading="runningAction === 'install'" @click="emit('action', 'install')"><Upload class="h-3.5 w-3.5" /><span>{{ t('installProject') }}</span></DfButton>
        <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'build'" @click="emit('action', 'build')"><Package class="h-3.5 w-3.5" /><span>{{ t('buildProject') }}</span></DfButton>
        <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'submission'" @click="emit('action', 'submission')"><FileCode2 class="h-3.5 w-3.5" /><span>{{ t('creatorSubmissionBtn') }}</span></DfButton>
        <DfButton size="xs" variant="ghost" :disabled="Boolean(runningAction)" :loading="runningAction === 'undo'" :title="t('undoChange')" :aria-label="t('undoChange')" @click="emit('action', 'undo')"><RotateCcw class="h-3.5 w-3.5" /></DfButton>
      </div>
      <DfButton size="xs" variant="accent-soft" :class="aiOpen ? 'md:hidden' : ''" data-testid="creator-open-ai-btn" @click="emit('open-ai')">
        <PanelRightOpen class="h-3.5 w-3.5" /><span>{{ t('creatorAiTitle') }}</span>
      </DfButton>
      <div class="md:hidden">
        <DfMoreMenu :items="mobileOverflowItems" size="xs" :busy="Boolean(runningAction)" />
      </div>
    </div>
  </header>
</template>
