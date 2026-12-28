<script setup lang="ts">
import { computed, inject, toRef } from 'vue'
import { ChevronRight, FileText, Share2 } from 'lucide-vue-next'
import type { PlayViewerQuery } from '@/api/modules/games'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { playEvidenceKey } from '@/features/play/usePlayInvestigation'
import { useInvestigationEvidence } from '@/features/play/useInvestigationEvidence'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  gameKey: string
  activeUserId?: string
  viewerQuery?: PlayViewerQuery
  refreshVersion?: number
  readonly?: boolean
}>(), {
  readonly: false,
})

const { t } = useAppLocale()
const {
  items,
  recipients,
  selectedItemId,
  selectedItem,
  noteDraft,
  noteBusy,
  shareOpen,
  shareRecipientUid,
  shareFacetIds,
  sharePreview,
  shareBusy,
  shareStatus,
  lastSentRecipientName,
  openItem,
  startShare,
  clearShareState,
  toggleShareFacet,
  requestSharePreview,
  confirmShare,
  submitPrivateNote,
} = inject(playEvidenceKey, null) ?? useInvestigationEvidence({
  gameKey: toRef(props, 'gameKey'),
  activeUserId: toRef(props, 'activeUserId'),
  viewerQuery: toRef(props, 'viewerQuery'),
  refreshVersion: toRef(props, 'refreshVersion'),
})

const recipientOptions = computed(() => [
  { value: '', label: t('investigationPickRecipient'), disabled: true },
  ...recipients.value.map(r => ({ value: r.uid, label: r.character_name })),
])

const previewMatchesSelection = computed(
  () => Boolean(sharePreview.value?.ok && sharePreview.value.recipient_uid === shareRecipientUid.value),
)
</script>

