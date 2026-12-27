<script setup lang="ts">
import {
  ArrowRight, BookOpen, CheckCircle2, Circle, Cpu, GitBranch,
  Image, Layers, Package, Play, Plus, Scale, ShieldCheck, Sparkles, Upload, Users,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type {
  DetectedModuleKind,
  ProjectBlueprintSummary,
  ReadinessCheckItem,
  StudioViewKind,
} from '@/features/creator/blueprintNav'
import type { AddableModuleKind } from '@/features/creator/moduleAdders'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  blueprint: ProjectBlueprintSummary
  busy?: boolean
}>()

const emit = defineEmits<{
  navigate: [view: StudioViewKind, path?: string]
  'ask-ai': [prompt: string, operation: 'fill_manifest' | 'edit' | 'validate_fix']
  'quick-add': [kind: AddableModuleKind]
  'open-add-modal': []
  validate: []
  playtest: []
  publish: []
}>()

const { t } = useAppLocale()

function moduleBadgeLabel(kind: DetectedModuleKind): string {
  const map: Record<DetectedModuleKind, string> = {
    manuscript: 'creatorScaffoldManuscript',
    adventure: 'creatorScaffoldAdventure',
    world: 'creatorModuleWorld',
    lorebook: 'lorebook',
    rule: 'creatorScaffoldRule',
    entities: 'creatorModuleEntities',
    assets: 'creatorNavAssetsGallery',
    toolkit: 'creatorScaffoldToolkit',
    gameplay: 'creatorScaffoldGameplay',
    theme: 'theme',
  }
  return t(map[kind])
}

function handleCheckJump(item: ReadinessCheckItem) {
  if (item.id === 'validated') {
    emit('validate')
    return
  }
  if (item.id === 'playtested') {
    emit('playtest')
    return
  }
  if (item.targetView === 'overview' && !item.targetPath) {
    emit('open-add-modal')
    return
  }
  emit('navigate', item.targetView, item.targetPath)
}

const quickCards: Array<{ kind: AddableModuleKind; icon: unknown; titleKey: string; descKey: string }> = [
  { kind: 'chapter', icon: BookOpen, titleKey: 'creatorQuickAddChapter', descKey: 'creatorQuickAddChapterDesc' },
  { kind: 'npc', icon: Users, titleKey: 'creatorQuickAddNpc', descKey: 'creatorQuickAddNpcDesc' },
  { kind: 'lorebook', icon: Layers, titleKey: 'creatorQuickAddLorebook', descKey: 'creatorQuickAddLorebookDesc' },
  { kind: 'rule', icon: Scale, titleKey: 'creatorQuickAddRule', descKey: 'creatorQuickAddRuleDesc' },
]
</script>

