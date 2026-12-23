<script setup lang="ts">
import {
  Link2, Play, Plus, RefreshCw, Sparkles, Upload,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import type { GameSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import type { ThemeMode } from '@/lib/theme'

const props = defineProps<{
  featuredGame: GameSummary | null
  mode: ThemeMode
  showEyebrow: boolean
  loginPreview: string
  gamesCount: number
  activeCount: number
  totalRounds: number
  gamesLoading: boolean
  settingsLoaded: boolean
  hasConfiguredProvider: boolean
  gameRound: (game: GameSummary) => number
  gameCover: (game: GameSummary) => string
}>()

const emit = defineEmits<{
  join: []
  import: []
  refresh: []
  create: []
  continue: [game: GameSummary]
  'quick-ai': []
  'ai-status': []
}>()

const { t } = useAppLocale()

function openContinue() {
  if (props.featuredGame) emit('continue', props.featuredGame)
}

function onAiStatusClick() {
  emit('ai-status')
}
</script>

<template>
  <!-- Cinematic Full-Bleed Hero Banner (Adaptive Dark Obsidian / Light Luminous Parchment) -->
  <section
    class="df-hero-frame df-corner-ornaments relative rounded-2xl overflow-hidden min-h-[240px] md:min-h-[262px] flex flex-col justify-between p-6 md:p-7"
    :class="mode === 'dark' ? 'df-on-media' : 'border border-[var(--border-default)]'"
  >
    <div
      class="pointer-events-none absolute inset-0 bg-cover bg-center scale-[1.02]"
      :style="{ backgroundImage: `url('${featuredGame ? gameCover(featuredGame) : loginPreview}')` }"
    />
    <div
      class="pointer-events-none absolute inset-0"
      :style="mode === 'dark'
        ? 'background: radial-gradient(circle at 78% 22%, var(--ambient-orb-1), transparent 52%), linear-gradient(102deg, rgba(7,10,18,0.94) 0%, rgba(11,16,28,0.74) 48%, rgba(7,10,18,0.4) 100%), linear-gradient(180deg, rgba(7,10,18,0.18) 0%, rgba(7,10,18,0.88) 100%);'
        : 'background: linear-gradient(102deg, rgba(252,249,243,0.95) 0%, rgba(250,246,238,0.84) 50%, rgba(248,244,235,0.42) 100%), linear-gradient(180deg, rgba(252,249,243,0.28) 0%, rgba(248,244,235,0.92) 100%);'"
    />
    <div v-if="mode === 'dark'" class="pointer-events-none df-ambient-glow df-starlight-dust absolute inset-0" />

    <!-- Top Hero Bar -->
    <div class="relative z-10 flex flex-wrap items-center justify-between gap-3">
      <div class="inline-flex items-center gap-2.5">
        <span v-if="showEyebrow" class="df-eyebrow">CAMPAIGN SANCTUARY</span>
        <span v-if="featuredGame" class="df-liquid-pill px-3 py-1 rounded-full text-[11.5px] font-medium text-[var(--accent-strong)]">
          {{ featuredGame.rule_name || featuredGame.rule_id }} · {{ t('roundLabel', { round: gameRound(featuredGame) }) }}
        </span>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <DfButton
          size="sm"
          variant="outline"
          :class="mode === 'dark' ? 'bg-black/45 text-slate-100 border-white/15 hover:text-white' : 'bg-white/80 text-[var(--text-primary)] border-[var(--border-default)] hover:bg-white'"
          @click="emit('join')"
        >
          <Link2 class="h-4 w-4" />
          <span>{{ t('joinFriend') }}</span>
        </DfButton>
        <DfButton
          size="sm"
          variant="outline"
          :class="mode === 'dark' ? 'bg-black/45 text-slate-100 border-white/15 hover:text-white' : 'bg-white/80 text-[var(--text-primary)] border-[var(--border-default)] hover:bg-white'"
          @click="emit('import')"
        >
          <Upload class="h-4 w-4" />
          <span>{{ t('importSave') }}</span>
        </DfButton>
        <DfButton
          size="sm"
          variant="outline"
          :class="mode === 'dark' ? 'bg-black/45 text-slate-100 border-white/15 hover:text-white' : 'bg-white/80 text-[var(--text-primary)] border-[var(--border-default)] hover:bg-white'"
          :loading="gamesLoading"
          @click="emit('refresh')"
        >
          <RefreshCw class="h-4 w-4" />
          <span>{{ t('refresh') }}</span>
        </DfButton>
      </div>
    </div>

    <!-- Main Hero Content & Stats -->
    <div class="relative z-10 flex flex-col lg:flex-row lg:items-end justify-between gap-5 pt-6">
      <div class="max-w-2xl space-y-3">
        <h1
          class="df-display text-[30px] md:text-[36px] font-bold leading-tight drop-shadow-sm"
          :class="mode === 'dark' ? 'text-white' : 'text-[var(--text-primary)]'"
        >
          {{ featuredGame ? (featuredGame.world_name || featuredGame.game_key) : t('welcomeHeroTitle') }}
        </h1>
        <p
          class="text-[15px] leading-relaxed line-clamp-2"
          :class="mode === 'dark' ? 'text-slate-200/90' : 'text-[var(--text-secondary)]'"
        >
          {{ featuredGame ? (featuredGame.last_recap || featuredGame.scene || t('overviewSubtitle')) : t('welcomeHeroDesc') }}
        </p>
        <!-- Party Preview Strip when available -->
        <div v-if="featuredGame?.party_preview?.length" class="flex items-center gap-2 pt-0.5">
          <div class="flex -space-x-2">
            <PortraitImage
              v-for="(m, idx) in featuredGame.party_preview.slice(0, 4)"
              :key="m.user_id || idx"
              :portrait="m.portrait"
              :rule-id="featuredGame.rule_id"
              :seed="m.user_id || m.character_name"
              :name="m.character_name"
              :size="28"
              class="ring-1 ring-[var(--accent-border)]"
            />
          </div>
          <span class="text-xs truncate" :class="mode === 'dark' ? 'text-slate-200/85' : 'text-[var(--text-secondary)]'">
            {{ featuredGame.party_preview.map(m => m.character_name).filter(Boolean).join(' · ') }}
          </span>
        </div>

        <div class="flex flex-wrap items-center gap-3 pt-2.5">
          <DfButton v-if="featuredGame" variant="primary" size="lg" @click="openContinue">
            <Play class="h-4 w-4" />
            <span>{{ t('continueAdventure') }}</span>
          </DfButton>
          <DfButton
            :variant="featuredGame ? 'outline' : 'primary'"
            size="lg"
            :class="featuredGame
              ? (mode === 'dark'
                ? 'bg-black/50 text-slate-100 border-white/25 hover:bg-black/70 hover:text-white hover:border-[var(--accent-strong)]'
                : 'bg-white/85 text-[var(--text-primary)] border-[var(--border-default)] hover:bg-white hover:border-[var(--accent-strong)]')
              : ''"
            @click="emit('create')"
          >
            <Plus class="h-4 w-4" />
            <span>{{ t('createNewGame') }}</span>
          </DfButton>
          <DfButton v-if="settingsLoaded && !hasConfiguredProvider" variant="accent-soft" size="lg" @click="emit('quick-ai')">
            <Sparkles class="h-4 w-4" />
            <span>{{ t('quickAiSetup') }}</span>
          </DfButton>
        </div>
      </div>

      <!-- Liquid Glass Telemetry Strip -->
      <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 shrink-0">
        <div class="df-liquid-pill rounded-2xl px-4 py-3 min-w-[108px]">
          <div class="text-[11px] uppercase tracking-wider" :class="mode === 'dark' ? 'text-slate-200/80' : 'text-[var(--text-muted)]'">{{ t('statsCampaigns') }}</div>
          <div class="df-display text-2xl font-bold tabular-nums mt-0.5" :class="mode === 'dark' ? 'df-illuminated-text' : 'text-[var(--text-primary)]'">{{ gamesCount }}</div>
        </div>
        <div class="df-liquid-pill rounded-2xl px-4 py-3 min-w-[108px]">
          <div class="text-[11px] uppercase tracking-wider" :class="mode === 'dark' ? 'text-slate-200/80' : 'text-[var(--text-muted)]'">{{ t('statsActive') }}</div>
          <div class="df-display text-2xl font-bold tabular-nums mt-0.5" :class="mode === 'dark' ? 'text-emerald-300' : 'text-emerald-700'">{{ activeCount }}</div>
        </div>
        <div class="df-liquid-pill rounded-2xl px-4 py-3 min-w-[108px]">
          <div class="text-[11px] uppercase tracking-wider" :class="mode === 'dark' ? 'text-slate-200/80' : 'text-[var(--text-muted)]'">{{ t('statsTotalRounds') }}</div>
          <div class="df-display text-2xl font-bold text-[var(--accent-strong)] tabular-nums mt-0.5">{{ totalRounds }}</div>
        </div>
        <button
          type="button"
          class="df-liquid-pill rounded-2xl hover:border-[var(--accent-strong)] px-4 py-3 min-w-[122px] text-left cursor-pointer transition-colors"
          @click="onAiStatusClick"
        >
          <div class="text-[11px] uppercase tracking-wider" :class="mode === 'dark' ? 'text-slate-200/80' : 'text-[var(--text-muted)]'">{{ t('statsAiStatus') }}</div>
          <div v-if="settingsLoaded" class="text-sm font-bold mt-1.5 inline-flex items-center gap-1.5" :class="hasConfiguredProvider ? (mode === 'dark' ? 'text-emerald-300' : 'text-emerald-700') : 'text-[var(--accent-strong)]'">
            <span class="h-2 w-2 rounded-full" :class="hasConfiguredProvider ? 'bg-emerald-500' : 'bg-[var(--accent-strong)]'" />
            <span>{{ hasConfiguredProvider ? t('ready') : t('unconfigured') }}</span>
          </div>
          <div v-else class="mt-2 h-4 w-14 rounded bg-[var(--bg-surface-3)]/80 animate-pulse" />
        </button>
      </div>
    </div>
  </section>
</template>
