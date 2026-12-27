<script setup lang="ts">
import { computed } from 'vue'
import { SplitSquareHorizontal, Users } from 'lucide-vue-next'
import PartyMemberMenu from './PartyMemberMenu.vue'
import InteractivePuzzlePanel from './InteractivePuzzlePanel.vue'
import InvestigationEvidencePanel from './InvestigationEvidencePanel.vue'
import PartySplitPanel from './PartySplitPanel.vue'
import PersonalPerceptionBanner from './PersonalPerceptionBanner.vue'
import PlayTableTalkSection from './PlayTableTalkSection.vue'
import TableClocksAndClues from './TableClocksAndClues.vue'
import { resolveRulesetUi } from '@/features/rulesets/uiRegistry'
import type { PlayViewerQuery } from '@/api/modules/games'
import type { GameDetail, PlayerSeat, PrivateMessage } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { playerColorStyle } from '@/utils/playerColor'
import './playChronicle.css'

const props = withDefaults(defineProps<{
  game: GameDetail
  players: PlayerSeat[]
  privateMessages: PrivateMessage[]
  gameKey: string
  partySplitOpposite: boolean
  viewerQuery?: PlayViewerQuery
  tableTalkVersion?: number
  activeUserId?: string
  isGm?: boolean
  readonly?: boolean
  busy?: boolean
}>(), {
  isGm: false,
  readonly: false,
  busy: false,
})

const emit = defineEmits<{
  'toggle-party-split': []
  'copy-seat-link': [uid: string]
  'open-edit-char': [player: PlayerSeat]
  'set-player-away': [uid: string, away: boolean]
  'set-player-control': [uid: string, mode: 'ai' | 'human']
  'kick-player': [uid: string]
  refresh: []
}>()

const { t } = useAppLocale()

function ratio(cur?: number, max?: number): number {
  const c = Number(cur ?? 0)
  const m = Number(max ?? 0)
  if (m <= 0) return 100
  return Math.max(0, Math.min(100, Math.round((c / m) * 100)))
}

function extractUidSet(raw: unknown): Set<string> {
  const out = new Set<string>()
  if (!Array.isArray(raw)) return out
  for (const item of raw) {
    if (typeof item === 'string' && item.trim()) {
      out.add(item.trim())
    } else if (item && typeof item === 'object') {
      const uid = String((item as Record<string, unknown>).user_id || '').trim()
      if (uid) out.add(uid)
    }
  }
  return out
}

const awayPlayerIds = computed(() => extractUidSet(props.game.multiplayer?.away_players))
const submittedPlayerIds = computed(() => {
  const out = extractUidSet(props.game.multiplayer?.submitted_actions)
  for (const uid of extractUidSet(props.game.multiplayer?.ready_players)) out.add(uid)
  return out
})
const waitingPlayerIds = computed(() => extractUidSet(props.game.multiplayer?.waiting_players))

function isAway(player: PlayerSeat): boolean {
  if (awayPlayerIds.value.has(player.user_id)) return true
  const rec = player as unknown as Record<string, unknown>
  return Boolean(rec.away || rec.is_away || (player.control as Record<string, unknown> | undefined)?.away)
}

function turnActionState(player: PlayerSeat): 'acted' | 'waiting' | '' {
  if (isAway(player)) return ''
  if (submittedPlayerIds.value.has(player.user_id) || player.has_acted || player.acted) return 'acted'
  if (waitingPlayerIds.value.has(player.user_id)) return 'waiting'
  return ''
}

const gmTitle = computed(() => props.game.gm_title || 'GM')
const rulesetSidebarStatusPanel = computed(() => {
  const runtimeId = String((props.game.ruleset_runtime as Record<string, unknown> | undefined)?.id || '')
  return resolveRulesetUi(runtimeId, String(props.game.rule_id || ''))?.sidebarStatusPanel ?? null
})
</script>

