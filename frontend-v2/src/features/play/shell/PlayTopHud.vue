<script setup lang="ts">
import { computed } from 'vue'
import { ArrowLeft, Film, HelpCircle, Palette } from 'lucide-vue-next'
import type { GameDetail, Player, RuleMeta, RulesetGameplayView, TableTurnStripItem } from '@/api/types'
import { UI_LOCALES, uiLocaleLabel, type Locale } from '@/i18n'
import { useLocale } from '@/composables/useLocale'
import PortraitImage from '@/components/PortraitImage.vue'
import ThemeToggle from '@/components/ThemeToggle.vue'

const props = defineProps<{
  detail?: GameDetail | null
  players: Player[]
  ruleMeta?: RuleMeta | null
  gameplay?: RulesetGameplayView | null
  actorId: string
  isPlayer: boolean
  isGm: boolean
  loading: boolean
  roleLabel: string
  tableMode: string
  pendingEconomyCount: number
  hasPendingPay: boolean
  cinemaMode: boolean
  cinemaLabel: string
  cinemaToggleTitle: string
}>()

const emit = defineEmits<{
  back: []
  reopenEconomy: []
  createCharacter: []
  localeChange: [locale: Locale]
  toggleCinema: []
  openHelp: []
  openTheme: []
}>()

const { locale, t } = useLocale()

const turnStrip = computed<TableTurnStripItem[]>(() => {
  const combat = props.gameplay?.combat
  const playerMap = new Map(props.players.map(p => [p.user_id, p]))
  if (combat && combat.status === 'active' && combat.initiative?.length) {
    const actorMap = new Map((combat.actors || []).map(a => [a.actor_id, a]))
    return combat.initiative.slice(0, 8).map((id) => {
      const player = playerMap.get(id)
      const combatActor = actorMap.get(id)
      return {
        id,
        name: player?.character_name || combatActor?.name || id,
        portrait: player?.character_sheet?.portrait || null,
        kind: player ? 'player' : 'npc',
        state: combat.current_actor_id === id ? 'active' : 'waiting',
        is_self: id === props.actorId,
      }
    })
  }
  const projected = props.detail?.table_surface?.turn_strip
  if (projected?.length) return projected.slice(0, 8)
  return props.players.slice(0, 8).map(player => ({
    id: player.user_id,
    name: player.character_name || player.user_id,
    portrait: player.character_sheet?.portrait || null,
    kind: 'player',
    state: 'waiting',
    is_self: player.user_id === props.actorId,
  }))
})

const roundNumber = computed(() => {
  const combatRound = props.gameplay?.combat?.status === 'active' ? props.gameplay.combat.round : 0
  return combatRound || props.detail?.round_number || 0
})

function onLocaleSelect(event: Event) {
  emit('localeChange', (event.target as HTMLSelectElement).value as Locale)
}
</script>

<template>
  <header class="topbar play-hud df-play-hud" data-testid="play-top-hud">
    <div class="play-hud-main df-play-hud__left">
      <button
        v-if="!props.isPlayer"
        type="button"
        class="df-medallion df-play-hud__back"
        data-df-ui="button"
        :title="t('backToOverview')"
        :aria-label="t('backToOverview')"
        @click="emit('back')"
      >
        <ArrowLeft :size="15" />
      </button>
      <div class="play-titleblock df-play-hud__titleblock">
        <span class="play-eyebrow">{{ props.roleLabel }} · {{ props.tableMode }}</span>
        <h1 class="df-play-hud__title">{{ props.detail?.world_name || 'DiceFrame' }}</h1>
      </div>
    </div>

    <div v-if="turnStrip.length" class="df-play-hud__strip" :aria-label="t('playTurnStripAria')">
      <span v-if="roundNumber > 0" class="df-play-hud__round">
        {{ t('roundLabel', { round: roundNumber }) }}
      </span>
      <ul class="df-play-hud__portraits">
        <li
          v-for="actor in turnStrip"
          :key="actor.id"
          class="df-play-hud__actor"
          :class="[`is-${actor.state}`, { 'is-self': actor.is_self }]"
          :title="actor.name"
        >
          <span class="df-play-hud__avatar-ring">
            <PortraitImage
              :portrait="actor.portrait"
              :rule-id="props.ruleMeta?.rule_id"
              :seed="actor.id"
              :name="actor.name"
              :size="actor.state === 'active' ? 32 : 26"
            />
          </span>
          <span class="df-play-hud__actor-name">{{ actor.name }}</span>
        </li>
      </ul>
    </div>

    <div class="toolbar play-toolbar df-play-hud__actions">
      <span v-if="props.loading" class="busy">{{ t('updating') }}</span>
      <button
        v-if="props.pendingEconomyCount && !props.hasPendingPay"
        type="button"
        class="play-economy-pending"
        @click="emit('reopenEconomy')"
      >
        {{ t('economyPendingAction', { count: props.pendingEconomyCount }) }}
      </button>
      <button
        v-if="props.isGm && !props.players.length"
        type="button"
        class="play-economy-pending"
        @click="emit('createCharacter')"
      >
        {{ t('createCharacterAndEnter') }}
      </button>
      <label v-if="props.isPlayer" class="locale-select play-locale-select">
        <span>{{ t('language') }}</span>
        <select :value="locale" @change="onLocaleSelect">
          <option v-for="code in UI_LOCALES" :key="code" :value="code">{{ uiLocaleLabel(code) }}</option>
        </select>
      </label>

      <button
        type="button"
        class="df-medallion df-play-hud__action"
        :class="{ 'is-active': props.cinemaMode }"
        data-df-ui="button"
        data-testid="play-cinema-toggle"
        :aria-pressed="props.cinemaMode"
        :title="props.cinemaToggleTitle"
        :aria-label="props.cinemaLabel"
        @click="emit('toggleCinema')"
      >
        <Film :size="15" />
      </button>

      <button
        type="button"
        class="df-medallion df-play-hud__action"
        data-df-ui="button"
        data-testid="play-theme-toggle"
        :title="t('openAppearancePanel')"
        :aria-label="t('openAppearancePanel')"
        @click="emit('openTheme')"
      >
        <Palette :size="15" />
      </button>

      <button
        type="button"
        class="df-medallion df-play-hud__action play-help-action"
        data-df-ui="button"
        data-testid="play-help-toggle"
        :title="t('help')"
        :aria-label="t('help')"
        @click="emit('openHelp')"
      >
        <HelpCircle :size="15" />
      </button>

      <ThemeToggle v-if="props.isPlayer" />
    </div>
  </header>
