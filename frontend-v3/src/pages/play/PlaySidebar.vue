<script setup lang="ts">
import type { PlaySidebarTab } from '@/features/play/usePlayInvestigation'
import InteractivePuzzlePanel from './InteractivePuzzlePanel.vue'
import InvestigationEvidencePanel from './InvestigationEvidencePanel.vue'
import PersonalPerceptionBanner from './PersonalPerceptionBanner.vue'
import { resolveRulesetUi } from '@/features/rulesets/uiRegistry'
import { computed, ref, watch } from 'vue'
import type { RulesetGameplayScene } from '@/features/rulesets/contracts/playContract'
import PlayGmWorkbenchTab from './PlayGmWorkbenchTab.vue'
import PlayPaymentHistoryModal from '@/features/play-panels/PlayPaymentHistoryModal.vue'
import PlaySidebarCharacterTab from './PlaySidebarCharacterTab.vue'
import PlaySidebarPartyTab from './PlaySidebarPartyTab.vue'
import PlaySidebarSceneTab from './PlaySidebarSceneTab.vue'
import { gamesApi } from '@/api/endpoints'
import { resolveAuthBlobUrl } from '@/api/sceneImages'
import type { PlayViewerQuery } from '@/api/modules/games'
import type { GameDetail, PlayerSeat, PrivateMessage, TacticalSceneProjection } from '@/api/types'
import type { CurrencySystem } from '@/lib/currency'

const props = withDefaults(defineProps<{
  game: GameDetail
  players: PlayerSeat[]
  npcs: Array<Record<string, unknown>>
  ruleAttrs?: Array<Record<string, unknown>>
  privateMessages: PrivateMessage[]
  scenes?: TacticalSceneProjection[]
  activeSceneId?: string
  sceneBackdropUrl?: string
  activeUserId?: string
  viewingUserId?: string
  viewerQuery?: PlayViewerQuery
  gameKey: string
  activeTab: PlaySidebarTab
  partySplitOpposite: boolean
  isGm?: boolean
  readonly?: boolean
  busy?: boolean
  tableTalkVersion?: number
  openScene?: RulesetGameplayScene | null
  combatActive?: boolean
  combatStateVersion?: number
  encounterPending?: boolean
  currencySystem?: CurrencySystem | null
  currencyFallbackLabel?: string
}>(), {
  isGm: false,
  readonly: false,
  openScene: null,
  combatActive: false,
  combatStateVersion: 0,
  encounterPending: false,
})

const emit = defineEmits<{
  'open-board': []
  'select-scene': [sceneId: string]
  'select-user': [userId: string]
  'open-map-page': []
  traveled: []
  'open-edit-char': [player: PlayerSeat]
  'open-dossier': [player: PlayerSeat]
  'toggle-party-split': []
  'toggle-pause': []
  'advance-round': []
  'force-advance': []
  'rollback-round': []
  'open-recap': []
  'open-invite': []
  'open-workbench': []
  'open-payment': []
  'open-preferences': []
  'open-room-password': []
  'open-lorebook-select': []
  'open-storyboard': []
  'open-manual-rolls': []
  'open-story-portraits': []
  'generate-scene-art': []
  'open-scene-image': []
  'open-memory': []
  'open-lorebook': []
  'open-characters': []
  'jump-round': [round: number]
  'add-pin': [text: string, round: number]
  'delete-pin': [pinId: string]
  'copy-seat-link': [uid: string]
  'set-player-away': [uid: string, away: boolean]
  'set-player-control': [uid: string, mode: 'ai' | 'human']
  'kick-player': [uid: string]
  'scene-combat-started': []
  refresh: []
}>()

const paymentHistoryOpen = ref(false)
const selectedSeatIndex = ref(0)
const openAccordion = ref<Record<string, boolean>>({
  skills: false,
  quests: true,
  perceptions: false,
  inventory: false,
  pins: false,
})
const quickPinText = ref('')
const skillsExpanded = ref(false)
const inventoryExpanded = ref(false)
const sceneSubTab = ref<'locations' | 'tactical' | 'gallery' | 'reader'>('locations')
const galleryImages = ref<Array<{ asset_id: string; prompt?: string; round?: number; created_at?: string }>>([])
const galleryBlobUrls = ref<Record<string, string>>({})

async function loadGallery() {
  if (!props.gameKey) return
  try {
    const res = await gamesApi.generatedImages(props.gameKey)
    galleryImages.value = res.images || []
    for (const img of galleryImages.value) {
      if (!img.asset_id || galleryBlobUrls.value[img.asset_id]) continue
      void resolveAuthBlobUrl(`/games/${encodeURIComponent(props.gameKey)}/generated-images/${encodeURIComponent(img.asset_id)}`)
        .then((url) => { galleryBlobUrls.value = { ...galleryBlobUrls.value, [img.asset_id]: url } })
        .catch(() => {})
    }
  } catch { /* ignore */ }
}

watch(
  () => [props.activeTab, props.gameKey, props.game?.scene_image?.asset_id, props.game?.round_number],
  ([tab]) => { if (tab === 'scene') void loadGallery() },
  { immediate: true },
)
const rulesetSidebarStatusPanel = computed(() => {
  const runtimeId = String((props.game.ruleset_runtime as Record<string, unknown> | undefined)?.id || '')
  return resolveRulesetUi(runtimeId, String(props.game.rule_id || ''))?.sidebarStatusPanel ?? null
})
</script>

