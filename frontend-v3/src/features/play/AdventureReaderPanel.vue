<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { BookOpen, ChevronRight, CornerUpLeft, Image as ImageIcon, Search } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfImageLightbox from '@/components/common/DfImageLightbox.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { useAppLocale } from '@/lib/i18n'
import { useAdventureReader } from '@/composables/useAdventureReader'
import { useActorDossier } from '@/composables/useActorDossier'
import {
  provenanceLabelKey,
  readerBlockOrder,
  readerImages,
  readerTree,
  sharedSourceKey,
  type ReaderCatalog,
} from './adventureReaderModel'

const props = defineProps<{
  gameKey: string
  runId: string
  isGm?: boolean
}>()

const { t } = useAppLocale()
const reader = useAdventureReader(() => props.gameKey, () => props.runId)
const actorDossier = useActorDossier()
const lightboxSrc = ref('')
const lightboxAlt = ref('')

const tree = computed(() => readerTree(reader.catalog.value))
const images = computed(() => readerImages(reader.scene.value?.reveals, reader.currentSceneRef.value))
const sharedKey = computed(() => sharedSourceKey(reader.scene.value?.shared_sources?.status))
const canRead = computed(() => Boolean(props.isGm && props.runId))
const textChunks = computed(() => {
  const row = reader.blockPayload.value
  const text = row && typeof row.text === 'string' ? row.text : ''
  // Split long source blocks into readable paragraphs without truncating any block.
  return text.split(/\n{2,}/).filter(Boolean)
})
const seeAlso = computed(() => {
  const row = reader.blockPayload.value
  const own = row && Array.isArray(row.see_also_refs) ? row.see_also_refs : []
  const related = reader.relations.value && Array.isArray(reader.relations.value.see_also)
    ? reader.relations.value.see_also
    : []
  const refs = [
    ...own.filter((item): item is string => typeof item === 'string'),
    ...related.map(item => typeof item === 'string'
      ? item
      : item && typeof item === 'object' ? String((item as Record<string, unknown>).ref || '') : ''),
  ]
  return Array.from(new Set(refs.filter(Boolean)))
})

onMounted(() => {
  if (canRead.value) void reader.loadScene()
})

watch(() => [props.gameKey, props.runId, props.isGm] as const, () => {
  if (canRead.value) void reader.loadScene()
})

function openLightbox(img: { image_url: string; name: string }) {
  lightboxSrc.value = img.image_url
  lightboxAlt.value = img.name
}

function sectionName(sectionRef: string): string {
  const catalog = reader.catalog.value as ReaderCatalog | null
  return catalog?.sections?.find(item => item.ref === sectionRef)?.title || sectionRef
}

const sceneActors = computed(() => {
  const projection = reader.scene.value?.graph_projection
  if (!projection) return []
  const rows = [...(Array.isArray(projection.npcs) ? projection.npcs : []), ...(Array.isArray(projection.monsters) ? projection.monsters : [])]
  return rows.filter((row): row is Record<string, unknown> => Boolean(row && typeof row === 'object'))
    .map(row => ({ ref: `npc:${row.id || row.npc_id}`, name: String(row.name || row.id || '') }))
    .filter(item => item.name && !item.ref.endsWith(':'))
})

function openCandidate(ref: string) {
  if (ref.startsWith('npc:') || ref.startsWith('monster:')) {
    void actorDossier.openActor(props.gameKey, props.runId, ref)
    return
  }
  void reader.openBlock(ref)
}

function candidatePath(item: Record<string, unknown>): string {
  const path = item.section_path
  return Array.isArray(path) ? path.map(String).join(' / ') : ''
}

function blockOrderLabel(ref: string): string {
  const order = readerBlockOrder(reader.catalog.value).indexOf(ref)
  return order >= 0 ? String(order + 1) : ''
}
</script>

