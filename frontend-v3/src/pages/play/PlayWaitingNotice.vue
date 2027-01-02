<script setup lang="ts">
import { computed } from 'vue'
import { Hourglass } from 'lucide-vue-next'
import type { GameDetail } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{ game: GameDetail | null }>()
const { t, locale } = useAppLocale()

const notice = computed(() => {
  const game = props.game
  const turn = game?.multiplayer
  if (!game || game.solo_mode || game.viewer?.kind === 'outsider' || !turn?.waiting_players?.length) return ''
  if (game.state !== 'active_action' || (turn.state && turn.state !== game.state)) return ''
  if ((turn.player_count ?? 0) < 2 || game.pending_player_roll || game.last_round_failure) return ''
  if (game.pending_luck_decisions?.length || game.pending_push_decisions?.length) return ''

  // Only the server knows which seats still block the round. The selected seat may belong to someone else.
  const names = turn.waiting_players.map(player => {
    if (game.viewer?.uid && player.user_id === game.viewer.uid) return t('you')
    const name = player.character_name?.trim()
    return name && name !== player.user_id ? name : t('player')
  })
  return t('waitingPlayersNotice', { names: new Intl.ListFormat(locale.value).format(names) })
})
</script>

<template>
  <div v-if="notice" role="status" aria-atomic="true" class="shrink-0 px-3 pt-2 md:px-5">
    <div class="mx-auto flex max-w-[840px] items-start gap-2 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3 py-2 text-xs leading-5 text-[var(--text-primary)]">
      <Hourglass aria-hidden="true" class="mt-0.5 size-4 shrink-0 text-[var(--accent-strong)]" />
      <span class="min-w-0 max-h-20 overflow-y-auto [overflow-wrap:anywhere]">{{ notice }}</span>
    </div>
  </div>
</template>