<template>
  <div class="df-studio-dashboard space-y-4 text-xs" data-testid="creator-overview-dashboard">
    <!-- Hero Summary Card -->
    <section class="rounded-2xl border border-[var(--border-subtle)] bg-gradient-to-br from-[var(--bg-surface-2)]/85 to-[var(--bg-surface-1)] p-5 space-y-4">
      <div class="flex flex-wrap items-start justify-between gap-3">
        <div class="space-y-1 min-w-0 flex-1">
          <div class="flex flex-wrap items-center gap-2">
            <h2 class="df-display text-lg font-bold text-[var(--text-primary)] truncate">
              {{ blueprint.name || blueprint.id || t('creatorStudio') }}
            </h2>
            <span class="px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[10.5px] font-mono font-semibold text-[var(--accent-strong)]">
              v{{ blueprint.version }}
            </span>
          </div>
          <p class="text-[var(--text-secondary)] leading-relaxed">
            {{ blueprint.description || t('creatorOverviewNoDescHint') }}
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-2 shrink-0">
          <DfButton size="sm" variant="primary" :disabled="busy" @click="emit('playtest')">
            <Play class="h-3.5 w-3.5" />
            <span>{{ t('creatorPlaytest') }}</span>
          </DfButton>
          <DfButton size="sm" variant="outline" :disabled="busy" @click="emit('validate')">
            <ShieldCheck class="h-3.5 w-3.5 text-[var(--success)]" />
            <span>{{ t('creatorValidate') }}</span>
          </DfButton>
          <DfButton size="sm" variant="accent-soft" :disabled="busy" @click="emit('publish')">
            <Upload class="h-3.5 w-3.5" />
            <span>{{ t('creatorPublishPackage') }}</span>
          </DfButton>
        </div>
      </div>

      <!-- Detected Module Composition Badges -->
      <div class="flex flex-wrap items-center gap-1.5 pt-2 border-t border-[var(--border-subtle)]">
        <span class="text-[11px] text-[var(--text-muted)] mr-1">{{ t('creatorOverviewContains') }}:</span>
        <span
          v-for="mod in blueprint.suite.detectedModules"
          :key="mod"
          class="px-2 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] font-medium text-[var(--text-primary)]"
        >
          {{ moduleBadgeLabel(mod) }}
        </span>
        <button
          type="button"
          class="px-2 py-0.5 rounded-md border border-dashed border-[var(--accent-border)] text-[11px] font-medium text-[var(--accent-strong)] hover:bg-[var(--accent-soft)] cursor-pointer inline-flex items-center gap-1"
          @click="emit('open-add-modal')"
        >
          <Plus class="h-3 w-3" />
          <span>{{ t('creatorAddModuleShort') }}</span>
        </button>
      </div>

      <!-- Stats Strip (container-responsive so narrow 3-pane layouts stay crisp) -->
      <div class="df-studio-stats-grid grid gap-2">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 px-3 py-2">
          <div class="text-[10.5px] text-[var(--text-muted)]">{{ t('creatorStatScenes') }}</div>
          <div class="df-display text-base font-bold text-[var(--text-primary)]">{{ blueprint.stats.scenes }}</div>
        </div>
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 px-3 py-2">
          <div class="text-[10.5px] text-[var(--text-muted)]">{{ t('creatorStatChapters') }}</div>
          <div class="df-display text-base font-bold text-[var(--text-primary)]">{{ blueprint.stats.chapters }}</div>
        </div>
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 px-3 py-2">
          <div class="text-[10.5px] text-[var(--text-muted)]">NPC</div>
          <div class="df-display text-base font-bold text-[var(--text-primary)]">{{ blueprint.stats.npcs }}</div>
        </div>
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 px-3 py-2">
          <div class="text-[10.5px] text-[var(--text-muted)]">{{ t('lorebook') }}</div>
          <div class="df-display text-base font-bold text-[var(--text-primary)]">{{ blueprint.stats.lorebooks }}</div>
        </div>
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 px-3 py-2">
          <div class="text-[10.5px] text-[var(--text-muted)]">{{ t('creatorNavRules') }}</div>
          <div class="df-display text-base font-bold text-[var(--text-primary)]">{{ blueprint.stats.rules }}</div>
        </div>
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/80 px-3 py-2">
          <div class="text-[10.5px] text-[var(--text-muted)]">{{ t('creatorNavAssetsGallery') }}</div>
          <div class="df-display text-base font-bold text-[var(--text-primary)]">{{ blueprint.stats.assets }}</div>
        </div>
      </div>
    </section>

    <!-- Container-Responsive Main Grid: stacks cleanly when AI pane is open, splits side-by-side when wide -->
    <div class="df-studio-main-grid grid gap-4 items-start">
      <!-- 5-Step Readiness Checklist -->
      <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 p-4 space-y-3 min-w-0">
        <div class="flex items-center justify-between gap-2">
          <div class="min-w-0">
            <h3 class="font-semibold text-[var(--text-primary)]">{{ t('creatorReadinessTitle') }}</h3>
            <p class="text-[11px] text-[var(--text-muted)]">{{ t('creatorReadinessSubtitle') }}</p>
          </div>
          <span class="px-2.5 py-1 rounded-full bg-[var(--accent-soft)] text-[11px] font-bold text-[var(--accent-strong)] shrink-0">
            {{ blueprint.readinessDoneCount }}/{{ blueprint.readiness.length }}
          </span>
        </div>

        <ul class="space-y-2">
          <li
            v-for="item in blueprint.readiness"
            :key="item.id"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/90 px-3.5 py-3 flex flex-wrap items-center justify-between gap-2.5"
          >
            <div class="flex items-start gap-2.5 min-w-[200px] flex-1">
              <CheckCircle2 v-if="item.done" class="h-4 w-4 text-[var(--success)] shrink-0 mt-0.5" />
              <Circle v-else class="h-4 w-4 text-[var(--text-muted)] shrink-0 mt-0.5" />
              <div class="min-w-0 space-y-0.5">
                <div class="font-medium text-[var(--text-primary)] leading-snug" :class="item.done ? 'line-through opacity-75' : ''">
                  {{ t(item.labelKey) }}
                </div>
                <p class="text-[11px] text-[var(--text-muted)] leading-snug">{{ t(item.hintKey) }}</p>
              </div>
            </div>
            <div class="flex items-center gap-1.5 shrink-0 ml-auto">
              <DfButton
                v-if="!item.done && item.aiPromptKey"
                size="xs"
                variant="accent-soft"
                @click="emit('ask-ai', t(item.aiPromptKey), item.id === 'meta' ? 'fill_manifest' : item.id === 'validated' ? 'validate_fix' : 'edit')"
              >
                <Sparkles class="h-3 w-3" />
                <span>{{ t('creatorAskAiFill') }}</span>
              </DfButton>
              <DfButton size="xs" variant="outline" @click="handleCheckJump(item)">
                <span>{{ t('creatorGoEdit') }}</span>
                <ArrowRight class="h-3 w-3" />
              </DfButton>
            </div>
          </li>
        </ul>
      </section>

      <!-- Packaging & Store Delivery Analysis -->
      <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/40 p-4 space-y-3 flex flex-col justify-between min-w-0">
        <div class="space-y-3">
          <div class="flex items-center gap-2">
            <Package class="h-4 w-4 text-[var(--accent-strong)] shrink-0" />
            <h3 class="font-semibold text-[var(--text-primary)]">{{ t('creatorSuiteTitle') }}</h3>
          </div>

          <div
            class="rounded-xl border p-3 space-y-1.5"
            :class="blueprint.suite.mode === 'composite_suite'
              ? 'border-[color-mix(in_srgb,var(--warning)_45%,transparent)] bg-[var(--warning-soft)]/50'
              : 'border-[var(--accent-border)] bg-[var(--accent-soft)]/30'"
          >
            <div class="font-semibold text-[var(--text-primary)] flex items-center gap-1.5">
              <Cpu v-if="blueprint.suite.hasExecutableCode" class="h-3.5 w-3.5 text-[var(--warning)]" />
              <ShieldCheck v-else class="h-3.5 w-3.5 text-[var(--success)]" />
              <span>
                {{ blueprint.suite.mode === 'composite_suite'
                  ? t('creatorSuiteCompositeTitle')
                  : blueprint.suite.mode === 'single_runtime_plugin'
                    ? t('creatorSuiteRuntimeTitle')
                    : t('creatorSuiteSinglePackTitle') }}
              </span>
            </div>
            <p class="text-[11px] text-[var(--text-secondary)] leading-relaxed">
              {{ blueprint.suite.mode === 'composite_suite'
                ? t('creatorSuiteCompositeDesc')
                : blueprint.suite.mode === 'single_runtime_plugin'
                  ? t('creatorSuiteRuntimeDesc')
                  : t('creatorSuiteSinglePackDesc') }}
            </p>
          </div>

          <div v-if="blueprint.suite.companionPackages.length" class="space-y-1.5">
            <div class="text-[11px] font-medium text-[var(--text-muted)]">{{ t('creatorSuiteAutoDeps') }}</div>
            <div
              v-for="comp in blueprint.suite.companionPackages"
              :key="comp.suffix"
              class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-2 text-[11px] flex items-center justify-between gap-2"
            >
              <span class="font-mono text-[var(--text-primary)]">{{ blueprint.id || 'my-pack' }}{{ comp.suffix }}</span>
              <span class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[10px] text-[var(--text-muted)]">{{ comp.pluginType }}</span>
            </div>
          </div>
        </div>

        <!-- Quick Add Modules -->
        <div class="space-y-2 pt-3 border-t border-[var(--border-subtle)]">
          <div class="flex items-center justify-between">
            <span class="font-medium text-[var(--text-secondary)]">{{ t('creatorQuickAddTitle') }}</span>
            <button
              type="button"
              class="text-[11px] text-[var(--accent-strong)] hover:underline cursor-pointer"
              @click="emit('open-add-modal')"
            >
              {{ t('creatorAllModulesBtn') }}
            </button>
          </div>
          <div class="grid grid-cols-2 gap-2">
            <button
              v-for="card in quickCards"
              :key="card.kind"
              type="button"
              class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--accent-border)] p-2.5 text-left transition-colors cursor-pointer space-y-0.5"
              @click="emit('quick-add', card.kind)"
            >
              <div class="flex items-center gap-1.5 font-medium text-[var(--text-primary)]">
                <component :is="card.icon" class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
                <span class="truncate">{{ t(card.titleKey) }}</span>
              </div>
              <p class="text-[10.5px] text-[var(--text-muted)] line-clamp-1">{{ t(card.descKey) }}</p>
            </button>
          </div>
          <div class="flex items-center gap-2 pt-1">
            <DfButton size="xs" variant="outline" class="flex-1" @click="emit('navigate', 'assets')">
              <Image class="h-3.5 w-3.5" />
              <span>{{ t('creatorNavAssetsGallery') }}</span>
            </DfButton>
            <DfButton
              v-if="blueprint.stats.scenes > 0"
              size="xs"
              variant="outline"
              class="flex-1"
              @click="emit('navigate', 'scenes')"
            >
              <GitBranch class="h-3.5 w-3.5" />
              <span>{{ t('creatorOpenFlowCanvas') }}</span>
            </DfButton>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.df-studio-dashboard {
  container-type: inline-size;
}
.df-studio-stats-grid {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.df-studio-main-grid {
  grid-template-columns: minmax(0, 1fr);
}
@container (min-width: 520px) {
  .df-studio-stats-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@container (min-width: 780px) {
  .df-studio-stats-grid {
    grid-template-columns: repeat(6, minmax(0, 1fr));
  }
  .df-studio-main-grid {
    grid-template-columns: minmax(0, 7fr) minmax(0, 5fr);
  }
}
</style>
