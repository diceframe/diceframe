<script setup lang="ts">
import { ref } from 'vue'
import { Image, ImagePlus, Map } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfImageLightbox from '@/components/common/DfImageLightbox.vue'
import AdventureReaderPanel from '@/features/play/AdventureReaderPanel.vue'
import ActorDossierDrawer from '@/features/play/ActorDossierDrawer.vue'
import { useActorDossier } from '@/composables/useActorDossier'
import SceneCard from '@/features/rulesets/SceneCard.vue'
import type { RulesetGameplayScene } from '@/features/rulesets/contracts/playContract'
import MapGraphPanel from './MapGraphPanel.vue'
import type { GameDetail, PlayerSeat, TacticalSceneProjection } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'


const emit = defineEmits<{
  'open-board': []
  'select-scene': [sceneId: string]
  'open-map-page': []
  traveled: []
  'open-scene-image': []
  'generate-scene-art': []
  'open-storyboard': []
  'scene-combat-started': []
  refresh: []
}>()

const props = withDefaults(defineProps<{
  game: GameDetail
  gameKey: string
  runId?: string
  players: PlayerSeat[]
  npcs: Array<Record<string, unknown>>
  scenes?: TacticalSceneProjection[]
  activeSceneId?: string
  activeUserId?: string
  isGm?: boolean
  readonly?: boolean
  busy?: boolean
  openScene?: RulesetGameplayScene | null
  combatActive?: boolean
  combatStateVersion?: number
  encounterPending?: boolean
  galleryImages?: Array<{ asset_id: string; prompt?: string; round?: number; created_at?: string }>
  galleryBlobUrls?: Record<string, string>
}>(), {
  activeUserId: '',
  isGm: false,
  readonly: false,
  busy: false,
  openScene: null,
  combatActive: false,
  combatStateVersion: 0,
  encounterPending: false,
  galleryImages: () => [],
  galleryBlobUrls: () => ({}),
})

const sceneSubTab = defineModel<'locations' | 'tactical' | 'gallery' | 'reader'>('sceneSubTab', { required: true })
const { t } = useAppLocale()
const actorDossier = useActorDossier()

function openActor(ref: string) {
  if (props.isGm && ref) void actorDossier.openActor(props.gameKey, props.runId || props.game.run_id || '', ref)
}
const lightboxSrc = ref('')
const lightboxAlt = ref('')

function openGalleryImage(img: { asset_id: string; prompt?: string }) {
  const url = props.galleryBlobUrls[img.asset_id]
  if (url) { lightboxSrc.value = url; lightboxAlt.value = img.prompt || img.asset_id }
}
</script>