</template>

<style scoped>
.df-play-hud {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  align-items: center;
  gap: 10px;
  min-height: 54px;
  padding: 6px 14px;
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--df-surface-2) 92%, var(--df-canvas)),
    color-mix(in srgb, var(--df-surface-1) 88%, var(--df-canvas))
  );
  border-bottom: 1px solid var(--df-border-soft);
  backdrop-filter: blur(10px);
}

.df-play-hud__left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.df-play-hud__back {
  flex: none;
  width: 32px;
  height: 32px;
  cursor: pointer;
}

.df-play-hud__titleblock {
  min-width: 0;
}

.df-play-hud__title {
  margin: 0;
  font-family: var(--df-font-title);
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--df-accent-strong);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.df-play-hud__strip {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.df-play-hud__round {
  font-family: var(--df-font-title);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--df-accent);
  white-space: nowrap;
}

.df-play-hud__portraits {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.df-play-hud__actor {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 1px;
  max-width: 52px;
}

.df-play-hud__avatar-ring {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 2px;
  border-radius: 999px;
  border: 1.5px solid var(--df-border-soft);
  background: var(--df-control-bg);
  transition: border-color 180ms ease, box-shadow 200ms ease, transform 200ms ease;
}

.df-play-hud__actor.is-active .df-play-hud__avatar-ring {
  border-color: var(--df-accent-strong);
  box-shadow:
    0 0 0 2px color-mix(in srgb, var(--df-accent) 28%, transparent),
    0 0 14px color-mix(in srgb, var(--df-accent) 46%, transparent);
}

.df-play-hud__actor.is-submitted .df-play-hud__avatar-ring {
  border-color: var(--df-success-strong);
}

.df-play-hud__actor.is-away .df-play-hud__avatar-ring {
  opacity: 0.52;
}

.df-play-hud__actor-name {
  max-width: 48px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 9.5px;
  color: var(--df-text-muted);
}

.df-play-hud__actor.is-active .df-play-hud__actor-name,
.df-play-hud__actor.is-self .df-play-hud__actor-name {
  color: var(--df-accent-strong);
  font-weight: 700;
}

.df-play-hud__actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 7px;
  min-width: 0;
}

.df-play-hud__action {
  width: 32px;
  height: 32px;
  cursor: pointer;
}

.df-play-hud__action.is-active {
  border-color: var(--df-accent-strong);
  box-shadow: 0 0 12px color-mix(in srgb, var(--df-accent) 36%, transparent);
}

@media (max-width: 1080px) {
  .df-play-hud {
    grid-template-columns: minmax(0, 1fr) auto;
  }
  .df-play-hud__strip {
    display: none;
  }
}

@media (max-width: 640px) {
  .df-play-hud {
    padding: 6px 10px;
  }
  .df-play-hud__title {
    font-size: 14.5px;
  }
}
</style>
