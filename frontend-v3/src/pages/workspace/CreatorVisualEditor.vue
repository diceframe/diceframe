<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Code2, Eye, LayoutGrid, Plus, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import CreatorSchemaForm from './studio/CreatorSchemaForm.vue'
import { descriptorFromValue } from '@/features/creator/schemaEngine'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'

const props = defineProps<{
  filePath: string
}>()

const content = defineModel<string>({ required: true })
const { t } = useAppLocale()

type FileKind = 'manifest' | 'lorebook' | 'markdown' | 'jsonform' | 'raw'
const viewMode = ref<'visual' | 'source'>('visual')
const parseError = ref('')
const doc = ref<Record<string, unknown>>({})

const detectedKind = computed<FileKind>(() => {
  const path = props.filePath.toLowerCase()
  if (path.endsWith('.md') || path.endsWith('.markdown')) return 'markdown'
  if (!path.endsWith('.json')) return 'raw'
  if (path === 'plugin.json' || path.endsWith('/plugin.json')) return 'manifest'
  if (path.includes('lorebook') || Array.isArray(doc.value.entries)) return 'lorebook'
  return 'jsonform'
})

function syncDocFromContent(raw: string) {
  parseError.value = ''
  if (!props.filePath.toLowerCase().endsWith('.json')) {
    doc.value = {}
    return
  }
  try {
    const parsed = JSON.parse(raw || '{}') as unknown
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      doc.value = parsed as Record<string, unknown>
    } else {
      doc.value = {}
      parseError.value = t('invalidJsonFile')
    }
  } catch {
    parseError.value = t('invalidJsonFile')
  }
}

watch(() => props.filePath, () => {
  syncDocFromContent(content.value)
  viewMode.value = detectedKind.value === 'raw' ? 'source' : 'visual'
}, { immediate: true })

let lastCommitted = ''

watch(content, (next) => {
  if (next === lastCommitted) return
  syncDocFromContent(next)
})

function commitDoc(next: Record<string, unknown>) {
  doc.value = next
  const serialized = `${JSON.stringify(next, null, 2)}\n`
  lastCommitted = serialized
  content.value = serialized
}

function setField(key: string, value: unknown) {
  const next = { ...doc.value }
  if (value === '' || value === undefined) delete next[key]
  else next[key] = value
  commitDoc(next)
}

function csvOf(key: string): string {
  const val = doc.value[key]
  return Array.isArray(val) ? val.map(String).join(', ') : ''
}

function setCsv(key: string, raw: string) {
  const arr = raw.split(/[,，]/).map(s => s.trim()).filter(Boolean)
  setField(key, arr.length ? arr : undefined)
}

const loreEntries = computed<Array<Record<string, unknown>>>(() =>
  Array.isArray(doc.value.entries) ? (doc.value.entries as Array<Record<string, unknown>>) : [],
)

function addLoreEntry() {
  const next = [...loreEntries.value, { id: `entry_${loreEntries.value.length + 1}`, title: '', keywords: [], content: '' }]
  commitDoc({ ...doc.value, entries: next })
}

function updateLoreEntry(index: number, field: string, value: unknown) {
  const next = loreEntries.value.map((item, i) => (i === index ? { ...item, [field]: value } : item))
  commitDoc({ ...doc.value, entries: next })
}

function removeLoreEntry(index: number) {
  commitDoc({ ...doc.value, entries: loreEntries.value.filter((_, i) => i !== index) })
}

const autoDescriptor = computed(() =>
  descriptorFromValue(doc.value, { translate: key => t(key) }),
)

function switchMode(mode: 'visual' | 'source') {
  if (mode === 'visual') syncDocFromContent(content.value)
  viewMode.value = mode
}
</script>

