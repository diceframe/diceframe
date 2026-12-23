<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { ArrowRight, BookOpen, Globe, Hammer, Package, Play, ScrollText, Users } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { LorebookCard, WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import type { ContentLibraryTab } from './useContentPages'

const props = defineProps<{
  libraryTab: ContentLibraryTab
  worlds: WorldSummary[]
  adventures: Array<Record<string, unknown>>
  modules: Array<Record<string, unknown>>
  lorebooks: LorebookCard[]
  filteredAdventures: Array<Record<string, unknown>>
  filteredWorlds: WorldSummary[]
  filteredModules: Array<Record<string, unknown>>
}>()

const emit = defineEmits<{
  'launch-adventure': [adv: Record<string, unknown>]
  'launch-world': [world: WorldSummary]
}>()

const { t } = useAppLocale()
</script>

<template>
  <!-- LIBRARY HUB -->
  <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
    <RouterLink to="/worlds" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><Globe class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('worldsTitle') }}</h3><p class="text-xs text-[var(--text-muted)]">{{ props.worlds.length }}</p></RouterLink>
    <RouterLink to="/adventures" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><ScrollText class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('adventuresLibrary') }}</h3><p class="text-xs text-[var(--text-muted)]">{{ props.adventures.length }}</p></RouterLink>
    <RouterLink to="/modules" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><Package class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('modulesLibrary') }}</h3><p class="text-xs text-[var(--text-muted)]">{{ props.modules.length }}</p></RouterLink>
    <RouterLink to="/lorebook" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><BookOpen class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('lorebook') }}</h3><p class="text-xs text-[var(--text-muted)]">{{ props.lorebooks.length }}</p></RouterLink>
    <RouterLink to="/characters" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><Users class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('characterManagement') }}</h3><p class="text-xs text-[var(--text-muted)] inline-flex items-center gap-1">{{ t('open') }} <ArrowRight class="h-3 w-3" /></p></RouterLink>
    <RouterLink to="/creator" class="df-glass-panel rounded-2xl p-4 hover:border-[var(--accent-border)] transition-all space-y-1.5"><Hammer class="h-5 w-5 text-[var(--accent-strong)]" /><h3 class="df-display text-sm font-bold">{{ t('creatorStudio') }}</h3><p class="text-xs text-[var(--text-muted)] inline-flex items-center gap-1">{{ t('open') }} <ArrowRight class="h-3 w-3" /></p></RouterLink>
  </div>

  <section v-if="props.libraryTab === 'all' || props.libraryTab === 'adventures'" class="space-y-3">
    <div class="flex items-center justify-between"><h2 class="df-display text-base font-bold">{{ t('adventuresLibrary') }} ({{ props.filteredAdventures.length }})</h2><RouterLink to="/adventures" class="text-xs text-[var(--accent-strong)] hover:underline">{{ t('open') }} →</RouterLink></div>
    <div class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
      <article v-for="adv in props.filteredAdventures.slice(0, 6)" :key="String(adv.id || adv.adventure_id)" class="df-glass-panel rounded-2xl p-4 flex flex-col justify-between gap-3">
        <div><strong class="block text-sm font-bold">{{ adv.title || adv.name || adv.id }}</strong><p class="text-xs text-[var(--text-muted)] line-clamp-2 mt-1">{{ adv.description || adv.summary }}</p></div>
        <DfButton size="xs" variant="primary" @click="emit('launch-adventure', adv)"><Play class="h-3 w-3" /><span>{{ t('startAdventure') }}</span></DfButton>
      </article>
    </div>
  </section>

  <section v-if="props.libraryTab === 'all' || props.libraryTab === 'worlds'" class="space-y-3">
    <div class="flex items-center justify-between"><h2 class="df-display text-base font-bold">{{ t('worldsTitle') }} ({{ props.filteredWorlds.length }})</h2><RouterLink to="/worlds" class="text-xs text-[var(--accent-strong)] hover:underline inline-flex items-center gap-1">{{ t('manageAndEdit') }} →</RouterLink></div>
    <div class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
      <article v-for="w in props.filteredWorlds.slice(0, 6)" :key="w.id || w.world_id" class="df-glass-panel rounded-2xl p-4 flex flex-col justify-between gap-2.5">
        <div class="space-y-1">
          <strong class="block text-sm font-bold text-[var(--text-primary)]">{{ w.name || w.world_name || w.id }}</strong>
          <p class="text-xs text-[var(--text-muted)] line-clamp-2">{{ w.description || t('noDescription') }}</p>
        </div>
        <div class="flex items-center justify-between pt-2 border-t border-[var(--border-subtle)]">
          <RouterLink :to="{ name: 'lorebook', query: { world: w.id || w.world_id } }" class="text-[11.5px] font-medium text-[var(--accent-strong)] hover:underline">{{ t('lorebook') }} →</RouterLink>
          <DfButton size="xs" variant="accent-soft" @click="emit('launch-world', w)"><Play class="h-3 w-3" /><span>{{ t('startAdventure') }}</span></DfButton>
        </div>
      </article>
    </div>
  </section>

  <section v-if="props.libraryTab === 'lorebooks'" class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
    <RouterLink v-for="b in props.lorebooks" :key="b.id" to="/lorebook" class="df-glass-panel rounded-2xl p-4 space-y-1 hover:border-[var(--accent-border)]">
      <strong class="block text-sm font-bold">{{ b.name }}</strong>
      <span class="text-xs text-[var(--text-muted)]">{{ b.id }}</span>
    </RouterLink>
  </section>

  <section v-if="props.libraryTab === 'modules'" class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
    <RouterLink v-for="mod in props.filteredModules" :key="String(mod.id || mod.module_id)" :to="{ name: 'module-detail', params: { moduleId: String(mod.id || mod.module_id) } }" class="df-glass-panel rounded-2xl p-4 space-y-1 hover:border-[var(--accent-border)]">
      <strong class="block text-sm font-bold">{{ mod.name || mod.title || mod.id }}</strong>
      <p class="text-xs text-[var(--text-muted)] line-clamp-2">{{ mod.description }}</p>
    </RouterLink>
  </section>
</template>
