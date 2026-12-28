<script setup lang="ts">
import { computed } from 'vue'
import { Compass, FolderSearch, Sliders, User, Users } from 'lucide-vue-next'
import type { PlaySidebarTab } from '@/features/play/usePlayInvestigation'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{ isGm: boolean; isMdUp: boolean; hasInvestigation: boolean }>()
const activeTab = defineModel<PlaySidebarTab>('activeTab', { required: true })
const sidebarOpen = defineModel<boolean>('sidebarOpen', { required: true })
const mobileDrawerOpen = defineModel<boolean>('mobileDrawerOpen', { required: true })
const unreadTableTalk = defineModel<number>('unreadTableTalk', { required: true })
const { t } = useAppLocale()
const isOpen = computed(() => props.isMdUp ? sidebarOpen.value : mobileDrawerOpen.value)

const navTabs = computed(() => {
  const base = [
    { id: 'character' as const, label: t('character'), icon: User },
    { id: 'party' as const, label: t('party'), icon: Users },
    { id: 'scene' as const, label: t('scene'), icon: Compass },
    ...(props.hasInvestigation ? [{ id: 'investigation' as const, label: t('playInvestigationTab'), icon: FolderSearch }] : []),
  ]
  return props.isGm ? [...base, { id: 'gm' as const, label: t('gmWorkbenchTab'), icon: Sliders }] : base
})

function toggle(tab: PlaySidebarTab) {
  const opening = !isOpen.value || activeTab.value !== tab
  if (props.isMdUp) sidebarOpen.value = opening
  else mobileDrawerOpen.value = opening
  if (!opening) return
  activeTab.value = tab
  if (tab === 'party') unreadTableTalk.value = 0
}
</script>

<template>
  <nav data-guide-target="play-rail" class="hidden md:flex w-14 shrink-0 border-x border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] backdrop-blur-xl flex-col items-center py-2.5 gap-1.5 select-none">
    <button
      v-for="tab in navTabs"
      :key="tab.id"
      type="button"
      :title="tab.label"
      :data-testid="tab.id === 'investigation' ? 'investigation-tab' : undefined"
      class="relative w-12 py-1.5 px-0.5 rounded-xl flex flex-col items-center justify-center gap-0.5 transition-colors cursor-pointer border"
      :class="isOpen && activeTab === tab.id
        ? 'bg-[var(--bg-active)] border-[var(--accent-border)] text-[var(--accent-strong)]'
        : 'border-transparent text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)]'"
      :aria-pressed="isOpen && activeTab === tab.id"
      @click="toggle(tab.id)"
    >
      <span v-if="tab.id === 'party' && unreadTableTalk > 0" class="absolute top-1 right-1.5 h-2 w-2 rounded-full bg-[var(--danger)]" />
      <component :is="tab.icon" class="h-[17px] w-[17px]" />
      <span class="text-[9.5px] leading-none truncate max-w-[44px]">{{ tab.label }}</span>
    </button>
  </nav>
</template>
