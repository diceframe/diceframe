<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Backpack, BookOpen, Flame, Pencil, Shield, Sparkles, UserRound } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfTabs, { type DfTabItem } from '@/components/ui/DfTabs.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import HonorBadgePin from '@/components/common/HonorBadgePin.vue'
import RestAndAdvancementPanel from '@/features/rulesets/RestAndAdvancementPanel.vue'
import type { GameDetail, PlayerSeat } from '@/api/types'
import { useAttrLabelPref } from '@/composables/useAttrLabelPref'
import { useAppLocale } from '@/lib/i18n'
import { buildFullDossierModel } from './fullDossierModel'
import DossierOverviewTab from './dossier/DossierOverviewTab.vue'
import DossierBuildTab from './dossier/DossierBuildTab.vue'
import DossierSpellsTab from './dossier/DossierSpellsTab.vue'
import DossierProfileTab from './dossier/DossierProfileTab.vue'

const props = withDefaults(defineProps<{
  open: boolean
  gameKey: string
  game: GameDetail | null
  player: PlayerSeat | null
  ruleAttrs?: Array<Record<string, unknown>>
  activeUserId: string
  isGm: boolean
  readonly?: boolean
}>(), {
  readonly: false,
})

const emit = defineEmits<{
  close: []
  edit: [player: PlayerSeat]
  refresh: []
}>()

const { locale, t } = useAppLocale()
const { preferEnglishAttr } = useAttrLabelPref()

const activeTab = ref<string>('overview')

const model = computed(() => {
  if (!props.player || !props.game) return null
  return buildFullDossierModel(props.player, props.game, t, {
    ruleAttrs: props.ruleAttrs,
    preferEnglish: preferEnglishAttr.value,
    locale: locale.value,
  })
})

const canEdit = computed(() => !props.readonly && Boolean(
  props.player && (props.isGm || props.player.user_id === props.activeUserId),
))

const tabs = computed<DfTabItem[]>(() => {
  const m = model.value
  if (!m) return []
  const list: DfTabItem[] = [
    { id: 'overview', label: t('dossierTabOverview'), icon: Shield },
    { id: 'build', label: t('dossierTabBuild'), icon: Backpack },
  ]
  if (m.spellcasting.hasSpells) {
    list.push({ id: 'spells', label: t('dossierTabSpells'), icon: Sparkles })
  }
  if (m.isAuthoritative && props.gameKey && canEdit.value) {
    list.push({ id: 'rest', label: t('dossierTabRest'), icon: Flame })
  }
  list.push({ id: 'profile', label: t('dossierTabProfile'), icon: UserRound })
  return list
})

watch(
  () => [props.open, props.player?.user_id] as const,
  ([open]) => {
    if (open) activeTab.value = 'overview'
  },
)

watch(tabs, (items) => {
  if (items.length && !items.some(item => item.id === activeTab.value)) {
    activeTab.value = items[0]!.id
  }
})
</script>

<template>
  <DfModal
    :open="open && Boolean(player && model)"
    :title="t('dossierFullTitle')"
    width="max-w-4xl"
    @close="emit('close')"
  >
    <div v-if="player && game && model" class="space-y-4 md:max-h-[76vh] flex flex-col min-h-0" data-testid="character-full-dossier-modal">
      <!-- Hero Identity Bar -->
      <header class="shrink-0 flex flex-wrap items-center gap-3.5 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 p-3.5">
        <PortraitImage
          :portrait="player.character_sheet?.portrait"
          :rule-id="game.rule_id"
          :seed="player.user_id"
          :name="player.character_name"
          :size="64"
          class="shrink-0 rounded-xl border border-[var(--accent-border)]/70"
        />
        <div class="min-w-0 flex-1 space-y-1">
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="df-display text-lg font-bold text-[var(--text-primary)] truncate">{{ player.character_name }}</h3>
            <HonorBadgePin :size="20" clickable :instance-id="`full-dossier-${player.user_id}`" />
            <span
              v-if="model.level !== null"
              class="px-2 py-0.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-soft)]/50 text-[11px] font-mono font-semibold text-[var(--accent-strong)]"
            >
              {{ t('levelLabel') }} {{ model.level }}
            </span>
          </div>
          <p v-if="model.subtitleParts.length" class="text-xs text-[var(--text-secondary)] truncate">
            {{ model.subtitleParts.join(' · ') }}
          </p>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          <DfButton v-if="canEdit" size="sm" variant="accent-soft" @click="emit('edit', player)">
            <Pencil class="h-3.5 w-3.5" />{{ t('editCharacterSheet') }}
          </DfButton>
        </div>
      </header>

      <!-- Tabs Bar -->
      <div class="shrink-0 flex items-center justify-between gap-2 overflow-x-auto">
        <DfTabs v-model="activeTab" :items="tabs" size="sm" />
        <span class="hidden sm:inline-flex items-center gap-1 text-[11px] text-[var(--text-muted)] shrink-0">
          <BookOpen class="h-3.5 w-3.5" />{{ game.rule_name || game.rule_id }}
        </span>
      </div>

      <!-- Tab Body -->
      <div class="flex-1 min-h-0 md:overflow-y-auto pr-1">
        <DossierOverviewTab v-if="activeTab === 'overview'" :key="player.user_id" :model="model" />
        <DossierBuildTab v-else-if="activeTab === 'build'" :key="player.user_id" :model="model" />
        <DossierSpellsTab v-else-if="activeTab === 'spells'" :spellcasting="model.spellcasting" />
        <RestAndAdvancementPanel
          v-else-if="activeTab === 'rest'"
          :game-key="gameKey"
          :rule-id="String(game.rule_id || '')"
          :players="[player]"
          :active-user-id="player.user_id"
          :is-gm="isGm"
          @refresh="emit('refresh')"
        />
        <DossierProfileTab
          v-else-if="activeTab === 'profile'"
          :profile="model.profile"
          :can-edit="canEdit"
          @edit="emit('edit', player)"
        />
      </div>
    </div>
  </DfModal>
</template>