<template>
  <div class="h-full flex flex-col min-h-0 overflow-y-auto px-3.5 py-4 space-y-4 [&>section]:shrink-0">
    <!-- CHARACTER TAB -->
    <template v-if="activeTab === 'character'">
      <PlaySidebarCharacterTab
        v-model:selected-seat-index="selectedSeatIndex"
        v-model:open-accordion="openAccordion"
        v-model:quick-pin-text="quickPinText"
        v-model:skills-expanded="skillsExpanded"
        v-model:inventory-expanded="inventoryExpanded"
        :game="game"
        :players="players"
        :private-messages="privateMessages"
        :rule-attrs="ruleAttrs"
        :scene-backdrop-url="sceneBackdropUrl"
        :active-user-id="activeUserId"
        :viewing-user-id="viewingUserId"
        :is-gm="isGm"
        :readonly="readonly"
        @select-user="emit('select-user', $event)"
        @open-edit-char="emit('open-edit-char', $event)"
        @open-dossier="emit('open-dossier', $event)"
        @open-map-page="emit('open-map-page')"
        @open-payment-history="paymentHistoryOpen = true"
        @refresh="emit('refresh')"
        @jump-round="emit('jump-round', $event)"
        @add-pin="(text, round) => emit('add-pin', text, round)"
        @delete-pin="emit('delete-pin', $event)"
      >
        <template #status>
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
        </template>
      </PlaySidebarCharacterTab>
    </template>

    <!-- PARTY TAB (Seats + PartyMemberMenu + Table Talk + Clocks & Clues) -->
    <template v-else-if="activeTab === 'party'">
      <PlaySidebarPartyTab
        :game="game"
        :players="players"
        :private-messages="privateMessages"
        :game-key="gameKey"
        :party-split-opposite="partySplitOpposite"
        :viewer-query="viewerQuery"
        :table-talk-version="tableTalkVersion"
        :active-user-id="activeUserId"
        :is-gm="isGm"
        :readonly="readonly"
        :busy="busy"
        @toggle-party-split="emit('toggle-party-split')"
        @copy-seat-link="emit('copy-seat-link', $event)"
        @open-edit-char="emit('open-edit-char', $event)"
        @set-player-away="(uid, val) => emit('set-player-away', uid, val)"
        @set-player-control="(uid, mode) => emit('set-player-control', uid, mode)"
        @kick-player="emit('kick-player', $event)"
        @refresh="emit('refresh')"
      />
    </template>

    <template v-else-if="activeTab === 'investigation'">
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
        :run-id="game.run_id || ''"
        :players="players"
        :active-user-id="activeUserId"
        :viewer-query="viewerQuery"
        :refresh-version="tableTalkVersion"
        :readonly="readonly"
        :show-epilogue-standalone="['preparing_finale', 'ended', 'archived'].includes(String(game.state || ''))"
      />
    </template>

    <!-- SCENE TAB -->
    <template v-else-if="activeTab === 'scene'">
      <PlaySidebarSceneTab
        v-model:scene-sub-tab="sceneSubTab"
        :game="game"
        :game-key="gameKey"
        :run-id="game.run_id || ''"
        :players="players"
        :npcs="npcs"
        :scenes="scenes"
        :active-scene-id="activeSceneId"
        :active-user-id="activeUserId"
        :is-gm="isGm"
        :readonly="readonly"
        :busy="busy"
        :open-scene="openScene"
        :combat-active="combatActive"
        :combat-state-version="combatStateVersion"
        :encounter-pending="encounterPending"
        :gallery-images="galleryImages"
        :gallery-blob-urls="galleryBlobUrls"
        @open-board="emit('open-board')"
        @select-scene="emit('select-scene', $event)"
        @open-map-page="emit('open-map-page')"
        @traveled="emit('traveled')"
        @open-scene-image="emit('open-scene-image')"
        @generate-scene-art="emit('generate-scene-art')"
        @open-storyboard="emit('open-storyboard')"
        @scene-combat-started="emit('scene-combat-started')"
        @refresh="emit('refresh')"
      />
    </template>

    <!-- GM WORKBENCH TAB -->
    <template v-else-if="isGm">
      <PlayGmWorkbenchTab
        :game="game"
        :game-key="gameKey"
        :run-id="game.run_id || ''"
        :players="players"
        :busy="busy"
        @force-advance="emit('force-advance')"
        @open-workbench="emit('open-workbench')"
        @open-payment="emit('open-payment')"
        @toggle-pause="emit('toggle-pause')"
        @advance-round="emit('advance-round')"
        @rollback-round="emit('rollback-round')"
        @open-manual-rolls="emit('open-manual-rolls')"
        @open-recap="emit('open-recap')"
        @open-storyboard="emit('open-storyboard')"
        @open-story-portraits="emit('open-story-portraits')"
        @open-lorebook-select="emit('open-lorebook-select')"
        @open-invite="emit('open-invite')"
        @open-room-password="emit('open-room-password')"
        @open-preferences="emit('open-preferences')"
        @open-memory="emit('open-memory')"
        @open-lorebook="emit('open-lorebook')"
        @open-characters="emit('open-characters')"
        @refresh="emit('refresh')"
        @gm-command-ran="emit('refresh')"
      />
    </template>

    <PlayPaymentHistoryModal
      v-model:open="paymentHistoryOpen"
      :game="game"
      :players="players"
      :is-gm="isGm"
      :active-user-id="activeUserId"
      :currency-system="currencySystem"
      :currency-fallback-label="currencyFallbackLabel"
    />
  </div>
</template>
