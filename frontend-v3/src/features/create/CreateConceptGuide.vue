<script setup lang="ts">
import { ref } from 'vue'
import { BookOpen, ChevronDown, ChevronUp, Compass, HelpCircle, ScrollText, Shield } from 'lucide-vue-next'
import { useAppLocale } from '@/lib/i18n'

const CONCEPT_KEY = 'diceframe:onboarding:create-concepts:v1'

const props = withDefaults(defineProps<{
  defaultOpen?: boolean
}>(), {
  defaultOpen: false,
})

const { t } = useAppLocale()

function readInitial(): boolean {
  try {
    const stored = localStorage.getItem(CONCEPT_KEY)
    if (stored === 'collapsed') return false
    if (stored === 'expanded') return true
  } catch { /* ignore */ }
  return props.defaultOpen
}

const open = ref(readInitial())

function toggle() {
  open.value = !open.value
  try {
    localStorage.setItem(CONCEPT_KEY, open.value ? 'expanded' : 'collapsed')
  } catch { /* ignore */ }
}

const items = [
  { id: 'world', icon: Compass, titleKey: 'conceptWorldTitle', descKey: 'conceptWorldDesc' },
  { id: 'rule', icon: Shield, titleKey: 'conceptRuleTitle', descKey: 'conceptRuleDesc' },
  { id: 'lorebook', icon: BookOpen, titleKey: 'conceptLorebookTitle', descKey: 'conceptLorebookDesc' },
  { id: 'adventure', icon: ScrollText, titleKey: 'conceptAdventureTitle', descKey: 'conceptAdventureDesc' },
] as const
</script>

<template>
  <section class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 overflow-hidden text-xs">
    <button
      type="button"
      class="w-full px-4 py-2.5 flex items-center justify-between gap-2 text-left hover:bg-[var(--bg-hover)] transition-colors cursor-pointer"
      @click="toggle"
    >
      <span class="inline-flex items-center gap-2 font-semibold text-[var(--accent-strong)] min-w-0">
        <HelpCircle class="h-4 w-4 shrink-0" />
        <span class="truncate">{{ t('conceptGuideToggle') }}</span>
      </span>
      <ChevronUp v-if="open" class="h-4 w-4 shrink-0 text-[var(--text-muted)]" />
      <ChevronDown v-else class="h-4 w-4 shrink-0 text-[var(--text-muted)]" />
    </button>

    <div v-if="open" class="px-4 pb-4 pt-2 border-t border-[var(--border-subtle)] space-y-3">
      <p class="text-[12px] font-semibold text-[var(--text-primary)] bg-[var(--accent-soft)]/45 border border-[var(--accent-border)]/60 rounded-xl px-3 py-2">
        {{ t('conceptFormulaBanner') }}
      </p>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        <div
          v-for="item in items"
          :key="item.id"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/85 p-3 space-y-1"
        >
          <div class="inline-flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
            <component :is="item.icon" class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
            <span>{{ t(item.titleKey) }}</span>
          </div>
          <p class="text-[11.5px] text-[var(--text-secondary)] leading-relaxed">{{ t(item.descKey) }}</p>
        </div>
      </div>

      <p class="text-[11px] text-[var(--text-muted)] leading-relaxed">{{ t('conceptMixExample') }}</p>
    </div>
  </section>
</template>
