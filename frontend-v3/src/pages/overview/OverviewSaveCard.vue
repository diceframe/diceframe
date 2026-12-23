<script setup lang="ts">
import { LogIn, MoreHorizontal, Users } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfMoreMenu from '@/components/ui/DfMoreMenu.vue'
import type { DfMoreMenuItem } from '@/components/ui/moreMenu'
import PortraitImage from '@/components/PortraitImage.vue'
import type { GameSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import type { ThemeMode } from '@/lib/theme'

const props = defineProps<{
  game: GameSummary
  layout: 'grid' | 'list'
  mode: ThemeMode
  selected: boolean
  batchMode: boolean
  paused: boolean
  stateText: string
  sceneText: string
  coverUrl: string
  round: number
  moreItems: DfMoreMenuItem[]
}>()

const emit = defineEmits<{
  enter: []
  'toggle-select': []
}>()

const { t } = useAppLocale()

function onCardClick() {
  if (props.batchMode) emit('toggle-select')
  else emit('enter')
}
</script>

<template>
  <!-- GRID MODE: Poster-Grade Full-Bleed Artwork Card (Adaptive Dark Obsidian / Light Luminous Parchment) -->
  <article
    v-if="layout === 'grid'"
    class="group relative rounded-2xl border bg-[var(--bg-surface-1)] min-h-[244px] flex flex-col justify-between p-5 transition-all hover:-translate-y-0.5 hover:shadow-2xl cursor-pointer"
    :class="[
      mode === 'dark' ? 'df-on-media' : '',
      selected
        ? 'border-[var(--accent-strong)] ring-2 ring-[var(--accent-soft)]'
        : 'border-[var(--border-subtle)] hover:border-[var(--accent-border)]',
    ]"
    @click="onCardClick"
  >
    <div class="pointer-events-none absolute inset-0 rounded-2xl overflow-hidden">
      <div class="absolute inset-0 bg-cover bg-center transition-transform duration-500 group-hover:scale-105" :style="{ backgroundImage: `url('${coverUrl}')` }" />
      <div
        class="absolute inset-0"
        :style="mode === 'dark'
          ? 'background: linear-gradient(180deg, rgba(8,11,19,0.48) 0%, rgba(8,11,19,0.72) 48%, rgba(8,11,19,0.96) 100%);'
          : 'background: linear-gradient(180deg, rgba(252,249,243,0.38) 0%, rgba(250,246,238,0.82) 46%, rgba(248,244,235,0.97) 100%);'"
      />
    </div>

    <div class="relative z-10 flex items-center justify-between gap-2">
      <div class="flex items-center gap-2 min-w-0">
        <input v-if="batchMode" type="checkbox" :checked="selected" class="accent-[var(--accent)]" @click.stop="emit('toggle-select')" />
        <span
          class="inline-flex items-center px-2.5 py-0.5 rounded-md backdrop-blur-md border text-[11px] font-medium truncate max-w-[210px]"
          :class="mode === 'dark'
            ? 'bg-black/55 border-white/14 text-slate-200'
            : 'bg-white/82 border-[var(--border-default)] text-[var(--text-primary)]'"
        >
          {{ game.rule_name || game.rule_id || game.game_key }}
        </span>
      </div>
      <div class="flex items-center gap-1.5" @click.stop>
        <span
          class="inline-flex items-center px-2.5 py-0.5 rounded-md text-[11px] font-medium border"
          :class="paused
            ? (mode === 'dark' ? 'bg-black/55 border-white/14 text-slate-300' : 'bg-white/82 border-[var(--border-default)] text-[var(--text-secondary)]')
            : (mode === 'dark' ? 'bg-emerald-500/20 border-emerald-400/35 text-emerald-300' : 'bg-emerald-100/90 border-emerald-500/40 text-emerald-800')"
        >
          {{ stateText }}
        </span>

        <DfMoreMenu :items="moreItems" width="w-52">
          <template #trigger>
            <button
              :aria-label="t('moreActions')"
              type="button"
              class="h-7 w-7 rounded-md border grid place-items-center cursor-pointer"
              :class="mode === 'dark'
                ? 'bg-black/55 border-white/15 text-slate-200 hover:bg-black/80'
                : 'bg-white/85 border-[var(--border-default)] text-[var(--text-primary)] hover:bg-white'"
            >
              <MoreHorizontal class="h-4 w-4" />
            </button>
          </template>
          <div v-if="game.total_llm_calls || game.total_tokens || game.seed_code" class="mt-1 pt-1.5 px-2.5 border-t border-[var(--border-subtle)] text-[10.5px] font-mono text-[var(--text-muted)] space-y-0.5">
            <div>LLM {{ game.total_llm_calls || 0 }} · Token {{ game.total_tokens || 0 }}</div>
            <div v-if="game.seed_code" class="truncate">{{ game.seed_code }}</div>
          </div>
        </DfMoreMenu>
      </div>
    </div>

    <div class="relative z-10 space-y-3 pt-10">
      <div>
        <h2
          class="df-display text-[19px] font-bold leading-snug line-clamp-1 group-hover:text-[var(--accent-strong)] transition-colors"
          :class="mode === 'dark' ? 'text-white' : 'text-[var(--text-primary)]'"
        >
          {{ game.world_name || game.game_key }}
        </h2>
        <p class="text-[12.5px] line-clamp-2 mt-1" :class="mode === 'dark' ? 'text-slate-300/85' : 'text-[var(--text-secondary)]'">
          {{ sceneText }}
        </p>
      </div>
      <div class="flex items-center justify-between gap-2 pt-1">
        <div class="flex items-center gap-3 text-[12px] tabular-nums" :class="mode === 'dark' ? 'text-slate-300/85' : 'text-[var(--text-secondary)]'">
          <span>{{ t('roundLabel', { round }) }}</span>
          <span class="inline-flex items-center gap-1">
            <Users class="h-3.5 w-3.5" />
            {{ game.player_count ?? game.party_preview?.length ?? 0 }}/{{ game.max_players || 6 }}
          </span>
          <span v-if="game.party_preview?.length" class="inline-flex -space-x-1.5 ml-1">
            <PortraitImage
              v-for="(m, idx) in game.party_preview.slice(0, 3)"
              :key="m.user_id || idx"
              :portrait="m.portrait"
              :rule-id="game.rule_id"
              :seed="m.user_id || m.character_name"
              :name="m.character_name"
              :size="22"
              class="ring-1 ring-[var(--accent-border)]"
            />
          </span>
        </div>
        <DfButton size="sm" variant="primary" @click.stop="emit('enter')">
          <span>{{ t('enterGame') }}</span>
          <LogIn class="h-3.5 w-3.5" />
        </DfButton>
      </div>
    </div>
  </article>

  <!-- LIST MODE: Full-bleed horizontal banner card (Adaptive Dark/Light + Portraits + Telemetry) -->
  <article
    v-else
    class="group relative rounded-2xl border bg-[var(--bg-surface-1)] px-5 py-4 flex flex-wrap sm:flex-nowrap items-center justify-between gap-4 transition-all cursor-pointer"
    :class="[
      mode === 'dark' ? 'df-on-media' : '',
      selected
        ? 'border-[var(--accent-strong)] ring-2 ring-[var(--accent-soft)]'
        : 'border-[var(--border-subtle)] hover:border-[var(--accent-border)]',
    ]"
    @click="onCardClick"
  >
    <div class="pointer-events-none absolute inset-0 rounded-2xl overflow-hidden">
      <div class="absolute inset-0 bg-cover bg-center" :class="mode === 'dark' ? 'opacity-75' : 'opacity-45'" :style="{ backgroundImage: `url('${coverUrl}')` }" />
      <div
        class="absolute inset-0"
        :style="mode === 'dark'
          ? 'background: linear-gradient(90deg, rgba(8,11,19,0.96) 0%, rgba(8,11,19,0.82) 52%, rgba(8,11,19,0.58) 100%);'
          : 'background: linear-gradient(90deg, rgba(252,249,243,0.97) 0%, rgba(250,246,238,0.90) 56%, rgba(248,244,235,0.68) 100%);'"
      />
    </div>

    <div class="relative z-10 min-w-0 flex-1 flex items-center gap-3">
      <input v-if="batchMode" type="checkbox" :checked="selected" class="accent-[var(--accent)] shrink-0" @click.stop="emit('toggle-select')" />
      <div class="min-w-0 flex-1 space-y-1">
        <h2 class="df-display text-[17px] font-bold truncate group-hover:text-[var(--accent-strong)]" :class="mode === 'dark' ? 'text-white' : 'text-[var(--text-primary)]'">{{ game.world_name || game.game_key }}</h2>
        <p class="text-[12.5px] truncate" :class="mode === 'dark' ? 'text-slate-300/80' : 'text-[var(--text-secondary)]'">{{ sceneText }}</p>
        <div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] tabular-nums" :class="mode === 'dark' ? 'text-slate-300/75' : 'text-[var(--text-muted)]'">
          <span>{{ t('roundLabel', { round }) }}</span>
          <span class="inline-flex items-center gap-1"><Users class="h-3 w-3" />{{ game.player_count ?? game.party_preview?.length ?? 0 }}/{{ game.max_players || 6 }}</span>
          <span v-if="game.party_preview?.length" class="inline-flex -space-x-1.5">
            <PortraitImage v-for="(m, idx) in game.party_preview.slice(0, 3)" :key="m.user_id || idx" :portrait="m.portrait" :rule-id="game.rule_id" :seed="m.user_id || m.character_name" :name="m.character_name" :size="20" class="ring-1 ring-[var(--accent-border)]" />
          </span>
          <span v-if="game.total_llm_calls || game.total_tokens" class="font-mono text-[10.5px]">{{ t('llmCallsLabel') }} {{ game.total_llm_calls || 0 }} · {{ t('tokensLabel') }} {{ game.total_tokens || 0 }}</span>
          <span v-if="game.seed_code" class="font-mono text-[10.5px] truncate max-w-[140px]">{{ t('seed') }} {{ game.seed_code }}</span>
        </div>
      </div>
    </div>

    <div class="relative z-10 flex items-center gap-2 shrink-0" @click.stop>
      <span class="hidden md:inline-flex items-center px-2.5 h-7 rounded-md border text-[11.5px]" :class="mode === 'dark' ? 'bg-black/55 border-white/14 text-slate-200' : 'bg-white/85 border-[var(--border-default)] text-[var(--text-primary)]'">
        {{ game.rule_name || game.rule_id || game.game_key }}
      </span>
      <span
        class="inline-flex items-center px-2.5 h-7 rounded-md text-[11.5px] border"
        :class="paused
          ? (mode === 'dark' ? 'bg-black/55 border-white/14 text-slate-300' : 'bg-white/85 border-[var(--border-default)] text-[var(--text-secondary)]')
          : (mode === 'dark' ? 'bg-emerald-500/20 border-emerald-400/35 text-emerald-300' : 'bg-emerald-100/90 border-emerald-500/40 text-emerald-800')"
      >
        {{ stateText }}
      </span>
      <DfButton size="sm" variant="primary" @click="emit('enter')"><span>{{ t('enterGame') }}</span><LogIn class="h-3.5 w-3.5" /></DfButton>
      <DfMoreMenu :items="moreItems" width="w-48">
        <template #trigger>
          <button type="button" :aria-label="t('moreActions')" class="h-8 w-8 rounded-lg border grid place-items-center cursor-pointer" :class="mode === 'dark' ? 'bg-black/55 border-white/15 text-slate-200 hover:bg-black/80' : 'bg-white/85 border-[var(--border-default)] text-[var(--text-primary)] hover:bg-white'">
            <MoreHorizontal class="h-4 w-4" />
          </button>
        </template>
      </DfMoreMenu>
    </div>
  </article>
</template>
