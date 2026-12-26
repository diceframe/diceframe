<script setup lang="ts">
import { Users, X } from 'lucide-vue-next'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { playerColorStyle } from '@/utils/playerColor'
import './playChronicle.css'

defineProps<{
  players: PlayerSeat[]
  dockSide: 'left' | 'right'
}>()

const emit = defineEmits<{ close: [] }>()
const { t } = useAppLocale()
</script>

<template>
  <aside
    class="hidden lg:flex w-[272px] shrink-0 flex-col min-h-0 bg-[var(--glass-bg)] backdrop-blur-xl border-[var(--border-subtle)]"
    :class="dockSide === 'left' ? 'border-l' : 'border-r'"
  >
    <div class="h-11 px-4 shrink-0 border-b border-[var(--border-subtle)] flex items-center justify-between">
      <span class="text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
        <Users class="h-3.5 w-3.5" />{{ t('party') }} ({{ players.length }})
      </span>
      <button type="button" class="h-6 w-6 rounded grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" @click="emit('close')" :aria-label="t('close')">
        <X class="h-3.5 w-3.5" />
      </button>
    </div>
    <div class="p-3 space-y-2.5 overflow-y-auto flex-1 min-h-0">
      <article
        v-for="p in players"
        :key="p.user_id"
        :style="playerColorStyle(p.user_id, players)"
        class="df-party-card rounded-xl border bg-[var(--bg-surface-2)]/75 p-3 space-y-1.5 transition-colors"
      >
        <div class="flex items-center justify-between gap-2">
          <strong class="flex items-center gap-2 df-display text-sm font-bold text-[var(--text-primary)] truncate">
            <span class="df-player-dot" aria-hidden="true" />
            <span class="truncate">{{ p.character_name }}</span>
          </strong>
          <span v-if="p.character_sheet?.level" class="text-[10.5px] text-[var(--accent-strong)] font-semibold">Lv.{{ p.character_sheet.level }}</span>
        </div>
        <p v-if="p.character_sheet?.max_hp" class="text-[11px] font-mono text-[var(--text-muted)]">HP {{ p.character_sheet.hp }} / {{ p.character_sheet.max_hp }}</p>
      </article>
    </div>
  </aside>
</template>