<template>
  <div class="space-y-3.5">
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3.5 space-y-1.5">
      <h3 class="text-[10.5px] font-bold uppercase tracking-wider text-[var(--accent-strong)]">{{ t('currentScene') }}</h3>
      <p class="text-[13px] text-[var(--text-primary)] leading-relaxed">{{ game.scene || game.world_name }}</p>
      <div v-if="isGm && npcs.length" class="flex flex-wrap gap-1.5 pt-1">
        <DfButton v-for="(npc, i) in npcs.slice(0, 6)" :key="String(npc.id || i)" size="xs" variant="outline" class="h-auto px-2 py-0.5 text-[11px]" @click="openActor(`npc:${npc.id || npc.npc_id || ''}`)">
          {{ npc.character_name || npc.name }}
        </DfButton>
      </div>
    </div>

    <button
      v-if="isGm"
      type="button"
      :disabled="busy"
      class="w-full h-9 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] inline-flex items-center justify-center gap-1.5 hover:border-[var(--accent-border)] cursor-pointer disabled:opacity-50"
      @click="emit('open-scene-image')"
    >
      <ImagePlus class="h-4 w-4 text-[var(--accent-strong)]" />
      <span>{{ t('sceneImageManage') }}</span>
    </button>

    <SceneCard
      v-if="openScene && !combatActive"
      :game-key="gameKey"
      :scene="openScene"
      :is-gm="isGm"
      :players="players"
      :run-id="game.run_id || ''"
      :state-version="combatStateVersion"
      :encounter-pending="encounterPending"
      @started="emit('scene-combat-started')"
      @requested="emit('refresh')"
      @resumed="emit('refresh')"
      @revoked="emit('refresh')"
      @replaced="emit('refresh')"
    />

    <div class="grid grid-cols-4 gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-1 text-[11px]">
      <button type="button" class="h-7 rounded-lg font-medium transition-colors cursor-pointer" :class="sceneSubTab === 'locations' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'" @click="sceneSubTab = 'locations'">{{ t('sceneTabLocations') }}</button>
      <button type="button" class="h-7 rounded-lg font-medium transition-colors cursor-pointer" :class="sceneSubTab === 'tactical' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'" @click="sceneSubTab = 'tactical'">{{ t('sceneTabTactical') }}</button>
      <button type="button" class="h-7 rounded-lg font-medium transition-colors cursor-pointer" :class="sceneSubTab === 'gallery' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'" @click="sceneSubTab = 'gallery'">{{ t('sceneTabGallery') }} ({{ galleryImages.length }})</button>
      <DfButton v-if="isGm" size="xs" variant="ghost" class="h-7 w-full rounded-lg text-[11px] font-medium" :class="sceneSubTab === 'reader' ? 'bg-[var(--bg-active)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'" @click="sceneSubTab = 'reader'">{{ t('adventureReaderTitle') }}</DfButton>
    </div>

    <template v-if="sceneSubTab === 'locations'">
      <MapGraphPanel :game-key="gameKey" :current-scene="game.scene" :is-gm="isGm" :readonly="readonly" :players="players" :active-user-id="activeUserId" compact @traveled="emit('traveled')" />
      <button type="button" class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs text-[var(--text-secondary)] hover:text-[var(--accent-strong)] hover:border-[var(--accent-border)] cursor-pointer" @click="emit('open-map-page')">
        {{ t('open') }} ↗
      </button>
    </template>

    <template v-else-if="sceneSubTab === 'tactical'">
      <button type="button" class="w-full h-9 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center justify-center gap-1.5 cursor-pointer hover:brightness-110" @click="emit('open-board')">
        <Map class="h-4 w-4" />
        <span>{{ t('openTacticalBoard') }}</span>
      </button>
      <div v-if="scenes?.length" class="space-y-2">
        <article v-for="sc in scenes" :key="sc.canonical_id" class="rounded-xl border p-3 flex items-center justify-between gap-2" :class="activeSceneId === sc.canonical_id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]/50' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70'">
          <div class="min-w-0">
            <strong class="block text-xs text-[var(--text-primary)] truncate">{{ sc.display_name || sc.canonical_id }}</strong>
            <span class="text-[10.5px] font-mono text-[var(--text-muted)]">{{ Object.keys(sc.placeables?.tokens || {}).length }}</span>
          </div>
          <button type="button" class="h-7 px-2.5 rounded-lg border border-[var(--accent-border)] bg-[var(--bg-surface-1)] text-[11px] font-medium text-[var(--accent-strong)] cursor-pointer shrink-0" @click="emit('select-scene', sc.canonical_id)">{{ t('open') }}</button>
        </article>
      </div>
      <p v-else class="text-xs text-[var(--text-muted)] text-center py-4">{{ t('noTacticalSceneYet') }}</p>
    </template>

    <template v-else-if="sceneSubTab === 'gallery'">
      <div v-if="isGm" class="grid grid-cols-1 gap-2">
        <button type="button" :disabled="busy" class="w-full h-9 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] inline-flex items-center justify-center gap-1.5 hover:border-[var(--accent-border)] cursor-pointer disabled:opacity-50" @click="emit('generate-scene-art')">
          <ImagePlus class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('generateSceneArt') }}</span>
        </button>
        <button type="button" :disabled="busy" class="w-full h-9 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-primary)] inline-flex items-center justify-center gap-1.5 hover:border-[var(--accent-border)] cursor-pointer disabled:opacity-50" @click="emit('open-storyboard')">
          <Image class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('generateRoundIllustration') }}</span>
        </button>
      </div>
      <div v-if="galleryImages.length" class="grid grid-cols-2 gap-2 pt-1">
        <button v-for="img in galleryImages" :key="img.asset_id" type="button" class="group relative aspect-video rounded-xl overflow-hidden border border-[var(--border-subtle)] hover:border-[var(--accent-border)] bg-[var(--bg-surface-2)] cursor-pointer" @click="openGalleryImage(img)">
          <img v-if="galleryBlobUrls[img.asset_id]" :src="galleryBlobUrls[img.asset_id]" :alt="img.prompt || img.asset_id" class="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105">
          <span v-if="img.round" class="absolute bottom-1 right-1 px-1.5 py-0.5 rounded bg-[var(--bg-canvas)]/80 text-[10px] font-mono text-[var(--text-primary)]">#{{ img.round }}</span>
        </button>
      </div>
      <p v-else class="text-xs text-[var(--text-muted)] text-center py-4">{{ t('none') }}</p>
    </template>

    <template v-else-if="sceneSubTab === 'reader'">
      <AdventureReaderPanel :game-key="gameKey" :run-id="runId || game.run_id || ''" :is-gm="isGm" />
    </template>

    <div v-if="npcs.length" class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
      <h4 class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('loreTypeNpc') }} ({{ npcs.length }})</h4>
      <div v-for="(npc, i) in npcs" :key="String(npc.id || i)" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3">
        <DfButton v-if="isGm && (npc.id || npc.npc_id)" size="xs" variant="ghost" class="h-auto p-0 text-xs font-bold text-[var(--text-primary)]" @click="openActor(`npc:${npc.id || npc.npc_id}`)">
          {{ npc.character_name || npc.name }}
        </DfButton>
        <div v-else class="text-xs font-bold text-[var(--text-primary)]">{{ npc.character_name || npc.name }}</div>
        <div v-if="npc.description || npc.role" class="text-[11px] text-[var(--text-muted)] mt-0.5 line-clamp-2">{{ npc.description || npc.role }}</div>
      </div>
    </div>
  </div>

  <ActorDossierDrawer v-if="isGm" :game-key="gameKey" :run-id="runId || game.run_id || ''" :rule-id="game.rule_id || ''" />

  <DfImageLightbox :src="lightboxSrc" :alt="lightboxAlt" @close="lightboxSrc = ''" />
</template>