<template>
  <div class="space-y-3" data-testid="creator-visual-editor">
    <div v-if="detectedKind !== 'raw'" class="flex items-center justify-between gap-2 text-xs">
      <div class="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-0.5 gap-0.5">
        <button
          type="button"
          class="h-7 px-2.5 rounded-md inline-flex items-center gap-1 cursor-pointer transition-colors"
          :class="viewMode === 'visual' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
          @click="switchMode('visual')"
        >
          <Eye v-if="detectedKind === 'markdown'" class="h-3.5 w-3.5" />
          <LayoutGrid v-else class="h-3.5 w-3.5" />
          <span>{{ detectedKind === 'markdown' ? t('creatorVisualPreview') : t('creatorVisualMode') }}</span>
        </button>
        <button
          type="button"
          class="h-7 px-2.5 rounded-md inline-flex items-center gap-1 cursor-pointer transition-colors"
          :class="viewMode === 'source' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'"
          @click="switchMode('source')"
        >
          <Code2 class="h-3.5 w-3.5" />
          <span>{{ t('creatorSourceMode') }}</span>
        </button>
      </div>
      <span v-if="parseError" class="text-[11px] text-[var(--danger)]">{{ parseError }}</span>
    </div>

    <!-- Markdown Split Preview -->
    <div v-if="viewMode === 'visual' && detectedKind === 'markdown'" class="grid grid-cols-1 xl:grid-cols-2 gap-3">
      <textarea
        v-model="content"
        rows="20"
        class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/80 p-3.5 font-mono text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
      />
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-4 overflow-y-auto max-h-[470px] df-prose text-xs" v-html="renderMarkdown(content)" />
    </div>

    <!-- Manifest (plugin.json) -->
    <div v-else-if="viewMode === 'visual' && detectedKind === 'manifest' && !parseError" class="space-y-3 text-xs">
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('worldName') }}</span>
          <DfInput :model-value="String(doc.name || '')" @update:model-value="setField('name', String($event))" />
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">ID</span>
          <DfInput :model-value="String(doc.id || '')" @update:model-value="setField('id', String($event))" />
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('version') }}</span>
          <DfInput :model-value="String(doc.version || '0.1.0')" @update:model-value="setField('version', String($event))" />
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('creatorFieldAuthor') }}</span>
          <DfInput :model-value="String(doc.author || '')" @update:model-value="setField('author', String($event))" />
        </label>
      </div>
      <label class="block space-y-1">
        <span class="text-[var(--text-secondary)] font-medium">{{ t('description') }}</span>
        <textarea
          :value="String(doc.description || '')"
          rows="3"
          class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
          @input="setField('description', ($event.target as HTMLTextAreaElement).value)"
        />
      </label>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('loreTags') }}</span>
          <DfInput :model-value="csvOf('tags')" placeholder="fantasy, adventure" @update:model-value="setCsv('tags', String($event))" />
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('languageAriaLabel') }}</span>
          <DfInput :model-value="csvOf('supported_locales')" placeholder="zh-CN, en" @update:model-value="setCsv('supported_locales', String($event))" />
        </label>
      </div>
    </div>

    <!-- Lorebook Entries Card Editor -->
    <div v-else-if="viewMode === 'visual' && detectedKind === 'lorebook' && !parseError" class="space-y-3.5 text-xs">
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('worldName') }}</span>
          <DfInput :model-value="String(doc.name || doc.title || '')" @update:model-value="setField('name', String($event))" />
        </label>
        <label class="space-y-1">
          <span class="text-[var(--text-secondary)] font-medium">{{ t('description') }}</span>
          <DfInput :model-value="String(doc.description || doc.summary || '')" @update:model-value="setField('description', String($event))" />
        </label>
      </div>
      <div class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
        <div class="flex items-center justify-between">
          <strong class="text-[var(--text-primary)]">{{ t('lorebook') }} ({{ loreEntries.length }})</strong>
          <DfButton size="xs" variant="outline" @click="addLoreEntry">
            <Plus class="h-3.5 w-3.5" /><span>{{ t('add') }}</span>
          </DfButton>
        </div>
        <div v-if="!loreEntries.length" class="rounded-xl border border-dashed border-[var(--border-default)] py-6 text-center text-[var(--text-muted)]">
          {{ t('noResults') }}
        </div>
        <div v-else class="space-y-2 max-h-[380px] overflow-y-auto pr-1">
          <div
            v-for="(item, idx) in loreEntries"
            :key="String(item.id || idx)"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3 space-y-2"
          >
            <div class="flex items-center gap-2">
              <DfInput
                :model-value="String(item.title || item.name || '')"
                :placeholder="t('creatorSchemaFieldTitle')"
                class="flex-1"
                @update:model-value="updateLoreEntry(idx, 'title', String($event))"
              />
              <DfInput
                :model-value="Array.isArray(item.keywords) ? item.keywords.map(String).join(', ') : ''"
                :placeholder="t('loreTags')"
                class="flex-1"
                @update:model-value="updateLoreEntry(idx, 'keywords', String($event).split(/[,，]/).map(s => s.trim()).filter(Boolean))"
              />
              <button
                type="button"
                class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer shrink-0"
                :aria-label="t('deleteLoreEntryAction')"
                @click="removeLoreEntry(idx)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
            <textarea
              :value="String(item.content || '')"
              rows="3"
              class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
              @input="updateLoreEntry(idx, 'content', ($event.target as HTMLTextAreaElement).value)"
            />
          </div>
        </div>
      </div>
    </div>

    <!-- Universal Round-Trip Schema Form for NPC / Item / Spell / World / Locale / Any JSON -->
    <CreatorSchemaForm
      v-else-if="viewMode === 'visual' && detectedKind === 'jsonform' && !parseError && (autoDescriptor.fields.length || autoDescriptor.lists.length)"
      :model-value="doc"
      :descriptor="autoDescriptor"
      @update:model-value="commitDoc($event)"
    />

    <!-- Source Code Editor -->
    <textarea
      v-else
      v-model="content"
      rows="20"
      class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/80 p-3.5 font-mono text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
    />
  </div>
</template>
