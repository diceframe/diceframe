<script setup lang="ts">
import { ref } from 'vue'
import {
  BookOpen, ChevronDown, ChevronRight, Code2, Compass, Cpu, FileCode2,
  FilePlus2, FolderTree, GitBranch, Image, Plus, Scale, Settings2, Trash2, Users,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { BlueprintNavGroup, BlueprintNavItem, StudioViewKind } from '@/features/creator/blueprintNav'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  groups: BlueprintNavGroup[]
  files: Array<{ path: string; content: string }>
  activeView: StudioViewKind
  selectedPath: string
  recentlyUpdated: ReadonlySet<string>
  disabled?: boolean
}>()

const emit = defineEmits<{
  'select-nav': [item: BlueprintNavItem]
  'select-file': [path: string]
  'add-module': []
  'create-file': []
  'delete-file': [path: string]
}>()

const { t } = useAppLocale()
const devTreeOpen = ref(false)

function groupIcon(id: string) {
  if (id === 'overview') return Compass
  if (id === 'story') return GitBranch
  if (id === 'world') return BookOpen
  if (id === 'entities') return Users
  if (id === 'rules') return Scale
  if (id === 'runtime') return Cpu
  return Settings2
}

function itemLabel(item: BlueprintNavItem): string {
  if (item.view === 'overview') return t('creatorNavOverview')
  if (item.view === 'assets') return t('creatorNavAssetsGallery')
  if (item.view === 'toolkit') return t('creatorNavToolkitWorkbench')
  if (item.path === 'plugin.json') return t('creatorNavManifest')
  if (item.path === 'README.md') return t('creatorNavReadme')
  return item.label
}

function isItemActive(item: BlueprintNavItem, activeView: StudioViewKind, selectedPath: string): boolean {
  if (item.view === 'overview') return activeView === 'overview'
  if (item.view === 'assets') return activeView === 'assets'
  if (item.view === 'toolkit') return activeView === 'toolkit'
  return Boolean(item.path && item.path === selectedPath && activeView !== 'overview' && activeView !== 'assets' && activeView !== 'toolkit')
}
</script>

<template>
  <section
    data-guide-target="studio-blueprint"
    class="lg:w-[244px] shrink-0 flex-col min-h-0 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/95 overflow-hidden"
    data-testid="creator-blueprint-rail"
  >
    <div class="shrink-0 px-3 py-2.5 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2 bg-[var(--bg-surface-2)]/40">
      <h3 class="text-xs font-semibold text-[var(--text-primary)] truncate">
        {{ t('creatorBlueprintTitle') }}
      </h3>
      <DfButton size="xs" variant="accent-soft" :disabled="disabled" @click="emit('add-module')">
        <Plus class="h-3.5 w-3.5" />
        <span>{{ t('creatorAddModuleShort') }}</span>
      </DfButton>
    </div>

    <div class="flex-1 min-h-0 overflow-y-auto p-2 space-y-3 max-h-[68dvh] lg:max-h-none">
      <div v-for="group in groups" :key="group.id" class="space-y-1">
        <div class="px-2 flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
          <component :is="groupIcon(group.id)" class="h-3 w-3 shrink-0" />
          <span class="truncate">{{ t(group.labelKey) }}</span>
        </div>
        <div class="space-y-0.5">
          <div
            v-for="item in group.items"
            :key="item.id"
            class="group flex items-center gap-1 rounded-lg pr-1"
            :class="isItemActive(item, activeView, selectedPath)
              ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold'
              : 'text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]'"
          >
            <button
              type="button"
              class="flex-1 min-w-0 flex items-center gap-2 px-2 py-1.5 text-xs text-left truncate cursor-pointer"
              @click="emit('select-nav', item)"
            >
              <Image v-if="item.view === 'assets'" class="h-3.5 w-3.5 shrink-0 opacity-80" />
              <GitBranch v-else-if="item.view === 'scenes'" class="h-3.5 w-3.5 shrink-0 opacity-80" />
              <Scale v-else-if="item.view === 'rule'" class="h-3.5 w-3.5 shrink-0 opacity-80" />
              <Compass v-else-if="item.view === 'overview'" class="h-3.5 w-3.5 shrink-0 opacity-80" />
              <Code2 v-else-if="item.view === 'source'" class="h-3.5 w-3.5 shrink-0 opacity-80" />
              <FileCode2 v-else class="h-3.5 w-3.5 shrink-0 opacity-80" />
              <span class="truncate">{{ itemLabel(item) }}</span>
              <span
                v-if="item.badge"
                class="ml-auto px-1.5 py-0.2 rounded bg-[var(--bg-surface-2)] text-[9.5px] font-mono text-[var(--text-muted)] shrink-0"
              >
                {{ item.badge }}
              </span>
              <span
                v-if="item.path && recentlyUpdated.has(item.path)"
                class="h-2 w-2 rounded-full bg-[var(--success)] shrink-0"
                :title="t('creatorAiUpdatedBadge')"
              />
            </button>
            <button
              v-if="item.path && item.path !== 'plugin.json' && item.view !== 'assets' && item.view !== 'toolkit'"
              type="button"
              class="h-8 w-8 lg:h-6 lg:w-6 rounded grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] opacity-100 lg:opacity-0 lg:group-hover:opacity-100 focus:opacity-100 cursor-pointer shrink-0"
              :title="t('delete')"
              :aria-label="t('delete')"
              @click.stop="emit('delete-file', item.path)"
            >
              <Trash2 class="h-3 w-3" />
            </button>
          </div>
        </div>
      </div>

      <!-- Collapsible Developer File Tree -->
      <div class="pt-2 border-t border-[var(--border-subtle)] space-y-1">
        <div class="flex items-center justify-between gap-1 px-1">
          <button
            type="button"
            class="flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer"
            @click="devTreeOpen = !devTreeOpen"
          >
            <ChevronDown v-if="devTreeOpen" class="h-3.5 w-3.5" />
            <ChevronRight v-else class="h-3.5 w-3.5" />
            <FolderTree class="h-3.5 w-3.5" />
            <span>{{ t('creatorDevFileTree') }} ({{ files.length }})</span>
          </button>
          <button
            type="button"
            class="h-6 w-6 rounded grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer"
            :title="t('creatorAddFileTitle')"
            :disabled="disabled"
            @click="emit('create-file')"
          >
            <FilePlus2 class="h-3.5 w-3.5" />
          </button>
        </div>

        <div v-if="devTreeOpen" class="space-y-0.5 pl-1">
          <button
            v-for="f in files"
            :key="f.path"
            type="button"
            class="w-full flex items-center gap-1.5 px-2 py-1 rounded-md text-[11px] font-mono text-left truncate cursor-pointer"
            :class="selectedPath === f.path && activeView !== 'overview'
              ? 'bg-[var(--bg-active)] text-[var(--accent-strong)]'
              : 'text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]'"
            @click="emit('select-file', f.path)"
          >
            <FileCode2 class="h-3 w-3 shrink-0" />
            <span class="truncate">{{ f.path }}</span>
          </button>
        </div>
      </div>
    </div>
  </section>
</template>
