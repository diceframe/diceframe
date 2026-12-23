<script setup lang="ts">
import { BookOpen, ChevronDown, Edit3 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import type { LoreEntry, LorebookCard } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { loreTypeLabel } from '@/lib/ruleDisplay'

const editing = defineModel<Record<string, unknown> | null>('editing', { default: null })
const showAdvanced = defineModel<boolean>('showAdvanced', { default: false })

defineProps<{
  canonicalTypes: readonly string[]
  selectedEntry: LoreEntry | null
  books: LorebookCard[]
  selectedBookId: string
  saving: boolean
  dirty: boolean
}>()

const emit = defineEmits<{
  'start-edit': [entry: LoreEntry]
  'save-entry': []
  'cancel-edit': []
  'move-entry': [targetBookId: string]
}>()

const { t } = useAppLocale()
</script>

<template>
  <aside data-guide-target="lore-editor" class="lg:sticky lg:top-5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-5 space-y-4">
    <template v-if="editing">
      <div class="flex items-center justify-between pb-3 border-b border-[var(--border-subtle)]">
        <div class="flex items-center gap-2">
          <h3 class="text-sm font-bold text-[var(--text-primary)]">
            {{ editing.id ? t('editLoreEntry') : t('newLoreEntry') }}
          </h3>
          <span
            v-if="dirty"
            class="px-1.5 py-0.5 rounded bg-[var(--warning-soft)] text-[10px] font-semibold text-[var(--warning)]"
          >
            {{ t('loreUnsavedBadge') }}
          </span>
        </div>
        <DfButton size="xs" variant="ghost" @click="emit('cancel-edit')">{{ t('cancel') }}</DfButton>
      </div>

      <div class="space-y-3 text-xs">
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <div class="space-y-1">
            <label class="text-[var(--text-secondary)]">{{ t('name') }}</label>
            <DfInput
              :model-value="String(editing.name || '')"
              @update:model-value="editing.name = String($event ?? '')"
            />
          </div>
          <div class="space-y-1">
            <label class="text-[var(--text-secondary)]">{{ t('loreFieldType') }}</label>
            <select v-model="editing.type" class="h-9 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs">
              <option v-for="tp in canonicalTypes" :key="tp" :value="tp">{{ loreTypeLabel(tp, t) }}</option>
            </select>
          </div>
        </div>

        <div class="grid grid-cols-2 gap-2.5">
          <div class="space-y-1">
            <label class="text-[var(--text-secondary)]">{{ t('loreFieldTrigger') }}</label>
            <select v-model="editing.trigger_mode" class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs">
              <option value="keyword">{{ t('triggerKeyword') }}</option>
              <option value="always">{{ t('triggerAlways') }}</option>
              <option value="hybrid">{{ t('triggerHybrid') }}</option>
              <option value="semantic">{{ t('triggerSemantic') }}</option>
            </select>
          </div>
          <div class="space-y-1">
            <label class="text-[var(--text-secondary)]">{{ t('loreFieldVisibility') }}</label>
            <select v-model="editing.visibility" class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs">
              <option value="public">{{ t('visibilityPublic') }}</option>
              <option value="gm">{{ t('visibilityGm') }}</option>
              <option value="characters">{{ t('visibilityCharacters') }}</option>
            </select>
          </div>
        </div>

        <div v-if="editing.visibility === 'characters'" class="space-y-1">
          <label class="text-[var(--text-secondary)]">{{ t('visibilityCharacters') }}</label>
          <DfInput
            :model-value="String(editing.visible_to || '')"
            :placeholder="t('loreVisibleToPlaceholder')"
            @update:model-value="editing.visible_to = String($event ?? '')"
          />
        </div>

        <div class="space-y-1">
          <label class="text-[var(--text-secondary)]">{{ t('keywords') }}</label>
          <DfInput
            :model-value="String(editing.keywords || '')"
            :placeholder="t('keywordsPlaceholder')"
            @update:model-value="editing.keywords = String($event ?? '')"
          />
        </div>

        <div class="space-y-1">
          <label class="text-[var(--text-secondary)]">{{ t('content') }}</label>
          <textarea
            :value="String(editing.content || '')"
            rows="6"
            class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-[13px] text-[var(--text-primary)] outline-none"
            @input="editing.content = ($event.target as HTMLTextAreaElement).value"
          />
        </div>

        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 overflow-hidden">
          <button
            type="button"
            class="w-full h-8 px-3 flex items-center justify-between text-xs font-semibold text-[var(--text-secondary)] cursor-pointer"
            @click="showAdvanced = !showAdvanced"
          >
            <span>{{ t('loreAdvancedSettings') }}</span>
            <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="showAdvanced ? 'rotate-180' : ''" />
          </button>
          <div v-if="showAdvanced" class="p-3 border-t border-[var(--border-subtle)] space-y-2.5">
            <div class="grid grid-cols-3 gap-2">
              <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldOrder') }}</label><input v-model.number="editing.order" type="number" class="h-7 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono" /></div>
              <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldPriority') }}</label><input v-model.number="editing.priority" type="number" class="h-7 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono" /></div>
              <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldProbability') }}</label><input v-model.number="editing.probability" type="number" class="h-7 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono" /></div>
              <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldScanDepth') }}</label><input v-model.number="editing.scan_depth" type="number" class="h-7 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono" /></div>
              <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldSticky') }}</label><input v-model.number="editing.sticky" type="number" class="h-7 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono" /></div>
              <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldCooldown') }}</label><input v-model.number="editing.cooldown" type="number" class="h-7 w-full rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 font-mono" /></div>
            </div>
            <div class="grid grid-cols-2 gap-2">
              <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldSecondaryKeys') }}</label><DfInput :model-value="String(editing.secondary_keys || '')" @update:model-value="editing.secondary_keys = String($event ?? '')" /></div>
              <div><label class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldConnectedTo') }}</label><DfInput :model-value="String(editing.connected_to || '')" @update:model-value="editing.connected_to = String($event ?? '')" /></div>
            </div>
            <div class="flex flex-wrap gap-3 pt-1">
              <label class="inline-flex items-center gap-1.5"><input v-model="editing.selective" type="checkbox" class="accent-[var(--accent)]" />{{ t('loreFlagSelective') }}</label>
              <label class="inline-flex items-center gap-1.5"><input v-model="editing.use_regex" type="checkbox" class="accent-[var(--accent)]" />{{ t('loreFlagRegex') }}</label>
              <label class="inline-flex items-center gap-1.5"><input v-model="editing.case_sensitive" type="checkbox" class="accent-[var(--accent)]" />{{ t('loreFlagCaseSensitive') }}</label>
              <label class="inline-flex items-center gap-1.5"><input v-model="editing.unreliable" type="checkbox" class="accent-[var(--accent)]" />{{ t('loreFlagUnreliable') }}</label>
            </div>
          </div>
        </div>
      </div>

      <div class="flex justify-end gap-2 pt-2 border-t border-[var(--border-subtle)]">
        <DfButton size="sm" variant="ghost" @click="emit('cancel-edit')">{{ t('cancel') }}</DfButton>
        <DfButton size="sm" variant="primary" :loading="saving" @click="emit('save-entry')">{{ t('saveAction') }}</DfButton>
      </div>
    </template>

    <template v-else-if="selectedEntry">
      <div class="flex items-start justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
        <div>
          <span v-if="selectedEntry.type" class="text-[10.5px] px-2 py-0.5 rounded bg-[var(--bg-surface-2)] text-[var(--text-muted)]">
            {{ loreTypeLabel(selectedEntry.type, t) }}
          </span>
          <h2 class="text-base font-bold text-[var(--text-primary)] mt-1.5">{{ selectedEntry.name }}</h2>
        </div>
        <DfButton size="xs" variant="primary" @click="emit('start-edit', selectedEntry)">
          <Edit3 class="h-3.5 w-3.5" />
          <span>{{ t('edit') }}</span>
        </DfButton>
      </div>

      <p class="text-[13px] text-[var(--text-secondary)] leading-relaxed whitespace-pre-wrap max-h-[48vh] overflow-y-auto">
        {{ selectedEntry.content || t('noContent') }}
      </p>

      <div v-if="selectedEntry.keywords" class="pt-3 border-t border-[var(--border-subtle)] text-xs text-[var(--text-muted)]">
        <strong class="text-[var(--text-secondary)]">{{ t('keywords') }}: </strong>
        {{ Array.isArray(selectedEntry.keywords) ? selectedEntry.keywords.join(', ') : selectedEntry.keywords }}
      </div>

      <div v-if="books.length > 1 && selectedEntry.id" class="pt-3 border-t border-[var(--border-subtle)] flex items-center gap-2 text-xs">
        <span class="text-[var(--text-muted)] shrink-0">{{ t('loreMoveEntry') }}:</span>
        <select
          class="h-7 flex-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs"
          @change="emit('move-entry', ($event.target as HTMLSelectElement).value)"
        >
          <option value="">—</option>
          <option v-for="b in books.filter(item => item.id !== selectedBookId)" :key="b.id" :value="b.id">{{ b.name }}</option>
        </select>
      </div>
    </template>

    <div v-else class="py-12 text-center space-y-2 text-[var(--text-muted)]">
      <BookOpen class="h-7 w-7 mx-auto opacity-60" />
      <p class="text-xs">{{ t('loreEntry') }}</p>
    </div>
  </aside>
</template>