<template>
  <div class="space-y-3.5 text-xs">
    <DfAlert v-if="!canRead" variant="info">{{ t('adventureReaderGmOnly') }}</DfAlert>
    <DfAlert v-else-if="reader.error.value" variant="danger">{{ reader.error.value }}</DfAlert>
    <DfAlert v-else-if="reader.scene.value && reader.scene.value.available === false" variant="warning">
      {{ t('adventureReaderUnavailable', { reason: reader.scene.value.reason || 'unknown' }) }}
    </DfAlert>

    <template v-if="canRead && reader.scene.value?.available !== false">
      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-sm font-semibold text-[var(--text-primary)] inline-flex items-center gap-1.5">
            <BookOpen class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('adventureReaderTitle') }}</span>
          </h3>
          <DfBadge size="sm" variant="info">{{ t(sharedKey) }}</DfBadge>
        </div>
        <p class="text-[var(--text-secondary)]">
          {{ t('adventureReaderCurrentScene', { scene: reader.currentSceneRef.value || '-', status: reader.sceneStatus.value }) }}
        </p>
        <p v-if="reader.focusedNodeId.value" class="text-[var(--text-muted)]">
          {{ t('adventureReaderFocus', { node: reader.focusedNodeId.value }) }}
        </p>
        <div class="flex flex-wrap gap-2">
          <DfButton size="xs" variant="outline" @click="reader.returnToCurrentScene()">
            <CornerUpLeft class="h-3.5 w-3.5" />
            <span>{{ t('adventureReaderReturnCurrent') }}</span>
          </DfButton>
          <DfButton size="xs" variant="ghost" @click="reader.loadScene()">
            {{ t('adventureReaderRefresh') }}
          </DfButton>
        </div>
      </section>

      <section class="space-y-2">
        <div class="flex gap-2">
          <DfInput v-model="reader.searchQuery.value" :placeholder="t('adventureReaderSearchHint')" @keyup.enter="reader.runSearch(reader.searchQuery.value, reader.activeSectionRef.value)" />
          <DfButton size="sm" variant="outline" :disabled="!reader.searchQuery.value.trim()" @click="reader.runSearch(reader.searchQuery.value, reader.activeSectionRef.value)">
            <Search class="h-3.5 w-3.5" />
            <span>{{ t('adventureReaderSearch') }}</span>
          </DfButton>
        </div>
        <ul v-if="reader.searchCandidates.value.length" class="space-y-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2">
          <li v-for="item in reader.searchCandidates.value" :key="String(item.ref)">
            <DfButton size="xs" variant="ghost" class="w-full justify-start h-auto rounded-md px-2 py-1 font-normal text-left" @click="openCandidate(String(item.ref))">
              <span class="font-mono">{{ item.name || item.ref }}</span>
              <span class="ml-2 text-[var(--text-muted)]">{{ candidatePath(item) }}</span>
            </DfButton>
          </li>
        </ul>
      </section>

      <div class="grid grid-cols-1 sm:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] gap-3 items-start">
        <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-1.5 max-h-72 overflow-y-auto">
          <h4 class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('adventureReaderChapters') }}</h4>
          <DfButton
            v-for="item in tree"
            :key="item.ref"
            size="xs"
            variant="ghost"
            class="w-full justify-start h-auto rounded-lg px-2 py-1.5 font-normal text-left"
            :class="reader.activeSectionRef.value === item.ref
              ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold'
              : 'text-[var(--text-primary)] hover:bg-[var(--bg-surface-2)]'"
            :style="{ paddingLeft: `${8 + item.depth * 12}px` }"
            @click="reader.openSection(item.ref)"
          >
            <ChevronRight class="inline h-3 w-3 mr-1" />
            {{ item.title }} ({{ item.block_refs.length }})
          </DfButton>
          <p v-if="!tree.length" class="text-[var(--text-muted)]">{{ t('adventureReaderEmpty') }}</p>
        </section>

        <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-2 max-h-72 overflow-y-auto">
          <h4 class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            {{ t('adventureReaderSectionBlocks', { section: sectionName(reader.activeSectionRef.value) }) }}
          </h4>
          <div v-for="(row, index) in reader.sectionBlocks.value" :key="String(row.ref || index)" class="rounded-lg border border-[var(--border-subtle)] p-2 space-y-1">
            <DfButton size="xs" variant="ghost" class="w-full h-auto p-0 font-normal justify-between flex-wrap gap-1" @click="reader.openBlock(String(row.ref))">
              <span class="font-semibold text-[var(--text-primary)]">{{ row.name || row.id }}</span>
              <DfBadge size="sm" variant="neutral">
                {{ t(provenanceLabelKey(typeof row.provenance === 'object' && row.provenance ? String((row.provenance as Record<string, unknown>).kind || '') : '')) }}
              </DfBadge>
            </DfButton>
            <p class="text-[11px] font-mono text-[var(--text-muted)]">{{ row.ref }}</p>
          </div>
          <DfButton v-if="reader.hasMore.value" size="xs" variant="outline" @click="reader.loadMoreSection()">
            {{ t('adventureReaderLoadMore') }}
          </DfButton>
        </section>
      </div>

      <section v-if="reader.blockPayload.value" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h4 class="text-sm font-semibold text-[var(--text-primary)]">{{ reader.blockPayload.value.name || reader.activeBlockRef.value }}</h4>
          <DfBadge size="sm" variant="info">
            {{ t(provenanceLabelKey(typeof reader.blockPayload.value.provenance === 'object' && reader.blockPayload.value.provenance ? String((reader.blockPayload.value.provenance as Record<string, unknown>).kind || '') : '')) }}
          </DfBadge>
        </div>
        <p class="text-[11px] font-mono text-[var(--text-muted)]">
          {{ reader.activeBlockRef.value }} · {{ t('adventureReaderOrder', { order: blockOrderLabel(reader.activeBlockRef.value) || '-' }) }}
        </p>
        <p v-for="(chunk, index) in textChunks" :key="index" class="whitespace-pre-wrap leading-relaxed text-[var(--text-primary)]">{{ chunk }}</p>
        <div v-if="seeAlso.length" class="flex flex-wrap gap-1.5 pt-1">
          <DfButton v-for="ref in seeAlso" :key="ref" size="xs" variant="outline" class="h-auto px-2 py-1 rounded-md text-[11px] font-mono text-[var(--accent-strong)]" @click="reader.openBlock(ref)">
            {{ ref }}
          </DfButton>
        </div>
      </section>

      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-2">
        <h4 class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] inline-flex items-center gap-1.5">
          <ImageIcon class="h-3.5 w-3.5" />{{ t('adventureReaderImages') }}
        </h4>
        <p v-if="!images.length" class="text-[var(--text-secondary)]">{{ t('adventureReaderNoImages') }}</p>
        <div v-else class="grid grid-cols-2 gap-2">
          <DfButton v-for="img in images" :key="img.ref" size="xs" variant="outline" class="w-full h-auto p-0 rounded-lg overflow-hidden bg-[var(--bg-surface-1)] flex-col" @click="openLightbox(img)">
            <img :src="img.image_url" :alt="img.name" class="w-full aspect-video object-cover" />
            <span class="block px-2 py-1 text-[11px] truncate text-[var(--text-secondary)]">{{ img.name }}</span>
          </DfButton>
        </div>
      </section>

      <section v-if="sceneActors.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-2">
        <h4 class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('actorDossierSceneActors') }}</h4>
        <div class="flex flex-wrap gap-1.5">
          <DfButton v-for="actor in sceneActors" :key="actor.ref" size="xs" variant="outline" class="h-auto px-2 py-1 text-[11px]" @click="openCandidate(actor.ref)">
            {{ actor.name }}
          </DfButton>
        </div>
      </section>

      <p class="text-[11px] text-[var(--text-muted)]">{{ t('adventureReaderWriteHint') }}</p>
      <DfImageLightbox :src="lightboxSrc" :alt="lightboxAlt" @close="lightboxSrc = ''" />
    </template>
  </div>
</template>
