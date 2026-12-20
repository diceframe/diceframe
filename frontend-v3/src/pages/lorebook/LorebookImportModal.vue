<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertTriangle, Upload } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import type { LoreImportPreviewResponse } from '@/api/modules/lorebook'
import type { LorebookCard, PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

export interface LoreImportChoice {
  bookId: string | null
  binding: { scope_kind: string; scope_id: string } | null
  duplicatePolicy: 'update' | 'duplicate' | 'skip'
}

const props = defineProps<{
  open: boolean
  busy?: boolean
  fileName?: string
  preview: LoreImportPreviewResponse | null
  books: LorebookCard[]
  characters: PlayerSeat[]
  worldId?: string
  worldName?: string
  gameKey?: string
}>()

const emit = defineEmits<{
  close: []
  confirm: [choice: LoreImportChoice]
}>()

const { t } = useAppLocale()

const target = ref<'new' | 'existing'>('new')
const existingBookId = ref('')
const bindingMode = ref<'world' | 'game' | 'character' | 'global' | 'none'>('world')
const characterUid = ref('')
const duplicatePolicy = ref<'update' | 'duplicate' | 'skip'>('update')

const entryCount = computed(() =>
  props.preview?.counts?.entries ?? props.preview?.entries?.length ?? 0,
)
const mappedCount = computed(() => props.preview?.counts?.mapped ?? entryCount.value)
const unsupportedCount = computed(() => props.preview?.counts?.unsupported ?? 0)
const conflictCount = computed(() =>
  (props.preview?.commit_plan?.operations || []).filter(op => Boolean(op.existing_ref)).length,
)
const unresolvedCount = computed(() =>
  props.preview?.commit_plan?.unresolved_references?.length || 0,
)

const primaryBook = computed(() =>
  props.books.find((b) => {
    const rec = b as unknown as Record<string, unknown>
    return Boolean(rec.primary || rec.is_primary)
  }),
)
const importsIntoPrimary = computed(() =>
  target.value === 'existing' && Boolean(existingBookId.value) && existingBookId.value === primaryBook.value?.id,
)

const confirmDisabled = computed(() =>
  Boolean(props.busy)
  || !props.preview
  || unresolvedCount.value > 0
  || (target.value === 'existing' && !existingBookId.value)
  || (bindingMode.value === 'character' && !characterUid.value),
)

function resetDefaults() {
  target.value = 'new'
  existingBookId.value = ''
  duplicatePolicy.value = 'update'
  bindingMode.value = props.worldId ? 'world' : 'none'
  characterUid.value = props.characters[0]?.user_id || ''
}

watch(
  () => [props.open, props.preview],
  ([isOpen]) => {
    if (isOpen) resetDefaults()
  },
  { immediate: true },
)

function submitConfirm() {
  if (confirmDisabled.value) return
  let binding: LoreImportChoice['binding'] = null
  if (bindingMode.value === 'world' && props.worldId) {
    binding = { scope_kind: 'world', scope_id: props.worldId }
  } else if (bindingMode.value === 'game' && props.gameKey) {
    binding = { scope_kind: 'game', scope_id: props.gameKey }
  } else if (bindingMode.value === 'character' && characterUid.value) {
    binding = { scope_kind: 'character', scope_id: characterUid.value }
  } else if (bindingMode.value === 'global') {
    binding = { scope_kind: 'global', scope_id: '' }
  }
  emit('confirm', {
    bookId: target.value === 'existing' ? existingBookId.value : null,
    binding,
    duplicatePolicy: duplicatePolicy.value,
  })
}
</script>

<template>
  <DfModal :open="open" :title="t('loreImportPreview')" width="max-w-lg" @close="emit('close')">
    <div v-if="preview" class="space-y-4 text-xs">
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-1">
        <p class="font-semibold text-[13px] text-[var(--text-primary)]">{{ preview.name || fileName }}</p>
        <p class="text-[var(--text-secondary)]">
          {{ t('loreImportDetectedSummary', { format: preview.format || 'json', entries: entryCount, mapped: mappedCount }) }}
        </p>
        <p v-if="unsupportedCount > 0" class="text-[var(--warning)]">
          {{ t('loreImportUnsupportedCount', { count: unsupportedCount }) }}
        </p>
        <ul v-if="preview.warnings?.length" class="list-disc pl-4 text-[var(--warning)] space-y-0.5 pt-1">
          <li v-for="(w, i) in preview.warnings" :key="i">{{ w }}</li>
        </ul>
      </div>

      <!-- Conflict Strategy Picker -->
      <fieldset class="rounded-xl border border-[var(--border-subtle)] p-3 space-y-2">
        <legend class="px-1.5 font-semibold text-[var(--text-secondary)]">
          {{ t('loreImportConflictStrategy') }}
          <span v-if="conflictCount > 0" class="ml-1 text-[var(--warning)]">({{ conflictCount }})</span>
        </legend>
        <div class="grid grid-cols-3 gap-1.5">
          <button
            v-for="policy in (['update', 'duplicate', 'skip'] as const)"
            :key="policy"
            type="button"
            class="h-8 rounded-lg border font-medium cursor-pointer"
            :class="duplicatePolicy === policy
              ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
            @click="duplicatePolicy = policy"
          >
            {{ policy === 'update' ? t('loreConflictUpdate') : policy === 'duplicate' ? t('loreConflictDuplicate') : t('loreConflictSkip') }}
          </button>
        </div>
      </fieldset>

      <!-- Target Book Selection -->
      <fieldset class="rounded-xl border border-[var(--border-subtle)] p-3 space-y-2">
        <legend class="px-1.5 font-semibold text-[var(--text-secondary)]">{{ t('loreImportTargetLegend') }}</legend>
        <div class="flex flex-wrap gap-3">
          <label class="inline-flex items-center gap-1.5 cursor-pointer">
            <input v-model="target" type="radio" value="new" class="accent-[var(--accent)]" />
            <span>{{ t('loreImportTargetNew') }}</span>
          </label>
          <label class="inline-flex items-center gap-1.5 cursor-pointer">
            <input v-model="target" type="radio" value="existing" class="accent-[var(--accent)]" />
            <span>{{ t('loreImportTargetExisting') }}</span>
          </label>
        </div>
        <select
          v-if="target === 'existing'"
          v-model="existingBookId"
          class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs"
        >
          <option value="">—</option>
          <option v-for="b in books" :key="b.id" :value="b.id">{{ b.name }}</option>
        </select>
        <p v-if="importsIntoPrimary" class="flex items-start gap-1.5 text-[11px] text-[var(--warning)]">
          <AlertTriangle class="h-3.5 w-3.5 shrink-0 mt-0.5" />
          <span>{{ t('loreImportPrimaryWarning') }}</span>
        </p>
      </fieldset>

      <!-- Binding Target Selection -->
      <fieldset class="rounded-xl border border-[var(--border-subtle)] p-3 space-y-2">
        <legend class="px-1.5 font-semibold text-[var(--text-secondary)]">{{ t('loreImportBindingLegend') }}</legend>
        <div class="flex flex-wrap gap-3">
          <label class="inline-flex items-center gap-1.5 cursor-pointer">
            <input v-model="bindingMode" type="radio" value="world" :disabled="!worldId" class="accent-[var(--accent)]" />
            <span>{{ t('loreScopeWorld') }}{{ worldName ? ` (${worldName})` : '' }}</span>
          </label>
          <label class="inline-flex items-center gap-1.5 cursor-pointer">
            <input v-model="bindingMode" type="radio" value="game" :disabled="!gameKey" class="accent-[var(--accent)]" />
            <span>{{ t('loreScopeGame') }}</span>
          </label>
          <label class="inline-flex items-center gap-1.5 cursor-pointer">
            <input v-model="bindingMode" type="radio" value="character" :disabled="!characters.length" class="accent-[var(--accent)]" />
            <span>{{ t('loreScopeCharacter') }}</span>
          </label>
          <label class="inline-flex items-center gap-1.5 cursor-pointer">
            <input v-model="bindingMode" type="radio" value="global" class="accent-[var(--accent)]" />
            <span>{{ t('loreScopeGlobal') }}</span>
          </label>
          <label class="inline-flex items-center gap-1.5 cursor-pointer">
            <input v-model="bindingMode" type="radio" value="none" class="accent-[var(--accent)]" />
            <span>{{ t('loreImportBindingNone') }}</span>
          </label>
        </div>
        <select
          v-if="bindingMode === 'character'"
          v-model="characterUid"
          class="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs"
        >
          <option value="">—</option>
          <option v-for="ch in characters" :key="ch.user_id" :value="ch.user_id">{{ ch.character_name || ch.user_id }}</option>
        </select>
      </fieldset>
    </div>

    <template #footer>
      <DfButton variant="ghost" :disabled="busy" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="busy" :disabled="confirmDisabled" @click="submitConfirm">
        <Upload class="h-3.5 w-3.5" />
        <span>{{ t('import') }}</span>
      </DfButton>
    </template>
  </DfModal>
</template>
