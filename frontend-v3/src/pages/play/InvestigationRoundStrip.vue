<script setup lang="ts">
import { ref } from 'vue'
import { ChevronRight, FileText } from 'lucide-vue-next'
import type { InvestigationItemView } from '@/api/modules/investigation'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  items: InvestigationItemView[]
}>()

const { t } = useAppLocale()
const expandedIds = ref<Record<string, boolean>>({})

function isExpanded(itemId: string): boolean {
  return Boolean(expandedIds.value[itemId])
}

function toggleItem(itemId: string) {
  expandedIds.value = {
    ...expandedIds.value,
    [itemId]: !expandedIds.value[itemId],
  }
}
</script>

<template>
  <!-- 04-UX.md §2A: Subtle tucked-in discovery slip below narrative passage; authorized items only. -->
  <div v-if="items.length" class="space-y-1.5" data-testid="investigation-round-strip">
    <div
      v-for="item in items"
      :key="item.item_id"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 px-3 py-1.5 text-xs"
      :data-testid="`round-evidence-${item.item_id}`"
    >
      <div class="flex items-center justify-between gap-2">
        <div class="min-w-0 flex-1 flex items-center gap-2 truncate">
          <FileText class="h-3.5 w-3.5 shrink-0 text-[var(--accent-strong)]" />
          <span class="font-medium text-[var(--text-primary)] truncate">{{ item.title }}</span>
          <span v-if="item.source_location" class="text-[11px] text-[var(--text-muted)] truncate">
            · {{ item.source_location }}
          </span>
        </div>
        <DfButton
          variant="ghost"
          size="sm"
          class="shrink-0 !h-7 !px-2 text-[11.5px] text-[var(--accent-strong)]"
          :aria-expanded="isExpanded(item.item_id)"
          :data-testid="`round-evidence-toggle-${item.item_id}`"
          @click="toggleItem(item.item_id)"
        >
          <span>{{ isExpanded(item.item_id) ? t('investigationCollapse') : t('investigationInspect') }}</span>
          <ChevronRight
            class="h-3.5 w-3.5 transition-transform"
            :class="isExpanded(item.item_id) ? 'rotate-90' : ''"
          />
        </DfButton>
      </div>

      <div
        v-if="isExpanded(item.item_id)"
        class="mt-2 pt-2 border-t border-[var(--border-subtle)]/70 space-y-2"
        :data-testid="`round-evidence-body-${item.item_id}`"
      >
        <div
          v-for="facet in item.facets"
          :key="facet.grant_id || facet.facet_id"
          class="space-y-0.5"
          :data-testid="`round-evidence-facet-${facet.facet_id}`"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="font-semibold text-[var(--text-secondary)]">{{ facet.label }}</span>
            <span v-if="facet.acquisition_mode === 'shared_copy'" class="text-[10px] text-[var(--text-muted)]">
              {{ t('investigationCopyBadge') }}
            </span>
          </div>
          <p class="text-[var(--text-primary)] leading-relaxed whitespace-pre-wrap">{{ facet.text }}</p>
        </div>
      </div>
    </div>
  </div>
</template>