<template>
  <div class="flex items-center justify-between gap-2 pb-2.5 border-b border-[var(--border-subtle)]">
    <span class="text-xs font-semibold text-[var(--text-secondary)] inline-flex items-center gap-1.5">
      <Users class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
      {{ t('party') }} ({{ players.length }})
    </span>
    <button type="button" class="hidden lg:inline-flex h-7 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] items-center gap-1 cursor-pointer" @click="emit('toggle-party-split')">
      <SplitSquareHorizontal class="h-3.5 w-3.5" />
      <span>{{ partySplitOpposite ? t('dockBack') : t('splitToOppositeSide') }}</span>
    </button>
  </div>

  <div class="space-y-2.5">
    <article
      v-for="p in players"
      :key="p.user_id"
      :style="playerColorStyle(p.user_id, players)"
      class="df-party-card rounded-xl border bg-[var(--bg-surface-2)]/70 p-3 space-y-2 transition-colors"
    >
      <div class="flex items-center justify-between gap-2">
        <div class="min-w-0">
          <strong class="flex items-center gap-2 df-display text-[14px] font-bold text-[var(--text-primary)] truncate">
            <span class="truncate">{{ p.character_name }}</span>
          </strong>
          <span class="text-[11px] text-[var(--text-muted)] truncate">
            {{ game.table_surface?.actor_summaries?.[p.user_id]?.subtitle || [p.character_sheet?.race, p.character_sheet?.class].filter(Boolean).join(' · ') }}
          </span>
        </div>
        <div class="flex items-center gap-1 shrink-0">
          <span v-if="isAway(p)" class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--warning-soft)] text-[var(--warning)] font-semibold">{{ t('away') }}</span>
          <span
            v-else-if="turnActionState(p) === 'acted'"
            data-testid="party-member-acted"
            class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--success-soft)] text-[var(--success)] font-semibold"
          >{{ t('acted') }}</span>
          <span
            v-else-if="turnActionState(p) === 'waiting'"
            data-testid="party-member-waiting"
            class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--bg-surface-3)] text-[var(--text-muted)] font-medium"
          >{{ t('waitingAction') }}</span>
          <span v-if="p.control?.mode && p.control.mode !== 'human'" class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--info-soft)] text-[var(--info)] font-mono uppercase">{{ p.control.mode }}</span>
          <span v-if="p.character_sheet?.level" class="text-[10.5px] px-2 py-0.5 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold">Lv.{{ p.character_sheet.level }}</span>
          <PartyMemberMenu
            :player="p"
            :is-gm="isGm"
            :current-user-id="activeUserId"
            :gm-uid="game.gm_uid"
            :member-count="players.length"
            :away="isAway(p)"
            :busy="busy"
            @copy-link="emit('copy-seat-link', $event)"
            @edit="emit('open-edit-char', $event)"
            @set-away="(uid, val) => emit('set-player-away', uid, val)"
            @set-control="(uid, mode) => emit('set-player-control', uid, mode)"
            @kick="emit('kick-player', $event)"
          />
        </div>
      </div>
      <div v-if="p.character_sheet?.max_hp" class="flex items-center gap-2 text-[11px]">
        <div class="flex-1 h-1.5 rounded-full bg-[var(--bg-canvas)]/80 overflow-hidden">
          <div class="h-full rounded-full bg-[var(--success)]" :style="{ width: `${ratio(p.character_sheet.hp, p.character_sheet.max_hp)}%` }" />
        </div>
        <span class="font-mono text-[var(--text-muted)] tabular-nums">{{ p.character_sheet.hp }}/{{ p.character_sheet.max_hp }}</span>
      </div>
    </article>
  </div>

  <!-- Rule-neutral Split-Party Clocks & Remote Messaging (renders nothing when together) -->
  <PartySplitPanel
    :game-key="gameKey"
    :players="players"
    :active-user-id="activeUserId"
    :viewer-query="viewerQuery"
    :refresh-version="tableTalkVersion"
    :readonly="readonly"
  />

  <!-- Rule-neutral Personal Perception Overlay (renders nothing when empty) -->
  <PersonalPerceptionBanner
    :game-key="gameKey"
    :active-user-id="activeUserId"
    :viewer-query="viewerQuery"
    :refresh-version="tableTalkVersion"
    :readonly="readonly"
  />

  <!-- Ruleset-registered Sidebar Status Panel (only when bound runtime registers one) -->
  <component
    :is="rulesetSidebarStatusPanel"
    v-if="rulesetSidebarStatusPanel"
    :game-key="gameKey"
    :active-user-id="activeUserId"
    :viewer-query="viewerQuery"
    :refresh-version="tableTalkVersion"
    enabled
  />

  <!-- Server-authorized Investigation Evidence (renders nothing when empty) -->
  <InvestigationEvidencePanel
    :game-key="gameKey"
    :active-user-id="activeUserId"
    :viewer-query="viewerQuery"
    :refresh-version="tableTalkVersion"
    :readonly="readonly"
  />

  <!-- Declarative Interactive Puzzles & Personal Epilogue (epilogue also reachable in finale/ended rooms) -->
  <InteractivePuzzlePanel
    :game-key="gameKey"
    :players="players"
    :active-user-id="activeUserId"
    :viewer-query="viewerQuery"
    :refresh-version="tableTalkVersion"
    :readonly="readonly"
    :show-epilogue-standalone="['preparing_finale', 'ended', 'archived'].includes(String(game.state || ''))"
  />

  <!-- Table Talk & Private Notes (migrated cleanly from retired PlayTableHubModal) -->
  <PlayTableTalkSection
    :game-key="gameKey"
    :players="players"
    :private-messages="privateMessages"
    :gm-title="gmTitle"
    :is-gm="isGm"
    :active-user-id="activeUserId"
    :viewer-query="viewerQuery"
    :readonly="readonly"
    :refresh-version="tableTalkVersion"
    @refresh="emit('refresh')"
  />

  <!-- Progress Clocks & Clue Board (P2-08) -->
  <TableClocksAndClues :game-key="gameKey" :readonly="readonly" />

  <!-- NPC Bonds -->
  <div v-if="game.bonds?.length" class="space-y-2 pt-3 border-t border-[var(--border-subtle)]">
    <h4 class="text-xs font-semibold text-[var(--text-secondary)]">NPC ({{ game.bonds.length }})</h4>
    <div v-for="(b, i) in game.bonds" :key="i" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-3 py-2 text-xs flex items-center justify-between gap-2">
      <span class="font-medium text-[var(--text-primary)] truncate">{{ b.subject || b.name }}</span>
      <span class="px-2 py-0.5 rounded bg-[var(--accent-soft)] text-[10.5px] text-[var(--accent-strong)] shrink-0">{{ b.tier }}</span>
    </div>
  </div>
</template>