<template>
  <!-- 04-UX.md UX-01: Render nothing when this seat has no authorized items and no active seat-change warning. -->
  <section
    v-if="items.length || shareStatus === 'seat_changed'"
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 overflow-hidden text-xs"
    data-testid="investigation-evidence-panel"
  >
    <div class="px-3 py-2 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
      <span class="inline-flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
        <FileText class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('investigationEvidenceTitle') }}</span>
      </span>
      <span class="font-mono text-[11px] text-[var(--text-muted)]">{{ items.length }}</span>
    </div>

    <div
      v-if="shareStatus === 'seat_changed'"
      class="px-3 py-2 text-[11px] text-[var(--warning)] border-b border-[var(--border-subtle)]"
      data-testid="evidence-share-seat-changed"
    >
      {{ t('investigationShareSeatChanged') }}
    </div>

    <div v-if="items.length" class="divide-y divide-[var(--border-subtle)]">
      <div
        v-for="item in items"
        :key="item.item_id"
        class="p-2.5 space-y-2"
        :data-testid="`evidence-item-${item.item_id}`"
      >
        <DfButton
          variant="ghost"
          size="sm"
          class="w-full !justify-between !px-1 !h-auto py-1 text-left"
          :aria-expanded="selectedItemId === item.item_id"
          @click="openItem(item.item_id)"
        >
          <span class="min-w-0 flex-1 text-left">
            <span class="block font-medium text-[var(--text-primary)] truncate">{{ item.title }}</span>
            <span v-if="item.source_location || item.source_round" class="block text-[11px] text-[var(--text-muted)] truncate font-normal">
              <span v-if="item.source_location">{{ item.source_location }}</span>
              <span v-if="item.source_location && item.source_round"> · </span>
              <span v-if="item.source_round">{{ t('investigationSourceRound', { round: item.source_round }) }}</span>
            </span>
          </span>
          <ChevronRight
            class="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-transform"
            :class="selectedItemId === item.item_id ? 'rotate-90' : ''"
          />
        </DfButton>

        <div v-if="selectedItem && selectedItem.item_id === item.item_id" class="space-y-2.5 pt-1.5 border-t border-[var(--border-subtle)]">
          <!-- Authorized facets only (never show locked placeholders or hidden counts). -->
          <div
            v-for="facet in item.facets"
            :key="facet.grant_id || facet.facet_id"
            class="space-y-0.5"
            :data-testid="`evidence-facet-${facet.facet_id}`"
          >
            <div class="flex items-center justify-between gap-2">
              <span class="font-semibold text-[var(--text-secondary)]">{{ facet.label }}</span>
              <span v-if="facet.acquisition_mode === 'shared_copy'" class="text-[10px] text-[var(--text-muted)]">
                {{ t('investigationCopyBadge') }}
              </span>
            </div>
            <p class="text-[var(--text-primary)] leading-relaxed whitespace-pre-wrap">{{ facet.text }}</p>
          </div>

          <!-- Operator-scoped private notes (visually separated from authoritative evidence). -->
          <div v-if="!readonly" class="pt-2 border-t border-[var(--border-subtle)] space-y-1.5">
            <div class="flex items-center justify-between gap-2">
              <span class="font-medium text-[var(--text-secondary)]">{{ t('investigationPrivateNotes') }}</span>
              <span class="text-[10px] text-[var(--text-muted)]">{{ t('investigationOnlyMe') }}</span>
            </div>
            <ul v-if="item.private_notes?.length" class="space-y-1">
              <li
                v-for="note in item.private_notes"
                :key="note.note_id"
                class="rounded-lg bg-[var(--bg-canvas)]/70 px-2.5 py-1.5 text-[var(--text-secondary)]"
              >
                {{ note.text }}
              </li>
            </ul>
            <form class="flex items-center gap-1.5" @submit.prevent="submitPrivateNote">
              <DfInput
                v-model="noteDraft"
                size="sm"
                class="flex-1"
                :placeholder="t('investigationNotePlaceholder')"
              />
              <DfButton type="submit" size="sm" variant="outline" :disabled="noteBusy || !noteDraft.trim()">
                {{ t('investigationSaveNote') }}
              </DfButton>
            </form>
          </div>

          <!-- Targeted copy share (inline, single-view preview -> explicit send). -->
          <div v-if="!readonly && recipients.length" class="pt-2 border-t border-[var(--border-subtle)] space-y-2">
            <div v-if="!shareOpen" class="flex items-center justify-end">
              <DfButton
                size="sm"
                variant="outline"
                data-testid="evidence-share-start"
                @click="startShare(item)"
              >
                <Share2 class="h-3.5 w-3.5 mr-1" />
                {{ t('investigationShareSelected') }}
              </DfButton>
            </div>

            <div v-else class="space-y-2 rounded-lg bg-[var(--bg-canvas)]/70 p-2.5" data-testid="evidence-share-flow">
              <div class="text-[11px] font-medium text-[var(--text-secondary)]">
                {{ t('investigationShareCopyHint') }}
              </div>
              <DfSelect
                v-model="shareRecipientUid"
                size="sm"
                :options="recipientOptions"
              />
              <div class="space-y-1">
                <label
                  v-for="facet in item.facets"
                  :key="facet.grant_id || facet.facet_id"
                  class="flex items-center gap-2 cursor-pointer text-[var(--text-primary)]"
                >
                  <input
                    type="checkbox"
                    :checked="shareFacetIds.includes(facet.facet_id)"
                    :data-testid="`share-facet-toggle-${facet.facet_id}`"
                    @change="toggleShareFacet(facet.facet_id)"
                  >
                  <span>{{ facet.label }}</span>
                </label>
              </div>

              <div v-if="previewMatchesSelection && sharePreview" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2 space-y-1" data-testid="evidence-share-preview">
                <div class="font-medium text-[var(--text-primary)]">
                  {{ t('investigationSharePreviewTitle', { name: sharePreview.recipient_name || '' }) }}
                </div>
                <div v-for="pf in sharePreview.facets" :key="pf.facet_id" class="text-[11px] text-[var(--text-secondary)]">
                  <strong>{{ pf.label }}:</strong> {{ pf.text }}
                </div>
                <div class="text-[10px] text-[var(--text-muted)]">{{ t('investigationShareExcludesNotes') }}</div>
              </div>

              <div v-if="shareStatus === 'sent' && lastSentRecipientName" class="text-[11px] text-[var(--success)]" data-testid="evidence-share-sent">
                {{ t('investigationShareSent', { name: lastSentRecipientName }) }}
              </div>
              <div v-else-if="shareStatus === 'error'" class="text-[11px] text-[var(--danger)]">
                {{ t('investigationShareFailed') }}
              </div>

              <div class="flex items-center justify-end gap-1.5 flex-wrap">
                <DfButton size="sm" variant="ghost" @click="clearShareState()">{{ t('cancel') }}</DfButton>
                <DfButton
                  v-if="!previewMatchesSelection"
                  size="sm"
                  variant="outline"
                  data-testid="evidence-share-preview-btn"
                  :disabled="shareBusy || !shareRecipientUid || !shareFacetIds.length"
                  @click="requestSharePreview"
                >
                  {{ t('investigationSharePreviewBtn') }}
                </DfButton>
                <DfButton
                  v-else
                  size="sm"
                  variant="primary"
                  data-testid="evidence-share-confirm-btn"
                  :disabled="shareBusy"
                  @click="confirmShare"
                >
                  {{ t('investigationShareSendBtn', { name: sharePreview?.recipient_name || '' }) }}
                </DfButton>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
