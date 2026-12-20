<script setup lang="ts">
import { FileCode2, FilePlus2, Hammer, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

defineProps<{
  files: Array<{ path: string; content: string }>
  selectedPath: string
  recentlyUpdated: ReadonlySet<string>
  disabled?: boolean
}>()

const emit = defineEmits<{
  select: [path: string]
  create: []
  delete: [path: string]
}>()

const { t } = useAppLocale()
</script>

<template>
  <section class="lg:w-[220px] shrink-0 flex flex-col min-h-0 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/95 overflow-hidden">
    <div class="shrink-0 px-3 py-2.5 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2 bg-[var(--bg-surface-2)]/40">
      <h3 class="text-xs font-semibold text-[var(--text-secondary)]">
        {{ t('creatorFilesTitle') }} ({{ files.length }})
      </h3>
      <DfButton size="xs" variant="outline" :disabled="disabled" :title="t('creatorAddFileTitle')" @click="emit('create')">
        <FilePlus2 class="h-3.5 w-3.5" />
      </DfButton>
    </div>

    <div class="flex-1 min-h-0 overflow-y-auto p-2 space-y-0.5 max-h-60 lg:max-h-none">
      <div v-if="!files.length" class="py-8 text-center text-xs text-[var(--text-muted)]">
        <Hammer class="h-6 w-6 mx-auto mb-2 text-[var(--accent-strong)]" />
        {{ t('noResults') }}
      </div>
      <div
        v-for="f in files"
        :key="f.path"
        class="group flex items-center gap-1 rounded-lg pr-1"
        :class="selectedPath === f.path
          ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold'
          : 'text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]'"
      >
        <button
          type="button"
          class="flex-1 min-w-0 flex items-center gap-2 px-2 py-1.5 text-xs text-left truncate cursor-pointer"
          @click="emit('select', f.path)"
        >
          <FileCode2 class="h-3.5 w-3.5 shrink-0" />
          <span class="truncate">{{ f.path }}</span>
          <span
            v-if="recentlyUpdated.has(f.path)"
            class="ml-auto h-2 w-2 rounded-full bg-[var(--success)] shrink-0"
            :title="t('creatorAiUpdatedBadge')"
          />
        </button>
        <button
          v-if="f.path !== 'plugin.json'"
          type="button"
          class="h-6 w-6 rounded grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] opacity-0 group-hover:opacity-100 focus:opacity-100 cursor-pointer shrink-0"
          :title="t('delete')"
          @click.stop="emit('delete', f.path)"
        >
          <Trash2 class="h-3 w-3" />
        </button>
      </div>
    </div>
  </section>
</template>
