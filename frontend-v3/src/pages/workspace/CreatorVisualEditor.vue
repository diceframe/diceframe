<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Code2, Eye, LayoutGrid, Plus, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSegmented from '@/components/ui/DfSegmented.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import CreatorSchemaForm from './studio/CreatorSchemaForm.vue'
import { contentKindForm } from '@/features/creator/contentKindForm'
import { descriptorFromValue } from '@/features/creator/schemaEngine'
import { useAppLocale } from '@/lib/i18n'
import { renderMarkdown } from '@/lib/markdown'

const props = defineProps<{
  filePath: string
  manifestContent?: string
}>()

const content = defineModel<string>({ required: true })
const { t } = useAppLocale()

type FileKind = 'manifest' | 'lorebook' | 'markdown' | 'jsonform' | 'raw'
const viewMode = ref<'visual' | 'source'>('visual')
const parseError = ref('')
const doc = ref<Record<string, unknown>>({})

const declaredForm = computed(() => contentKindForm(props.filePath, props.manifestContent || '', doc.value, key => t(key)))

const detectedKind = computed<FileKind>(() => {
  const path = props.filePath.toLowerCase()
  if (path.endsWith('.md') || path.endsWith('.markdown')) return 'markdown'
  if (!path.endsWith('.json')) return 'raw'
  if (path === 'plugin.json' || path.endsWith('/plugin.json')) return 'manifest'
  if (declaredForm.value) return 'jsonform'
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
  declaredForm.value ?? descriptorFromValue(doc.value, { translate: key => t(key) }),
)

function switchMode(mode: 'visual' | 'source') {
  if (mode === 'visual') syncDocFromContent(content.value)
  viewMode.value = mode
}

function setViewMode(mode: string) {
  if (mode === 'visual' || mode === 'source') switchMode(mode)
}

const viewOptions = computed(() => [
  {
    id: 'visual',
    label: detectedKind.value === 'markdown' ? t('creatorVisualPreview') : t('creatorVisualMode'),
    icon: detectedKind.value === 'markdown' ? Eye : LayoutGrid,
  },
  { id: 'source', label: t('creatorSourceMode'), icon: Code2 },
])
</script>

<template>
  <div class="space-y-3" data-testid="creator-visual-editor">
    <div v-if="detectedKind !== 'raw'" class="flex items-center justify-between gap-2 text-xs">
      <DfSegmented
        :model-value="viewMode"
        :options="viewOptions"
        size="sm"
        class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-0.5 gap-0.5"
        @update:model-value="setViewMode"
      />
      <span v-if="parseError" class="text-[11px] text-[var(--danger)]">{{ parseError }}</span>
    </div>

    <!-- Markdown Split Preview -->
    <div v-if="viewMode === 'visual' && detectedKind === 'markdown'" class="grid grid-cols-1 xl:grid-cols-2 gap-3">
      <DfTextarea
        v-model="content"
        :rows="20"
        class="bg-[var(--bg-canvas)]/80 p-3.5 font-mono text-xs"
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
        <DfTextarea
          :model-value="String(doc.description || '')"
          :rows="3"
          class="p-2.5 text-xs"
          @update:model-value="setField('description', String($event ?? ''))"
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
        <div v-else class="space-y-2 lg:max-h-[380px] lg:overflow-y-auto lg:pr-1">
          <div
            v-for="(item, idx) in loreEntries"
            :key="String(item.id || idx)"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3 space-y-2"
          >
            <div class="grid grid-cols-1 sm:grid-cols-[1fr_1fr_auto] items-center gap-2">
              <DfInput
                :model-value="String(item.title || item.name || '')"
                :placeholder="t('creatorSchemaFieldTitle')"
                @update:model-value="updateLoreEntry(idx, 'title', String($event))"
              />
              <DfInput
                :model-value="Array.isArray(item.keywords) ? item.keywords.map(String).join(', ') : ''"
                :placeholder="t('loreTags')"
                @update:model-value="updateLoreEntry(idx, 'keywords', String($event).split(/[,，]/).map(s => s.trim()).filter(Boolean))"
              />
              <button
                type="button"
                class="h-8 w-8 justify-self-end sm:justify-self-auto rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer shrink-0"
                :aria-label="t('deleteLoreEntryAction')"
                @click="removeLoreEntry(idx)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
            <DfTextarea
              :model-value="String(item.content || '')"
              :rows="3"
              class="rounded-lg p-2 text-xs"
              @update:model-value="updateLoreEntry(idx, 'content', String($event ?? ''))"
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
    <DfTextarea
      v-else
      v-model="content"
      :rows="20"
      class="bg-[var(--bg-canvas)]/80 p-3.5 font-mono text-xs"
    />
  </div>
</template>
