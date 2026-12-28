<script setup lang="ts">
import { computed } from 'vue'
import { Download, Edit3, ImagePlus, Share2, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import type { CharacterCard, RuleSummary } from '@/api/types'
import { useAppLocale, type AppLocale } from '@/lib/i18n'
import { resolveRuleTitleById } from '@/lib/ruleDisplay'
import { isNsfwCard } from './characterSchemaHelper'
import { cardId, cardTopStats, isCardShared, isPluginCard, type CardViewMode } from './characterCardList'

const props = defineProps<{
  card: CharacterCard
  viewMode: CardViewMode
  batchMode: boolean
  selected: boolean
  rules: RuleSummary[]
  locale: AppLocale
}>()

const emit = defineEmits<{
  'toggle-select': []
  'open-portrait': []
  'toggle-share': []
  edit: []
  export: []
  delete: []
}>()

const { t } = useAppLocale()
const stats = computed(() => cardTopStats(props.card, t))

function onCardClick() {
  if (props.batchMode) emit('toggle-select')
}
</script>

<template>
  <article
    class="rounded-xl border bg-[var(--bg-surface-1)] p-4 transition-colors"
    :class="[
      viewMode === 'list' ? 'flex flex-col sm:flex-row sm:items-center justify-between gap-4' : 'flex flex-col justify-between gap-3',
      selected ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/30' : 'border-[var(--border-subtle)] hover:border-[var(--accent-border)]',
    ]"
    @click="onCardClick"
  >
    <div class="flex items-start gap-3 min-w-0">
      <input v-if="batchMode" type="checkbox" :checked="selected" class="mt-1 accent-[var(--accent)]" @click.stop="emit('toggle-select')" />
      <button
        type="button"
        :title="t('portraitPicker')"
        class="group relative h-11 w-11 rounded-full overflow-hidden shrink-0 cursor-pointer hover:ring-2 hover:ring-[var(--accent-strong)] transition-all"
        @click.stop="emit('open-portrait')"
      >
        <PortraitImage
          :portrait="card.portrait"
          :rule-id="card.rule_id"
          :seed="cardId(card) || card.character_name"
          :name="card.character_name"
          :size="44"
        />
        <span class="absolute bottom-0 right-0 sm:inset-0 sm:bottom-auto sm:right-auto h-5 w-5 sm:h-auto sm:w-auto rounded-tl-lg sm:rounded-none bg-black/70 sm:bg-black/45 opacity-100 sm:opacity-0 sm:group-hover:opacity-100 transition-opacity grid place-items-center">
          <ImagePlus class="h-3 w-3 sm:h-4 sm:w-4 text-white" />
        </span>
      </button>
      <div class="min-w-0 flex-1 space-y-1.5">
        <div class="flex items-center gap-2 flex-wrap">
          <h3 class="text-[14.5px] font-bold text-[var(--text-primary)] truncate">{{ card.character_name }}</h3>
          <span v-if="isNsfwCard(card)" class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--danger-soft)] border border-[var(--danger)]/40 text-[var(--danger)] font-bold">
            {{ t('cardNsfwBadge') }}
          </span>
          <span v-if="card.card_preview?.level || card.level" class="text-[10.5px] px-1.5 py-0.5 rounded bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold">Lv.{{ card.card_preview?.level || card.level }}</span>
          <span v-if="isCardShared(card)" class="text-[10px] px-1.5 py-0.5 rounded bg-[var(--success)]/15 border border-[var(--success)]/40 text-[var(--success)] font-semibold">
            {{ t('cardSharedBadge') }}
          </span>
          <span v-if="card.rule_id" class="text-[10.5px] px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] text-[var(--text-secondary)] truncate max-w-[140px]">
            {{ resolveRuleTitleById(card.rule_id, rules, locale) }}
          </span>
        </div>
        <p class="text-[11.5px] text-[var(--text-muted)] truncate">
          {{ card.card_preview?.subtitle || [card.race, card.class].filter(Boolean).join(' · ') }}
        </p>
        <div v-if="stats.length" class="flex flex-wrap gap-1">
          <span v-for="st in stats" :key="st.label" class="px-1.5 py-0.5 rounded bg-[var(--bg-surface-2)] text-[10.5px] font-mono text-[var(--text-secondary)]">
            {{ st.label }} <strong class="text-[var(--accent-strong)]">{{ st.value }}</strong>
          </span>
        </div>
        <p v-if="viewMode === 'grid' && (card.card_preview?.tagline || card.background)" class="text-xs text-[var(--text-secondary)] line-clamp-2">
          {{ card.card_preview?.tagline || card.background }}
        </p>
      </div>
    </div>

    <div v-if="!batchMode" class="flex flex-wrap items-center gap-1.5 shrink-0" :class="viewMode === 'grid' ? 'pt-3 border-t border-[var(--border-subtle)] justify-end' : ''">
      <DfButton
        v-if="!isPluginCard(card)"
        size="xs"
        :variant="isCardShared(card) ? 'accent-soft' : 'outline'"
        :title="isCardShared(card) ? t('cardShareToggleOff') : t('cardShareToggleOn')"
        @click="emit('toggle-share')"
      >
        <Share2 class="h-3 w-3" /><span>{{ isCardShared(card) ? t('cardSharePublic') : t('cardSharePrivate') }}</span>
      </DfButton>
      <DfButton size="xs" @click="emit('edit')"><Edit3 class="h-3 w-3" /><span>{{ t('edit') }}</span></DfButton>
      <DfButton size="xs" variant="outline" @click="emit('export')"><Download class="h-3 w-3" /><span>{{ t('export') }}</span></DfButton>
      <DfButton size="xs" variant="danger" @click="emit('delete')"><Trash2 class="h-3 w-3" /><span>{{ t('delete') }}</span></DfButton>
    </div>
  </article>
</template>
