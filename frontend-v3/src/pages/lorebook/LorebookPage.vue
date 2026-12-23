<script setup lang="ts">
import { ref } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import {
  Copy,
  Download,
  Edit3,
  FlaskConical,
  FolderInput,
  History,
  Link2,
  Lock,
  MoreHorizontal,
  Plus,
  RefreshCw,
  Search,
  Settings2,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfLoadingState from '@/components/ui/DfLoadingState.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfPageShell from '@/components/ui/DfPageShell.vue'
import DfPopover from '@/components/ui/DfPopover.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { LORE_CANONICAL_TYPES, useLorebookWorkspace } from '@/composables'
import { useAppLocale } from '@/lib/i18n'
import { loreTypeLabel } from '@/lib/ruleDisplay'
import LorebookBindingsModal from './LorebookBindingsModal.vue'
import LorebookEditorPane from './LorebookEditorPane.vue'
import LorebookImportModal from './LorebookImportModal.vue'
import { useLorebookPageGuide } from './useLorebookPageGuide'
import LorebookPreviewModal from './LorebookPreviewModal.vue'
import LorebookRecoveryDialog from './LorebookRecoveryDialog.vue'

const CANONICAL_TYPES = LORE_CANONICAL_TYPES
const { t } = useAppLocale()
useLorebookPageGuide()
const importBookInput = ref<HTMLInputElement | null>(null)
const loreMoreOpen = ref(false)
const bookMoreOpen = ref(false)

const {
  worlds, books, entries, characters, contentLang, selectedWorldId, selectedBookId, selectedEntryId,
  search, typeFilter, statusFilter, visibilityFilter, triggerFilter, selectedEntryIds,
  loading, loaded, loadError, saving, editing, showAdvanced, entryDirty,
  worldModalOpen, worldDraft, createBookOpen, newBookName,
  bookSettingsOpen, bookSettingsDraft, bindingsOpen, bindingsLoading, bookBindings,
  recoveryOpen, batchMoveOpen, batchMoveTarget,
  aiGenOpen, aiGenPrompt, aiGenCount, aiGenBusy,
  previewOpen, importPreviewOpen, importFile, importPreviewData,
  activeGameKey, games,
  visibleWorlds, currentWorld, currentWorldReadOnly, enabledBooksCount, typeCounts,
  currentBook, otherBooks, selectedEntry, filteredEntries, allFilteredSelected,
  confirmDiscardUnsaved, loadWorldsAndBooks, selectEntry, selectWorldSafe, selectBookSafe,
  startNew, startEdit, cancelEdit, saveEntry, removeEntry, moveSelectedEntry,
  toggleEntrySelect, toggleSelectAllFiltered, runBatch, runBatchMove,
  openWorldModal, saveWorld, cloneCurrentWorld, deleteCurrentWorld,
  openBookSettings, saveBookSettings, openBindings, addBookBinding, removeBookBinding,
  createBook, deleteCurrentBook, exportCurrentBook, handleImportBookSelect, confirmImportBook,
  runAiGenerateLore,
} = useLorebookWorkspace()

onBeforeRouteLeave(() => confirmDiscardUnsaved())
onBeforeRouteUpdate((to, from) => (to.query.world !== from.query.world ? confirmDiscardUnsaved() : true))

async function onWorldSelectChange(event: Event) {
  const select = event.target as HTMLSelectElement
  await selectWorldSafe(select.value)
  select.value = selectedWorldId.value
}

async function onBookSelectChange(event: Event) {
  const select = event.target as HTMLSelectElement
  await selectBookSafe(select.value)
  select.value = selectedBookId.value
}

function runLoreMore(action: () => void | Promise<void>): void {
  loreMoreOpen.value = false
  void action()
}

function runBookMore(action: () => void | Promise<void>): void {
  bookMoreOpen.value = false
  void action()
}
</script>

<template>
  <DfPageShell eyebrow="WORLD LOREBOOK" :title="t('lorebook')" :subtitle="t('lorebookSubtitle')">
    <input ref="importBookInput" type="file" accept=".json,application/json" class="hidden" @change="handleImportBookSelect" />
    <template #actions>
      <div data-guide-target="lore-actions" class="flex flex-wrap items-center gap-2.5">
        <DfButton size="sm" variant="accent-soft" :disabled="!selectedWorldId" @click="aiGenOpen = true">
          <Sparkles class="h-4 w-4" />
          <span>{{ t('loreAiGenerate') }}</span>
        </DfButton>
        <DfButton size="sm" variant="outline" :disabled="!selectedWorldId && !selectedBookId" @click="previewOpen = true">
          <FlaskConical class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('activationPreview') }}</span>
        </DfButton>
        <DfButton size="sm" variant="primary" :disabled="!selectedBookId" @click="startNew">
          <Plus class="h-4 w-4" />
          <span>{{ t('addLoreEntry') }}</span>
        </DfButton>
        <DfPopover v-model:open="loreMoreOpen" align="end" width="w-44">
          <template #trigger>
            <DfButton size="sm" variant="outline" :aria-label="t('moreActions')">
              <MoreHorizontal class="h-4 w-4" />
              <span>{{ t('moreActions') }}</span>
            </DfButton>
          </template>
          <div class="space-y-0.5">
            <button
              type="button"
              class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer"
              @click="runLoreMore(() => { recoveryOpen = true })"
            >
              <History class="h-3.5 w-3.5" /><span>{{ t('loreRecoveryAction') }}</span>
            </button>
            <div class="my-1 border-t border-[var(--border-subtle)]" />
            <button
              type="button"
              :disabled="loading"
              class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-45 disabled:pointer-events-none cursor-pointer"
              @click="runLoreMore(loadWorldsAndBooks)"
            >
              <RefreshCw class="h-3.5 w-3.5" /><span>{{ t('refresh') }}</span>
            </button>
          </div>
        </DfPopover>
      </div>
    </template>

    <!-- Built-in Read-Only World Clone Prompt Banner -->
    <div
      v-if="currentWorldReadOnly"
      class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--warning)]/35 bg-[var(--warning-soft)] px-3.5 py-2.5 text-xs"
    >
      <div class="flex items-center gap-2 text-[var(--text-primary)]">
        <Lock class="h-4 w-4 text-[var(--warning)] shrink-0" />
        <span>{{ t('loreReadonlyWorldBanner') }}</span>
      </div>
      <DfButton size="xs" variant="primary" :loading="saving" @click="cloneCurrentWorld">
        <Copy class="h-3.5 w-3.5" />
        <span>{{ t('loreCloneToEdit') }}</span>
      </DfButton>
    </div>

    <!-- World & Book Context Bar -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[var(--border-subtle)] text-xs">
        <span class="font-medium text-[var(--accent-strong)]">
          {{ t('loreBooksActiveCount', { active: enabledBooksCount, total: books.length }) }} · {{ t('loreEntriesCount', { count: entries.length }) }}
        </span>
        <div class="inline-flex items-center gap-2">
          <span class="text-[var(--text-muted)]">{{ t('contentLanguageFilter') }}</span>
          <select v-model="contentLang" class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-primary)]">
            <option value="zh">简体中文</option>
            <option value="en">English</option>
            <option value="all">{{ t('all') }}</option>
          </select>
        </div>
      </div>

      <div data-guide-target="lore-context" class="grid grid-cols-1 md:grid-cols-3 gap-3">
        <div class="space-y-1">
          <div class="flex items-center justify-between">
            <label class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('worldsTitle') }}</label>
            <div class="flex items-center gap-1">
              <button type="button" class="text-[11px] text-[var(--accent-strong)] hover:underline cursor-pointer" @click="openWorldModal(false)"><Plus class="h-3 w-3 inline" /></button>
              <button type="button" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" @click="openWorldModal(true)"><Edit3 class="h-3 w-3 inline" /></button>
              <button type="button" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" @click="cloneCurrentWorld"><Copy class="h-3 w-3 inline" /></button>
              <button v-if="!currentWorldReadOnly" type="button" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="deleteCurrentWorld"><Trash2 class="h-3 w-3 inline" /></button>
            </div>
          </div>
          <select :value="selectedWorldId" class="h-[34px] w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[13px] text-[var(--text-primary)]" @change="onWorldSelectChange">
            <option v-for="w in (visibleWorlds.length ? visibleWorlds : worlds)" :key="w.id || w.world_id" :value="w.id || w.world_id">{{ w.name || w.world_name || w.id }}</option>
          </select>
        </div>

        <div class="space-y-1">
          <div class="flex items-center justify-between">
            <label class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('lorebook') }}</label>
            <div class="flex items-center gap-1.5">
              <button type="button" :disabled="!selectedBookId" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer" @click="openBookSettings"><Settings2 class="h-3 w-3 inline" /></button>
              <button type="button" :disabled="!selectedBookId" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer" @click="openBindings"><Link2 class="h-3 w-3 inline" /></button>
              <button type="button" :disabled="!selectedBookId" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" :title="t('delete')" @click="deleteCurrentBook"><Trash2 class="h-3 w-3 inline" /></button>
              <DfPopover v-model:open="bookMoreOpen" align="end" width="w-44">
                <template #trigger>
                  <button type="button" class="text-[11px] text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" :aria-label="t('moreActions')" :title="t('moreActions')">
                    <MoreHorizontal class="h-3.5 w-3.5 inline" />
                  </button>
                </template>
                <div class="space-y-0.5">
                  <button
                    type="button"
                    class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer"
                    @click="runBookMore(() => { createBookOpen = true })"
                  >
                    <Plus class="h-3.5 w-3.5" /><span>{{ t('createLorebook') }}</span>
                  </button>
                  <button
                    type="button"
                    class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer"
                    @click="runBookMore(() => { importBookInput?.click() })"
                  >
                    <Upload class="h-3.5 w-3.5" /><span>{{ t('import') }}</span>
                  </button>
                  <button
                    type="button"
                    :disabled="!selectedBookId"
                    class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-45 disabled:pointer-events-none cursor-pointer"
                    @click="runBookMore(exportCurrentBook)"
                  >
                    <Download class="h-3.5 w-3.5" /><span>{{ t('export') }}</span>
                  </button>
                </div>
              </DfPopover>
            </div>
          </div>
          <select :value="selectedBookId" class="h-[34px] w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[13px] text-[var(--text-primary)]" @change="onBookSelectChange">
            <option v-for="b in books" :key="b.id" :value="b.id">{{ b.name }}</option>
          </select>
        </div>

        <div class="space-y-1">
          <label class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('search') }}</label>
          <div class="relative">
            <Search class="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
            <input v-model="search" type="search" :placeholder="t('loreEntrySearchPlaceholder')" class="h-[34px] w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] pl-8 pr-3 text-[13px] text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]" />
          </div>
        </div>
      </div>

      <!-- Type Tabs + Status/Visibility/Trigger Filters -->
      <div data-guide-target="lore-filters" class="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[var(--border-subtle)]">
        <div class="flex items-center gap-1 overflow-x-auto pb-0.5">
          <button
            v-for="tp in (['all', ...CANONICAL_TYPES] as const)"
            :key="tp"
            type="button"
            class="h-7 px-2.5 rounded-lg text-[11px] font-medium cursor-pointer shrink-0 inline-flex items-center gap-1"
            :class="typeFilter === tp ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
            @click="typeFilter = tp"
          >
            <span>{{ loreTypeLabel(tp, t) }}</span>
            <span v-if="typeCounts[tp]" class="text-[10px] opacity-75 tabular-nums">{{ typeCounts[tp] }}</span>
          </button>
        </div>
        <div class="flex flex-wrap items-center gap-1.5 text-xs">
          <select v-model="statusFilter" class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-[11px]">
            <option value="all">{{ t('all') }}</option>
            <option value="enabled">{{ t('statusEnabled') }}</option>
            <option value="disabled">{{ t('statusDisabled') }}</option>
          </select>
          <select v-model="visibilityFilter" class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-[11px]">
            <option value="all">{{ t('visibilityAll') }}</option>
            <option value="public">{{ t('visibilityPublic') }}</option>
            <option value="gm">{{ t('visibilityGm') }}</option>
            <option value="characters">{{ t('visibilityCharacters') }}</option>
          </select>
          <select v-model="triggerFilter" class="h-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-[11px]">
            <option value="all">{{ t('triggerAll') }}</option>
            <option value="keyword">{{ t('triggerKeyword') }}</option>
            <option value="always">{{ t('triggerAlways') }}</option>
            <option value="hybrid">{{ t('triggerHybrid') }}</option>
            <option value="semantic">{{ t('triggerSemantic') }}</option>
          </select>
        </div>
      </div>

      <!-- Select-All & Batch Actions Bar -->
      <div v-if="filteredEntries.length" class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[var(--bg-surface-2)]/60 border border-[var(--border-subtle)] px-3 py-1.5 text-xs">
        <label class="inline-flex items-center gap-2 cursor-pointer text-[var(--text-secondary)]">
          <input type="checkbox" :checked="allFilteredSelected" class="accent-[var(--accent)]" @change="toggleSelectAllFiltered" />
          <span>{{ t('loreSelectAll') }}</span>
          <span v-if="selectedEntryIds.length" class="font-semibold text-[var(--accent-strong)]">({{ selectedEntryIds.length }})</span>
        </label>
        <div v-if="selectedEntryIds.length" class="flex flex-wrap gap-1.5">
          <DfButton size="xs" variant="outline" :disabled="saving" @click="runBatch('enable')">{{ t('batchEnable') }}</DfButton>
          <DfButton size="xs" variant="outline" :disabled="saving" @click="runBatch('disable')">{{ t('batchDisable') }}</DfButton>
          <DfButton size="xs" variant="outline" :disabled="saving" @click="runBatch('public')">{{ t('batchPublic') }}</DfButton>
          <DfButton size="xs" variant="outline" :disabled="saving" @click="runBatch('secret')">{{ t('batchSecret') }}</DfButton>
          <DfButton size="xs" variant="outline" :disabled="saving || !otherBooks.length" @click="batchMoveOpen = true">
            <FolderInput class="h-3.5 w-3.5" />
            <span>{{ t('loreBatchMove') }}</span>
          </DfButton>
          <DfButton size="xs" variant="danger" :disabled="saving" @click="runBatch('delete')">{{ t('delete') }}</DfButton>
        </div>
      </div>
    </div>

    <!-- Master-Detail Workbench -->
    <DfLoadingState :loading="loading" :loaded="loaded" :error="loadError" variant="split" @retry="loadWorldsAndBooks">
      <div class="grid grid-cols-1 lg:grid-cols-[minmax(0,1.15fr)_minmax(360px,1fr)] gap-4 items-start">
        <div data-guide-target="lore-entries" class="space-y-2">
          <p v-if="!filteredEntries.length" class="rounded-xl border border-dashed border-[var(--border-default)] bg-[var(--bg-surface-1)] py-14 text-center text-xs text-[var(--text-muted)]">
            {{ t('noLoreEntries') }}
          </p>
          <article
            v-for="e in filteredEntries"
            :key="e.id || e.name"
            class="rounded-xl border p-3.5 cursor-pointer transition-colors"
            :class="selectedEntryId === e.id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/45' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--border-default)]'"
            @click="selectEntry(e.id || '')"
          >
            <div class="flex items-start gap-2.5">
              <input type="checkbox" :checked="Boolean(e.id && selectedEntryIds.includes(e.id))" class="mt-1 accent-[var(--accent)]" @click.stop="toggleEntrySelect(e.id)" />
              <div class="min-w-0 flex-1">
                <div class="flex items-center gap-1.5 flex-wrap">
                  <strong class="text-[13.5px] font-semibold text-[var(--text-primary)]" :class="e.enabled === false ? 'line-through opacity-55' : ''">{{ e.name }}</strong>
                  <span v-if="e.type" class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-muted)]">{{ loreTypeLabel(e.type, t) }}</span>
                  <span
                    class="text-[10px] px-1.5 py-0.5 rounded"
                    :class="(e as Record<string, unknown>).visibility === 'gm' ? 'bg-[var(--warning-soft)] text-[var(--warning)]' : 'bg-[var(--accent-soft)]/50 text-[var(--accent-strong)]'"
                  >
                    {{ (e as Record<string, unknown>).visibility === 'gm' ? t('visibilityGm') : t('visibilityPublic') }}
                  </span>
                </div>
                <p class="text-xs text-[var(--text-secondary)] line-clamp-2 mt-1 leading-relaxed">{{ e.content }}</p>
              </div>
              <div class="flex gap-1 shrink-0" @click.stop>
                <DfButton size="xs" variant="ghost" @click="startEdit(e)"><Edit3 class="h-3.5 w-3.5" /></DfButton>
                <DfButton size="xs" variant="ghost" @click="removeEntry(e)"><Trash2 class="h-3.5 w-3.5 text-[var(--danger)]" /></DfButton>
              </div>
            </div>
          </article>
        </div>

        <LorebookEditorPane
          v-model:editing="editing"
          v-model:show-advanced="showAdvanced"
          :canonical-types="CANONICAL_TYPES"
          :selected-entry="selectedEntry"
          :books="books"
          :selected-book-id="selectedBookId"
          :saving="saving"
          :dirty="entryDirty"
          @start-edit="startEdit"
          @save-entry="saveEntry"
          @cancel-edit="cancelEdit"
          @move-entry="moveSelectedEntry"
        />
      </div>
    </DfLoadingState>

    <!-- Modals -->
    <DfModal :open="worldModalOpen" :title="t('worldsTitle')" width="max-w-md" @close="worldModalOpen = false">
      <div class="space-y-3">
        <div class="space-y-1"><label class="text-xs">{{ t('name') }}</label><DfInput v-model="worldDraft.name" /></div>
        <div class="space-y-1"><label class="text-xs">{{ t('content') }}</label><textarea v-model="worldDraft.description" rows="4" class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 text-xs" /></div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="worldModalOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" @click="saveWorld">{{ t('saveAction') }}</DfButton>
      </template>
    </DfModal>

    <DfModal :open="createBookOpen" :title="t('createLorebook')" width="max-w-sm" @close="createBookOpen = false">
      <div class="space-y-2"><label class="text-xs font-semibold">{{ t('name') }}</label><DfInput v-model="newBookName" /></div>
      <template #footer>
        <DfButton variant="ghost" @click="createBookOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" :disabled="!newBookName.trim()" @click="createBook">{{ t('create') }}</DfButton>
      </template>
    </DfModal>

    <DfModal :open="bookSettingsOpen" :title="t('settings')" width="max-w-md" @close="bookSettingsOpen = false">
      <div class="space-y-3 text-xs">
        <div class="space-y-1"><label>{{ t('name') }}</label><DfInput v-model="bookSettingsDraft.name" /></div>
        <div class="flex items-center justify-between"><span>{{ t('statusEnabled') }}</span><DfSwitch v-model="bookSettingsDraft.enabled" /></div>
        <div class="flex items-center justify-between"><span>{{ t('loreRecursiveScanning') }}</span><DfSwitch v-model="bookSettingsDraft.recursive_scanning" /></div>
        <div class="grid grid-cols-2 gap-3">
          <div><label>{{ t('loreFieldScanDepth') }}</label><input v-model.number="bookSettingsDraft.scan_depth" type="number" class="h-8 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 font-mono" /></div>
          <div><label>{{ t('loreTokenBudget') }}</label><input v-model.number="bookSettingsDraft.token_budget" type="number" class="h-8 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 font-mono" /></div>
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="bookSettingsOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" @click="saveBookSettings">{{ t('saveAction') }}</DfButton>
      </template>
    </DfModal>

    <DfModal :open="batchMoveOpen" :title="t('loreBatchMove')" width="max-w-sm" @close="batchMoveOpen = false">
      <div class="space-y-3 text-xs">
        <p class="text-[var(--text-secondary)]">{{ t('loreBatchMoveHint', { count: selectedEntryIds.length }) }}</p>
        <select v-model="batchMoveTarget" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 text-xs">
          <option value="">—</option>
          <option v-for="b in otherBooks" :key="b.id" :value="b.id">{{ b.name }}</option>
        </select>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="batchMoveOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="saving" :disabled="!batchMoveTarget" @click="runBatchMove">{{ t('loreBatchMove') }}</DfButton>
      </template>
    </DfModal>

    <DfModal :open="aiGenOpen" :title="t('loreAiGenerate')" width="max-w-md" @close="aiGenOpen = false">
      <div class="space-y-3 text-xs">
        <textarea v-model="aiGenPrompt" rows="4" :placeholder="t('openingPromptPlaceholder')" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 outline-none" />
        <div class="flex items-center gap-2">
          <span>{{ t('loreGenerateCount') }}</span>
          <input v-model.number="aiGenCount" type="number" min="1" max="10" class="h-8 w-20 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 font-mono" />
        </div>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="aiGenOpen = false">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="aiGenBusy" :disabled="!aiGenPrompt.trim()" @click="runAiGenerateLore">
          <Sparkles class="h-3.5 w-3.5" />
          <span>{{ t('loreAiGenerate') }}</span>
        </DfButton>
      </template>
    </DfModal>

    <LorebookBindingsModal
      :open="bindingsOpen"
      :book-name="currentBook?.name"
      :bindings="bookBindings"
      :loading="bindingsLoading"
      :busy="saving"
      :worlds="worlds"
      :games="games"
      :characters="characters"
      :selected-world-id="selectedWorldId"
      :active-game-key="activeGameKey"
      @close="bindingsOpen = false"
      @add="addBookBinding"
      @remove="removeBookBinding"
    />

    <LorebookPreviewModal
      :open="previewOpen"
      :world-id="selectedWorldId"
      :book-id="selectedBookId"
      :game-key="activeGameKey"
      :entries="entries"
      :characters="characters"
      @close="previewOpen = false"
    />

    <LorebookImportModal
      :open="importPreviewOpen"
      :busy="saving"
      :file-name="importFile?.name"
      :preview="importPreviewData"
      :books="books"
      :characters="characters"
      :world-id="selectedWorldId"
      :world-name="String(currentWorld?.name || currentWorld?.world_name || '')"
      :game-key="activeGameKey"
      @close="importPreviewOpen = false"
      @confirm="confirmImportBook"
    />

    <LorebookRecoveryDialog
      :open="recoveryOpen"
      @close="recoveryOpen = false"
      @changed="loadWorldsAndBooks"
    />
  </DfPageShell>
</template>
