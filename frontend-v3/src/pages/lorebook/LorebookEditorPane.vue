<script setup lang="ts">
import { ref, watch } from 'vue'
import { BookOpen, ChevronDown, Edit3 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import LoreSpoilerGuardFields from './LoreSpoilerGuardFields.vue'
import type { LoreEntry, LorebookCard } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { loreTypeLabel } from '@/lib/ruleDisplay'

const editing = defineModel<Record<string, unknown> | null>('editing', { default: null })
const showAdvanced = defineModel<boolean>('showAdvanced', { default: false })

const props = defineProps<{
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

const moveTargetBookId = ref('')
watch(() => props.selectedEntry?.id, () => { moveTargetBookId.value = '' })
function onMoveEntry(target: string) {
  moveTargetBookId.value = target
  emit('move-entry', target)
}

function draftString(key: string): string {
  return String(editing.value?.[key] || '')
}

function draftNumber(key: string): string | number {
  const value = editing.value?.[key]
  return typeof value === 'number' || typeof value === 'string' ? value : ''
}

function draftBoolean(key: string): boolean {
  return Boolean(editing.value?.[key])
}

function setDraftField(key: string, value: unknown) {
  if (editing.value) editing.value[key] = value
}

function setDraftNumber(key: string, value: unknown) {
  if (!editing.value) return
  if (typeof value === 'number') {
    editing.value[key] = value
    return
  }
  const text = String(value ?? '').trim()
  if (!text) {
    editing.value[key] = ''
    return
  }
  const parsed = Number(text)
  editing.value[key] = Number.isFinite(parsed) ? parsed : text
}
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
          <DfField for-id="lore-entry-name" :label="t('name')" class="space-y-1">
            <template #default="{ id }">
              <DfInput
                :id="id"
                :model-value="draftString('name')"
                @update:model-value="setDraftField('name', String($event ?? ''))"
              />
            </template>
          </DfField>
          <DfField for-id="lore-entry-type" :label="t('loreFieldType')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect
                :id="id"
                size="sm"
                class="rounded-lg text-xs"
                :model-value="draftString('type')"
                @update:model-value="setDraftField('type', $event)"
              >
                <option v-for="tp in canonicalTypes" :key="tp" :value="tp">{{ loreTypeLabel(tp, t) }}</option>
              </DfSelect>
            </template>
          </DfField>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <DfField for-id="lore-entry-trigger" :label="t('loreFieldTrigger')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect
                :id="id"
                size="xs"
                :model-value="draftString('trigger_mode')"
                @update:model-value="setDraftField('trigger_mode', $event)"
              >
                <option value="keyword">{{ t('triggerKeyword') }}</option>
                <option value="always">{{ t('triggerAlways') }}</option>
                <option value="hybrid">{{ t('triggerHybrid') }}</option>
                <option value="semantic">{{ t('triggerSemantic') }}</option>
              </DfSelect>
            </template>
          </DfField>
          <DfField for-id="lore-entry-visibility" :label="t('loreFieldVisibility')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect
                :id="id"
                size="xs"
                :model-value="draftString('visibility')"
                @update:model-value="setDraftField('visibility', $event)"
              >
                <option value="public">{{ t('visibilityPublic') }}</option>
                <option value="gm">{{ t('visibilityGm') }}</option>
                <option value="characters">{{ t('visibilityCharacters') }}</option>
              </DfSelect>
            </template>
          </DfField>
        </div>

        <DfField
          v-if="editing.visibility === 'characters'"
          for-id="lore-entry-visible-to"
          :label="t('visibilityCharacters')"
          class="space-y-1"
        >
          <template #default="{ id }">
            <DfInput
              :id="id"
              :model-value="draftString('visible_to')"
              :placeholder="t('loreVisibleToPlaceholder')"
              @update:model-value="setDraftField('visible_to', String($event ?? ''))"
            />
          </template>
        </DfField>

        <LoreSpoilerGuardFields
          v-if="editing.visibility === 'gm'"
          v-model:editing="editing"
        />

        <DfField for-id="lore-entry-keywords" :label="t('keywords')" class="space-y-1">
          <template #default="{ id }">
            <DfInput
              :id="id"
              :model-value="draftString('keywords')"
              :placeholder="t('keywordsPlaceholder')"
              @update:model-value="setDraftField('keywords', String($event ?? ''))"
            />
          </template>
        </DfField>

        <DfField for-id="lore-entry-content" :label="t('content')" class="space-y-1">
          <template #default="{ id }">
            <DfTextarea
              :id="id"
              :model-value="draftString('content')"
              :rows="6"
              class="rounded-lg p-3 text-[13px]"
              @update:model-value="setDraftField('content', String($event ?? ''))"
            />
          </template>
        </DfField>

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
            <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
              <DfField for-id="lore-entry-order" class="space-y-1">
                <template #default="{ id }">
                  <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldOrder') }}</label>
                  <DfInput
                    :id="id"
                    type="number"
                    class="h-7 rounded bg-[var(--bg-surface-1)] px-2 font-mono text-xs"
                    :model-value="draftNumber('order')"
                    @update:model-value="setDraftNumber('order', $event)"
                  />
                </template>
              </DfField>
              <DfField for-id="lore-entry-priority" class="space-y-1">
                <template #default="{ id }">
                  <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldPriority') }}</label>
                  <DfInput
                    :id="id"
                    type="number"
                    class="h-7 rounded bg-[var(--bg-surface-1)] px-2 font-mono text-xs"
                    :model-value="draftNumber('priority')"
                    @update:model-value="setDraftNumber('priority', $event)"
                  />
                </template>
              </DfField>
              <DfField for-id="lore-entry-probability" class="space-y-1">
                <template #default="{ id }">
                  <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldProbability') }}</label>
                  <DfInput
                    :id="id"
                    type="number"
                    class="h-7 rounded bg-[var(--bg-surface-1)] px-2 font-mono text-xs"
                    :model-value="draftNumber('probability')"
                    @update:model-value="setDraftNumber('probability', $event)"
                  />
                </template>
              </DfField>
              <DfField for-id="lore-entry-scan-depth" class="space-y-1">
                <template #default="{ id }">
                  <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldScanDepth') }}</label>
                  <DfInput
                    :id="id"
                    type="number"
                    class="h-7 rounded bg-[var(--bg-surface-1)] px-2 font-mono text-xs"
                    :model-value="draftNumber('scan_depth')"
                    @update:model-value="setDraftNumber('scan_depth', $event)"
                  />
                </template>
              </DfField>
              <DfField for-id="lore-entry-sticky" class="space-y-1">
                <template #default="{ id }">
                  <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldSticky') }}</label>
                  <DfInput
                    :id="id"
                    type="number"
                    class="h-7 rounded bg-[var(--bg-surface-1)] px-2 font-mono text-xs"
                    :model-value="draftNumber('sticky')"
                    @update:model-value="setDraftNumber('sticky', $event)"
                  />
                </template>
              </DfField>
              <DfField for-id="lore-entry-cooldown" class="space-y-1">
                <template #default="{ id }">
                  <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldCooldown') }}</label>
                  <DfInput
                    :id="id"
                    type="number"
                    class="h-7 rounded bg-[var(--bg-surface-1)] px-2 font-mono text-xs"
                    :model-value="draftNumber('cooldown')"
                    @update:model-value="setDraftNumber('cooldown', $event)"
                  />
                </template>
              </DfField>
            </div>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <DfField for-id="lore-entry-secondary-keys" class="space-y-1">
                <template #default="{ id }">
                  <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldSecondaryKeys') }}</label>
                  <DfInput
                    :id="id"
                    :model-value="draftString('secondary_keys')"
                    @update:model-value="setDraftField('secondary_keys', String($event ?? ''))"
                  />
                </template>
              </DfField>
              <DfField for-id="lore-entry-connected-to" class="space-y-1">
                <template #default="{ id }">
                  <label :for="id" class="text-[10.5px] text-[var(--text-muted)]">{{ t('loreFieldConnectedTo') }}</label>
                  <DfInput
                    :id="id"
                    :model-value="draftString('connected_to')"
                    @update:model-value="setDraftField('connected_to', String($event ?? ''))"
                  />
                </template>
              </DfField>
            </div>
            <div class="flex flex-wrap gap-3 pt-1">
              <label class="inline-flex items-center gap-1.5">
                <DfSwitch
                  :model-value="draftBoolean('selective')"
                  :label="t('loreFlagSelective')"
                  @update:model-value="setDraftField('selective', $event)"
                />
                <span>{{ t('loreFlagSelective') }}</span>
              </label>
              <label class="inline-flex items-center gap-1.5">
                <DfSwitch
                  :model-value="draftBoolean('use_regex')"
                  :label="t('loreFlagRegex')"
                  @update:model-value="setDraftField('use_regex', $event)"
                />
                <span>{{ t('loreFlagRegex') }}</span>
              </label>
              <label class="inline-flex items-center gap-1.5">
                <DfSwitch
                  :model-value="draftBoolean('case_sensitive')"
                  :label="t('loreFlagCaseSensitive')"
                  @update:model-value="setDraftField('case_sensitive', $event)"
                />
                <span>{{ t('loreFlagCaseSensitive') }}</span>
              </label>
              <label class="inline-flex items-center gap-1.5">
                <DfSwitch
                  :model-value="draftBoolean('unreliable')"
                  :label="t('loreFlagUnreliable')"
                  @update:model-value="setDraftField('unreliable', $event)"
                />
                <span>{{ t('loreFlagUnreliable') }}</span>
              </label>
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

      <p class="text-[13px] text-[var(--text-secondary)] leading-relaxed whitespace-pre-wrap lg:max-h-[48vh] lg:overflow-y-auto">
        {{ selectedEntry.content || t('noContent') }}
      </p>

      <div v-if="selectedEntry.keywords" class="pt-3 border-t border-[var(--border-subtle)] text-xs text-[var(--text-muted)]">
        <strong class="text-[var(--text-secondary)]">{{ t('keywords') }}: </strong>
        {{ Array.isArray(selectedEntry.keywords) ? selectedEntry.keywords.join(', ') : selectedEntry.keywords }}
      </div>

      <div v-if="books.length > 1 && selectedEntry.id" class="pt-3 border-t border-[var(--border-subtle)] flex items-center gap-2 text-xs">
        <span class="text-[var(--text-muted)] shrink-0">{{ t('loreMoveEntry') }}:</span>
        <div class="flex-1 min-w-0">
          <DfSelect
            size="xs"
            class="h-7 rounded-lg pl-2"
            :aria-label="t('loreMoveEntry')"
            :model-value="moveTargetBookId"
            @update:model-value="onMoveEntry(String($event))"
          >
            <option value="">—</option>
            <option v-for="b in books.filter(item => item.id !== selectedBookId)" :key="b.id" :value="b.id">{{ b.name }}</option>
          </DfSelect>
        </div>
      </div>
    </template>

    <div v-else class="py-12 text-center space-y-2 text-[var(--text-muted)]">
      <BookOpen class="h-7 w-7 mx-auto opacity-60" />
      <p class="text-xs">{{ t('loreEntry') }}</p>
    </div>
  </aside>
</template>
