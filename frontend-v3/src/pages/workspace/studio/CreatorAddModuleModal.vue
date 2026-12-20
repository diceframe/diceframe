<script setup lang="ts">
import { ref, watch } from 'vue'
import {
  BookOpen, Cpu, Download, FileText, GitBranch, Globe2,
  Layers, Scale, Sparkles, Sword, Users, Wand2,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import { charactersApi, lorebookApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { CharacterCard, LorebookCard } from '@/api/types'
import type { AddableModuleKind } from '@/features/creator/moduleAdders'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  open: boolean
  busy?: boolean
}>()

const emit = defineEmits<{
  close: []
  'add-module': [kind: AddableModuleKind, title: string]
  'import-lorebook': [bookId: string, doc: Record<string, unknown>]
  'import-character': [card: CharacterCard]
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const tab = ref<'new' | 'import'>('new')
const selectedKind = ref<AddableModuleKind>('npc')
const title = ref('')

const loadingLocal = ref(false)
const importingId = ref('')
const localBooks = ref<LorebookCard[]>([])
const localCards = ref<CharacterCard[]>([])

const moduleOptions: Array<{ kind: AddableModuleKind; icon: unknown; labelKey: string; descKey: string }> = [
  { kind: 'chapter', icon: FileText, labelKey: 'creatorQuickAddChapter', descKey: 'creatorQuickAddChapterDesc' },
  { kind: 'adventure', icon: GitBranch, labelKey: 'creatorScaffoldAdventure', descKey: 'creatorAddAdventureDesc' },
  { kind: 'world', icon: Globe2, labelKey: 'creatorModuleWorld', descKey: 'creatorAddWorldDesc' },
  { kind: 'lorebook', icon: BookOpen, labelKey: 'creatorQuickAddLorebook', descKey: 'creatorQuickAddLorebookDesc' },
  { kind: 'npc', icon: Users, labelKey: 'creatorQuickAddNpc', descKey: 'creatorQuickAddNpcDesc' },
  { kind: 'item', icon: Sword, labelKey: 'creatorAddItemLabel', descKey: 'creatorAddItemDesc' },
  { kind: 'spell', icon: Wand2, labelKey: 'creatorAddSpellLabel', descKey: 'creatorAddSpellDesc' },
  { kind: 'rule', icon: Scale, labelKey: 'creatorQuickAddRule', descKey: 'creatorQuickAddRuleDesc' },
  { kind: 'tool', icon: Cpu, labelKey: 'creatorAddToolLabel', descKey: 'creatorAddToolDesc' },
]

async function loadImportableAssets() {
  loadingLocal.value = true
  try {
    const [bRes, cRes] = await Promise.allSettled([lorebookApi.books(undefined, true), charactersApi.listCards()])
    if (bRes.status === 'fulfilled') localBooks.value = bRes.value.books || bRes.value.lorebooks || []
    if (cRes.status === 'fulfilled') localCards.value = cRes.value.cards || []
  } finally {
    loadingLocal.value = false
  }
}

watch(() => props.open, (isOpen) => {
  if (isOpen) {
    title.value = ''
    if (tab.value === 'import') void loadImportableAssets()
  }
})

watch(tab, (next) => {
  if (next === 'import' && props.open && !localBooks.value.length && !localCards.value.length) {
    void loadImportableAssets()
  }
})

function submitNew() {
  const cleanTitle = title.value.trim() || selectedKind.value
  emit('add-module', selectedKind.value, cleanTitle)
}

async function handleImportLorebook(book: LorebookCard) {
  importingId.value = `book:${book.id}`
  try {
    const blob = await lorebookApi.exportBook(book.id)
    const raw = await blob.text()
    const parsed = JSON.parse(raw) as Record<string, unknown>
    emit('import-lorebook', book.id, parsed)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    importingId.value = ''
  }
}

function handleImportCard(card: CharacterCard) {
  emit('import-character', card)
}
</script>

<template>
  <DfModal :open="open" :title="t('creatorAddModuleModalTitle')" width="max-w-2xl" @close="emit('close')">
    <div class="space-y-4 text-xs">
      <div class="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-0.5 gap-0.5">
        <button
          type="button"
          class="h-7 px-3 rounded-md inline-flex items-center gap-1.5 cursor-pointer"
          :class="tab === 'new' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
          @click="tab = 'new'"
        >
          <Sparkles class="h-3.5 w-3.5" />
          <span>{{ t('creatorAddModuleTabNew') }}</span>
        </button>
        <button
          type="button"
          class="h-7 px-3 rounded-md inline-flex items-center gap-1.5 cursor-pointer"
          :class="tab === 'import' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'"
          @click="tab = 'import'"
        >
          <Download class="h-3.5 w-3.5" />
          <span>{{ t('creatorAddModuleTabImport') }}</span>
        </button>
      </div>

      <!-- Create New Module -->
      <div v-if="tab === 'new'" class="space-y-3">
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
          <button
            v-for="opt in moduleOptions"
            :key="opt.kind"
            type="button"
            class="rounded-xl border p-2.5 text-left transition-colors cursor-pointer space-y-1"
            :class="selectedKind === opt.kind
              ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/40'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 hover:border-[var(--accent-border)]'"
            @click="selectedKind = opt.kind"
          >
            <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
              <component :is="opt.icon" class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
              <span class="truncate">{{ t(opt.labelKey) }}</span>
            </div>
            <p class="text-[11px] text-[var(--text-muted)] line-clamp-2">{{ t(opt.descKey) }}</p>
          </button>
        </div>

        <label class="block space-y-1">
          <span class="font-medium text-[var(--text-secondary)]">{{ t('creatorAddModuleNameLabel') }}</span>
          <DfInput
            v-model="title"
            :placeholder="t('creatorAddModuleNamePlaceholder')"
            @keydown.enter.prevent="submitNew"
          />
        </label>
      </div>

      <!-- Import From User's Existing Lorebooks & Character Vault -->
      <div v-else class="space-y-4">
        <div class="space-y-2">
          <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
            <Layers class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('creatorImportLocalLorebooks') }} ({{ localBooks.length }})</span>
          </div>
          <div v-if="loadingLocal" class="text-[var(--text-muted)] py-2">{{ t('loading') }}</div>
          <div v-else-if="!localBooks.length" class="text-[var(--text-muted)] py-2">{{ t('noResults') }}</div>
          <div v-else class="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-40 overflow-y-auto pr-1">
            <div
              v-for="book in localBooks"
              :key="book.id"
              class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 px-3 py-2 flex items-center justify-between gap-2"
            >
              <div class="min-w-0">
                <div class="font-medium text-[var(--text-primary)] truncate">{{ book.name || book.id }}</div>
                <div class="text-[10.5px] text-[var(--text-muted)] truncate">{{ book.id }}</div>
              </div>
              <DfButton
                size="xs"
                variant="outline"
                :loading="importingId === `book:${book.id}`"
                @click="handleImportLorebook(book)"
              >
                {{ t('import') }}
              </DfButton>
            </div>
          </div>
        </div>

        <div class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
          <div class="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
            <Users class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('creatorImportSharedCards') }} ({{ localCards.length }})</span>
          </div>
          <div v-if="!loadingLocal && !localCards.length" class="text-[var(--text-muted)] py-2">{{ t('noResults') }}</div>
          <div v-else class="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-40 overflow-y-auto pr-1">
            <div
              v-for="card in localCards"
              :key="String(card.card_id || card.id)"
              class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 px-3 py-2 flex items-center justify-between gap-2"
            >
              <div class="min-w-0">
                <div class="font-medium text-[var(--text-primary)] truncate">{{ card.character_name || card.name || card.id }}</div>
                <div class="text-[10.5px] text-[var(--text-muted)] truncate">{{ [card.race, card.class].filter(Boolean).join(' · ') || '—' }}</div>
              </div>
              <DfButton size="xs" variant="outline" @click="handleImportCard(card)">
                {{ t('import') }}
              </DfButton>
            </div>
          </div>
        </div>
      </div>
    </div>

    <template #footer>
      <DfButton size="sm" variant="outline" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton v-if="tab === 'new'" size="sm" variant="primary" :loading="busy" @click="submitNew">
        {{ t('creatorAddModuleConfirm') }}
      </DfButton>
    </template>
  </DfModal>
</template>
