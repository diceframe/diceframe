<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useAppLocale } from '@/lib/i18n'
import SheetBookmarks from './SheetBookmarks.vue'
import SheetSection from './SheetSection.vue'
import { bookmarkItems, buildBookPages, diffCountsByPage, type BookmarkItem } from '../sheetPages'
import type { WorkbenchPage } from '../uiState'
import type {
  CharacterSheetProjection,
  SheetDiff,
  SheetEmptySlot,
  SheetEntry,
  SheetSection as SheetSectionModel,
} from '../types.gen'

const props = withDefaults(defineProps<{
  projection: CharacterSheetProjection | null
  activePage?: WorkbenchPage | null
  compact?: boolean
  diff?: SheetDiff | null
  onlyChanges?: boolean
  issueCounts?: Partial<Record<WorkbenchPage, number>>
  seenPages?: readonly WorkbenchPage[] | null
  readonly?: boolean
}>(), {
  activePage: null,
  compact: false,
  diff: null,
  onlyChanges: false,
  issueCounts: () => ({}),
  seenPages: null,
  readonly: false,
})

const emit = defineEmits<{
  'update:activePage': [page: WorkbenchPage]
  'select-entry': [entry: SheetEntry]
  'select-slot': [slot: SheetEmptySlot]
  'page-viewed': [page: WorkbenchPage]
}>()

const { t } = useAppLocale()

const pages = computed(() => buildBookPages(props.projection))
const bookmarks = computed<BookmarkItem[]>(() => bookmarkItems(pages.value, {
  diffCounts: diffCountsByPage(props.projection, props.diff ?? null),
  issueCounts: props.issueCounts ?? {},
  seenPages: props.seenPages,
}))
const resolvedPage = computed<WorkbenchPage | null>(() => {
  const requested = props.activePage ?? null
  if (requested && pages.value.some((page) => page.page === requested)) return requested
  return pages.value[0]?.page ?? null
})
const activeSections = computed<SheetSectionModel[]>(() => {
  const current = resolvedPage.value
  if (!current) return []
  return pages.value.find((page) => page.page === current)?.sections ?? []
})

const liveText = ref('')

watch(resolvedPage, (next, previous) => {
  if (!next || next === previous) return
  liveText.value = t('workbenchSheet.pageAnnounced', { page: t(`workbenchPages.${next}`) })
  emit('page-viewed', next)
})
onMounted(() => {
  if (resolvedPage.value) emit('page-viewed', resolvedPage.value)
})

function onSelectPage(page: WorkbenchPage): void {
  emit('update:activePage', page)
}

function isWide(section: SheetSectionModel): boolean {
  return section.kind !== 'identity' && section.kind !== 'abilities'
}
</script>

<template>
  <div data-testid="sheet-manual" :data-compact="compact ? 'true' : 'false'" class="space-y-3">
    <div aria-live="polite" data-testid="sheet-page-live" class="sr-only">{{ liveText }}</div>

    <template v-if="pages.length > 0 && resolvedPage">
      <SheetBookmarks
        :items="bookmarks"
        :model-value="resolvedPage"
        :compact="compact"
        @update:model-value="onSelectPage"
      />

      <div
        v-if="resolvedPage === 'overview'"
        data-page="overview"
        :class="compact ? 'grid grid-cols-1 gap-3' : 'grid gap-3 md:grid-cols-2'"
      >
        <div
          v-for="section in activeSections"
          :key="section.id"
          :class="isWide(section) && !compact ? 'md:col-span-2' : ''"
        >
          <SheetSection
            :section="section"
            :diff="diff"
            :only-changes="onlyChanges"
            :readonly="readonly"
            @select-entry="(entry) => emit('select-entry', entry)"
            @select-slot="(slot) => emit('select-slot', slot)"
          />
        </div>
      </div>

      <div v-else :data-page="resolvedPage" class="flex flex-col gap-3">
        <SheetSection
          v-for="section in activeSections"
          :key="section.id"
          :section="section"
          :diff="diff"
          :only-changes="onlyChanges"
          :readonly="readonly"
          @select-entry="(entry) => emit('select-entry', entry)"
          @select-slot="(slot) => emit('select-slot', slot)"
        />
      </div>
    </template>

    <p v-else data-testid="sheet-empty" class="text-sm text-[var(--text-muted)]">{{ t('workbenchSheet.empty') }}</p>
  </div>
</template>
