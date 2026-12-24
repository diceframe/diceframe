<script setup lang="ts">
import { ref } from 'vue'
import { ScrollText } from 'lucide-vue-next'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import { formatCombatEventSummary } from './combatSupport'

withDefaults(defineProps<{
  events: JsonRecord[]
  fullscreen?: boolean
}>(), {
  fullscreen: false,
})

const { t } = useAppLocale()
const expanded = ref(false)
</script>

<template>
  <div v-if="events.length && fullscreen" class="pointer-events-auto">
    <button
      type="button"
      class="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-[var(--border-default)] bg-[var(--glass-bg-strong)] backdrop-blur-xl text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
      @click="expanded = !expanded"
    >
      <ScrollText class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
      <span>{{ t('combatRecentEvents') }} ({{ events.length }})</span>
    </button>
    <div
      v-if="expanded"
      class="mt-1.5 rounded-xl border border-[var(--border-default)] bg-[var(--glass-bg-strong)] backdrop-blur-xl p-2.5 space-y-1 max-h-44 overflow-y-auto"
    >
      <div v-for="(ev, idx) in events" :key="String(ev.event_id || idx)" class="text-[11px] text-[var(--text-secondary)]">
        {{ ev.actor_name ? `${ev.actor_name} · ` : '' }}{{ formatCombatEventSummary(ev, t) }}
      </div>
    </div>
  </div>

  <div
    v-else-if="events.length"
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3 space-y-1"
  >
    <div class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
      {{ t('combatRecentEvents') }}
    </div>
    <div v-for="(ev, idx) in events" :key="String(ev.event_id || idx)" class="text-xs text-[var(--text-secondary)] truncate">
      {{ ev.actor_name ? `${ev.actor_name} · ` : '' }}{{ formatCombatEventSummary(ev, t) }}
    </div>
  </div>
</template>

<style scoped>
</style>
