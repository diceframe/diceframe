<script setup lang="ts">
import {
  ArrowLeft, CheckCircle2, FileCode2, Package, PanelRightOpen,
  Play, RefreshCw, RotateCcw, Upload, Wrench,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

export type StudioToolbarAction = 'compile' | 'validate' | 'build' | 'install' | 'playtest' | 'undo' | 'submission'

defineProps<{
  projectName: string
  readinessDone: number
  readinessTotal: number
  runningAction: string
  loading: boolean
  aiOpen: boolean
}>()

const emit = defineEmits<{
  back: []
  action: [action: StudioToolbarAction]
  refresh: []
  'open-ai': []
}>()

const { t } = useAppLocale()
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
      <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'compile'" @click="emit('action', 'compile')"><Wrench class="h-3.5 w-3.5" /><span>{{ t('compileProject') }}</span></DfButton>
      <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'validate'" @click="emit('action', 'validate')"><CheckCircle2 class="h-3.5 w-3.5 text-[var(--success)]" /><span>{{ t('creatorValidate') }}</span></DfButton>
      <DfButton size="xs" variant="accent-soft" :disabled="Boolean(runningAction)" :loading="runningAction === 'playtest'" @click="emit('action', 'playtest')"><Play class="h-3.5 w-3.5" /><span>{{ t('playtestProject') }}</span></DfButton>
      <DfButton size="xs" variant="primary" :disabled="Boolean(runningAction)" :loading="runningAction === 'install'" @click="emit('action', 'install')"><Upload class="h-3.5 w-3.5" /><span>{{ t('installProject') }}</span></DfButton>
      <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'build'" @click="emit('action', 'build')"><Package class="h-3.5 w-3.5" /><span>{{ t('buildProject') }}</span></DfButton>
      <DfButton size="xs" variant="outline" :disabled="Boolean(runningAction)" :loading="runningAction === 'submission'" @click="emit('action', 'submission')"><FileCode2 class="h-3.5 w-3.5" /><span>{{ t('creatorSubmissionBtn') }}</span></DfButton>
      <DfButton size="xs" variant="ghost" :disabled="Boolean(runningAction)" :loading="runningAction === 'undo'" :title="t('undoChange')" @click="emit('action', 'undo')"><RotateCcw class="h-3.5 w-3.5" /></DfButton>
      <DfButton size="xs" variant="ghost" :loading="loading" :title="t('refresh')" @click="emit('refresh')"><RefreshCw class="h-3.5 w-3.5" /></DfButton>
      <DfButton v-if="!aiOpen" size="xs" variant="accent-soft" data-testid="creator-open-ai-btn" @click="emit('open-ai')">
        <PanelRightOpen class="h-3.5 w-3.5" /><span>{{ t('creatorAiTitle') }}</span>
      </DfButton>
    </div>
  </header>
</template>
