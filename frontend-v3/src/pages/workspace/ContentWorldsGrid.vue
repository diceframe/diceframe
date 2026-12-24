<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { Compass, Copy, Edit3, Play, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  worlds: WorldSummary[]
}>()

const emit = defineEmits<{
  edit: [world: WorldSummary]
  clone: [id: string]
  remove: [id: string, name: string]
  launch: [world: WorldSummary]
}>()

const { t } = useAppLocale()

function worldLabel(w: WorldSummary): string {
  return String(w.name || w.world_name || w.id || w.world_id || '')
}
</script>

<template>
  <!-- WORLDS GALLERY WITH FULL CRUD -->
  <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
    <article v-for="w in props.worlds" :key="w.id || w.world_id" class="df-glass-panel rounded-2xl p-5 flex flex-col justify-between gap-4 hover:border-[var(--accent-border)] transition-colors">
      <div class="space-y-2">
        <div class="flex items-center gap-2"><Compass class="h-4 w-4 text-[var(--accent-strong)] shrink-0" /><h3 class="df-display text-[17px] font-bold text-[var(--text-primary)]">{{ w.name || w.world_name || w.id }}</h3></div>
        <p class="text-xs text-[var(--text-secondary)] line-clamp-3 leading-relaxed">{{ w.description || t('noDescription') }}</p>
      </div>
      <div class="flex items-center justify-between pt-3 border-t border-[var(--border-subtle)]">
        <div class="flex items-center gap-1">
          <DfButton size="xs" variant="ghost" :title="`${t('edit')} ${worldLabel(w)}`" :aria-label="`${t('edit')} ${worldLabel(w)}`" @click="emit('edit', w)"><Edit3 class="h-3.5 w-3.5" /></DfButton>
          <DfButton size="xs" variant="ghost" :title="`${t('copy')} ${worldLabel(w)}`" :aria-label="`${t('copy')} ${worldLabel(w)}`" @click="emit('clone', String(w.id || w.world_id))"><Copy class="h-3.5 w-3.5" /></DfButton>
          <DfButton size="xs" variant="ghost" :title="`${t('delete')} ${worldLabel(w)}`" :aria-label="`${t('delete')} ${worldLabel(w)}`" @click="emit('remove', String(w.id || w.world_id), String(w.name || w.id))"><Trash2 class="h-3.5 w-3.5 text-[var(--danger)]" /></DfButton>
        </div>
        <div class="flex items-center gap-2">
          <RouterLink :to="{ name: 'lorebook', query: { world: w.id || w.world_id } }" class="text-xs font-semibold text-[var(--accent-strong)] hover:underline">{{ t('lorebook') }} →</RouterLink>
          <DfButton size="xs" variant="accent-soft" @click="emit('launch', w)"><Play class="h-3 w-3" /><span>{{ t('startAdventure') }}</span></DfButton>
        </div>
      </div>
    </article>
  </div>
</template>
