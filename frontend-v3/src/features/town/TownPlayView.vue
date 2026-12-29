<script setup lang="ts">
import { onBeforeUnmount, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import BookModal from './components/BookModal.vue'
import CharacterInspectorDrawer from './components/CharacterInspectorDrawer.vue'
import ContractModal from './components/ContractModal.vue'
import DfCardImportModal from './components/DfCardImportModal.vue'
import DialogueDrawer from './components/DialogueDrawer.vue'
import DiceCheckModal from './components/DiceCheckModal.vue'
import EndingScrollModal from './components/EndingScrollModal.vue'
import GodDirectorModal from './components/GodDirectorModal.vue'
import TownAiSetupModal from './components/TownAiSetupModal.vue'
import TownHud from './components/TownHud.vue'
import WorldForgeModal from './components/WorldForgeModal.vue'
import WorldLabelLayer from './components/WorldLabelLayer.vue'
import TownViewportHost from './engine/TownViewportHost.vue'
import { useTownStore } from './store'
import './town-ui.css'
import './components/townMobileHud.css'

const route = useRoute()
const router = useRouter()
const store = useTownStore()

async function loadRouteTown() {
  store.stopSimulationLoop()
  store.exitReplayMode()
  store.avatarMode = false
  store.followedNpcId = null
  store.inspectedNpcId = null
  store.creditsOpen = false
  store.sidePanelCollapsed = true
  store.ensureStarterTown()
  void store.refreshWardrobe()
  const rawId = String(route.params.worldId || '')
  const share = typeof route.query.share === 'string' ? route.query.share : ''
  if (rawId && (await store.openTown(rawId, share))) {
    store.startSimulationLoop(1200)
    return
  }
  await store.refreshLobbyData()
  const fallbackId = store.saveSummaries[0]?.id ?? store.saves[0]?.id
  if (fallbackId && (await store.openTown(fallbackId))) {
    store.startSimulationLoop(1200)
    return
  }
  router.replace({ name: 'town-lobby' })
}

function onKeyDown(e: KeyboardEvent) {
  const target = e.target as HTMLElement | null
  const typing = Boolean(
    target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable),
  )

  if (e.key === 'Escape') {
    if (store.pendingContract) {
      store.pendingContract = null
    } else if (
      store.bookOpen ||
      store.activeNpcId ||
      store.godDirectorOpen ||
      store.worldIntroOpen ||
      store.dfImportOpen ||
      store.diceCheckOpen ||
      store.worldForgeOpen ||
      store.aiSetupOpen ||
      store.endingModalOpen
    ) {
      store.closeOverlays()
    } else if (store.replayMode) {
      store.exitReplayMode()
    } else {
      store.godDirectorOpen = true
    }
    return
  }

  if (typing) return

  if (e.key === ' ' && !store.avatarMode) {
    e.preventDefault()
    store.toggleSimulation()
    return
  }

  const lower = e.key.toLowerCase()
  if (lower === 'g') store.godDirectorOpen = !store.godDirectorOpen
  else if (lower === 'i') store.dfImportOpen = !store.dfImportOpen
}

watch(() => route.params.worldId, loadRouteTown)

onMounted(() => {
  void loadRouteTown()
  window.addEventListener('keydown', onKeyDown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeyDown)
  store.stopSimulationLoop()
  store.disconnectRoomWs()
  store.persist()
})
</script>

<template>
  <div class="town-screen" :data-town-theme="store.uiTheme">
    <TownViewportHost
      v-if="store.activeTown"
      :key="`${store.activeTown.id}-${store.activeTown.activeZoneId || 'main'}-${store.activeTown.mapUrl || ''}`"
    />
    <WorldLabelLayer />
    <TownHud />
    <CharacterInspectorDrawer />
    <DiceCheckModal />
    <EndingScrollModal />
    <WorldForgeModal />
    <TownAiSetupModal />
    <GodDirectorModal />
    <DfCardImportModal />
    <DialogueDrawer />
    <BookModal />
    <ContractModal />
  </div>
</template>
