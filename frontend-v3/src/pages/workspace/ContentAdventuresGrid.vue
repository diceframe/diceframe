<script setup lang="ts">
import { Copy, Download, Edit3, Play, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfMoreMenu from '@/components/ui/DfMoreMenu.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  adventures: Array<Record<string, unknown>>
  loading: boolean
}>()

const emit = defineEmits<{
  launch: [adv: Record<string, unknown>]
  edit: [adv: Record<string, unknown>]
  copy: [id: string]
  download: [id: string, name: string]
  remove: [id: string, name: string]
}>()

const { t } = useAppLocale()

function adventureLabel(adv: Record<string, unknown>): string {
  return String(adv.title || adv.name || adv.id || adv.adventure_id || '')
}

function adventureMoreItems(adv: Record<string, unknown>): DfMoreMenuItem[] {
  const id = String(adv.id || adv.adventure_id || '')
  const label = adventureLabel(adv)
  return [
    { id: 'copy', label: t('copyAdventure'), icon: Copy, onSelect: () => emit('copy', id) },
    { id: 'download', label: t('download'), icon: Download, onSelect: () => emit('download', id, label) },
    { id: 'delete', label: t('delete'), icon: Trash2, danger: true, dividerBefore: true, onSelect: () => emit('remove', id, label) },
  ]
}
</script>

<template>
  <!-- ADVENTURES DIRECTORY WITH DIRECT LAUNCH + 4-TAB EDITOR -->
  <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
    <div v-if="!props.loading && !props.adventures.length" class="col-span-full df-glass-panel rounded-2xl py-16 text-center text-xs text-[var(--text-muted)]">{{ t('noResults') }}</div>
    <article v-for="adv in props.adventures" :key="String(adv.id || adv.adventure_id)" class="df-glass-panel rounded-2xl p-5 flex flex-col justify-between gap-4 hover:border-[var(--accent-border)] transition-colors">
      <div class="space-y-2">
        <div class="flex flex-wrap items-center gap-2">
          <h3 class="df-display text-base font-bold text-[var(--text-primary)]">{{ adv.title || adv.name || adv.id }}</h3>
          <span v-if="adv.required_rule_id" class="px-2 py-0.5 rounded-md bg-[var(--warning-soft)] text-[10.5px] font-medium text-[var(--warning)]">
            {{ t('createAdventureRequiredRule', { rule: String(adv.required_rule_name || adv.required_rule_id) }) }}
          </span>
        </div>
        <p class="text-xs text-[var(--text-secondary)] line-clamp-3">{{ adv.description || adv.summary || t('noDescription') }}</p>
      </div>
      <div class="flex flex-wrap items-center justify-between gap-1.5 pt-3 border-t border-[var(--border-subtle)]">
        <DfButton size="xs" variant="primary" @click="emit('launch', adv)"><Play class="h-3 w-3" /><span>{{ t('startAdventure') }}</span></DfButton>
        <div class="flex items-center gap-1">
          <DfButton size="xs" variant="outline" :title="`${t('edit')} ${adventureLabel(adv)}`" :aria-label="`${t('edit')} ${adventureLabel(adv)}`" @click="emit('edit', adv)"><Edit3 class="h-3.5 w-3.5" /><span>{{ t('edit') }}</span></DfButton>
          <DfMoreMenu :items="adventureMoreItems(adv)" size="xs" icon-only width="w-40" />
        </div>
      </div>
    </article>
  </div>
</template>
