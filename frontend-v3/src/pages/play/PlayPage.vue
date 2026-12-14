<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, Compass, Dices, Maximize2, Minimize2, Moon, PanelLeft, PanelRight, RefreshCw, Sliders, Sun, Swords, User, Users, Wrench, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import PlayCharacterModal from './PlayCharacterModal.vue'
import PlayChronicle from './PlayChronicle.vue'
import PlayComposer from './PlayComposer.vue'
import PlayPendingBanner from './PlayPendingBanner.vue'
import PlaySidebar from './PlaySidebar.vue'
import PlayTableHubModal from './PlayTableHubModal.vue'
import PlayToolsModals from './PlayToolsModals.vue'
import TacticalBoardPanel from './TacticalBoardPanel.vue'
import RulesetPlayDrawer from '@/features/rulesets/RulesetPlayDrawer.vue'
import PlayCombatLiveBar from '@/features/rulesets/PlayCombatLiveBar.vue'
import PlayDeepPanelsModal from '@/features/play-panels/PlayDeepPanelsModal.vue'
import { playDeepApi, rulesetsApi, type JsonRecord } from '@/features/rulesets/api'
import { catalogApi, gamesApi } from '@/api/endpoints'
import { errorMessage, getCurrentGameKey, openGameEventSource, setCurrentGameKey } from '@/api/client'
import { builtinSceneImageUrl, resolveAuthBlobUrl, resolveGameSceneImageUrl } from '@/api/sceneImages'
import { activePeerGameClient } from '@/peer/game/bridge'
import type { GameDetail, LogEntry, PlayerSeat, PrivateMessage, RuleSummary, TacticalSceneProjection } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { getSavedPlayUserId, resolveRuleTitleById, setSavedPlayUserId } from '@/lib/ruleDisplay'
import { useThemeState } from '@/lib/theme'
import { sampleGestureEntropy, setGestureTrackingActive } from '@/lib/gestureEntropy'
import { browserSpeak, stopBrowserSpeak } from '@/lib/voice'
import { useToastStore } from '@/stores/useToastStore'

const route = useRoute()
const router = useRouter()
const { locale, t } = useAppLocale()
const showEyebrow = computed(() => locale.value === 'zh-CN' || locale.value === 'ja')
const { mode, previews, toggleThemeMode } = useThemeState()
const toast = useToastStore()

const gameKey = computed(() => String(route.query.game || getCurrentGameKey() || ''))
const game = ref<GameDetail | null>(null)
const rulesList = ref<RuleSummary[]>([])
const players = ref<PlayerSeat[]>([])
const activeUserId = ref('')
const npcs = ref<Array<Record<string, unknown>>>([])
const gameLog = ref<LogEntry[]>([])
const checkReveals = ref<Record<string, unknown>>({})
const logDiceRevealMode = ref('')
const privateMessages = ref<PrivateMessage[]>([])
const sceneBackdropUrl = ref(previews.atmosphere)
const loading = ref(false)
const loadError = ref('')
const submitting = ref(false)
const chronicleRef = ref<{ scrollToRound?: (r: number) => void } | null>(null)
const mobileDrawerOpen = ref(false)

// Dock & Layout State
const dockSide = ref<'left' | 'right'>('left')
const dockWidth = ref(316)
const sidebarOpen = ref(true)
const activeTab = ref<'character' | 'party' | 'scene' | 'gm'>('character')
const partySplitOpposite = ref(false)
const cinemaMode = ref(false)
const boardOpen = ref(false)
const scenesList = ref<TacticalSceneProjection[]>([])
const activeScene = ref<TacticalSceneProjection | null>(null)
const activeSceneRevision = ref<number | undefined>(undefined)
const creatingBoard = ref(false)

// Modals
const rollModalOpen = ref(false)
const askGmModalOpen = ref(false)
const directorModalOpen = ref(false)
const recapModalOpen = ref(false)
const inviteModalOpen = ref(false)
const hubOpen = ref(false)
const hubTab = ref<'combat' | 'rest' | 'talk' | 'seats' | 'travel' | 'prefs'>('combat')
const rulesetDrawerOpen = ref(false)
const deepWorkbenchOpen = ref(false)
const rulesetGameplay = ref<JsonRecord | null>(null)
const hasAuthoritativeCombat = computed(() => Boolean(rulesetGameplay.value?.combat))
const liveNarration = ref('')
const sseDisconnected = ref(false)
const roundImages = ref<Record<number, string[]>>({})
const editingPlayer = ref<PlayerSeat | null>(null)
const speakingKey = ref('')
let activeAudio: HTMLAudioElement | null = null
let activeAudioUrl = ''
let loadEpoch = 0
let speakEpoch = 0
let streamEpoch = 0
let cleanupResize: (() => void) | null = null
let unsubPeer: (() => void) | null = null
let sseReconnectTimer: number | null = null
let sseRetryCount = 0

const gmTitle = computed(() => game.value?.gm_title || 'GM')
const ruleDisplayName = computed(() => resolveRuleTitleById(game.value?.rule_id, rulesList.value, locale.value, game.value?.rule_name))
const activePlayerSkills = computed(() => {
  const cur = players.value.find(p => p.user_id === activeUserId.value) || players.value[0]
  const raw = cur?.character_sheet?.skills
  if (!Array.isArray(raw)) return []
  return raw.map(s => (typeof s === 'string' ? { name: s } : { name: s.name, value: s.value }))
})

function selectPlayUser(uid: string) {
  activeUserId.value = uid
  setSavedPlayUserId(gameKey.value, uid)
}

async function loadGame() {
  if (!gameKey.value) {
    game.value = null
    players.value = []
    npcs.value = []
    gameLog.value = []
    privateMessages.value = []
    return
  }
  const epoch = ++loadEpoch
  const targetKey = gameKey.value
  setCurrentGameKey(targetKey)
  loading.value = true
  loadError.value = ''
  try {
    const [d, chars, lg, pl, rls] = await Promise.all([
      gamesApi.detail(targetKey),
      gamesApi.characters(targetKey).catch(() => ({ players: [], npcs: [] })),
      gamesApi.log(targetKey).catch(() => ({ log: [], check_reveals: {}, dice_reveal_mode: undefined })),
      gamesApi.privateLog(targetKey).catch(() => ({ messages: [], private_log: [], entries: [] })),
      rulesList.value.length ? Promise.resolve({ rules: rulesList.value }) : catalogApi.rules().catch(() => ({ rules: [] })),
    ])
    if (epoch !== loadEpoch) return
    game.value = d
    rulesList.value = rls.rules || []
    players.value = chars.players || []
    const queryUid = String(route.query.user || '')
    const savedUid = getSavedPlayUserId(targetKey)
    const resolvedUid = [queryUid, savedUid, activeUserId.value]
      .find(uid => uid && players.value.some(p => p.user_id === uid))
      || players.value.find(p => p.control?.mode !== 'ai')?.user_id
      || players.value[0]?.user_id
      || ''
    if (resolvedUid) {
      activeUserId.value = resolvedUid
      setSavedPlayUserId(targetKey, resolvedUid)
    }
    npcs.value = chars.npcs || []
    gameLog.value = lg.log || []
    checkReveals.value = lg.check_reveals || {}
    logDiceRevealMode.value = String(lg.dice_reveal_mode || '')
    privateMessages.value = pl.messages || pl.private_log || pl.entries || []
    sceneBackdropUrl.value = await resolveGameSceneImageUrl(
      targetKey,
      d.rule_id || '',
      d.scene_image ?? null,
    ).catch(() => builtinSceneImageUrl(d.scene_image?.id, d.rule_id || ''))
    void playDeepApi.gameImages(targetKey).then(async (res) => {
      if (epoch !== loadEpoch) return
      const items = res.images || res.items || []
      const grouped: Record<number, string[]> = {}
      for (const item of items) {
        const rn = Number(item.round_number ?? item.round ?? 0)
        const assetId = String(item.asset_id || item.id || '')
        if (rn <= 0 || !assetId) continue
        const url = await resolveAuthBlobUrl(`/generated-images/${encodeURIComponent(assetId)}`).catch(() => '')
        if (url && epoch === loadEpoch) grouped[rn] = [...(grouped[rn] || []), url]
      }
      if (epoch === loadEpoch) roundImages.value = grouped
    }).catch(() => {})
    if (!route.query.user && !route.query.share && !activePeerGameClient()) {
      void playDeepApi.claimGm(targetKey).catch(() => {})
    }
    void rulesetsApi.availableActions(targetKey)
      .then((res) => {
        if (epoch !== loadEpoch) return
        const gp = (res.gameplay && typeof res.gameplay === 'object' ? res.gameplay : res) as JsonRecord
        rulesetGameplay.value = gp?.combat ? gp : null
      })
      .catch(() => {
        if (epoch === loadEpoch) rulesetGameplay.value = null
      })
  } catch (err) {
    if (epoch !== loadEpoch) return
    loadError.value = errorMessage(err)
    game.value = null
  } finally {
    if (epoch === loadEpoch) loading.value = false
  }
}

async function loadTacticalScene(targetId?: string) {
  if (!gameKey.value) return
  try {
    const res = await catalogApi.tacticalScenes(gameKey.value)
    scenesList.value = res.scenes || []
    const id = targetId || res.active_scene_ref || scenesList.value[0]?.canonical_id
    if (id) {
      const detail = await catalogApi.tacticalSceneDetail(gameKey.value, id)
      activeScene.value = detail.scene || null
      activeSceneRevision.value = detail.revision ?? res.revision
    } else {
      activeScene.value = null
      activeSceneRevision.value = res.revision
    }
  } catch {
    activeScene.value = null
  }
}

async function toggleBoard() {
  boardOpen.value = !boardOpen.value
  if (boardOpen.value) await loadTacticalScene()
}

async function createQuickBattle() {
  if (!gameKey.value) return
  creatingBoard.value = true
  try {
    await catalogApi.quickBattleScene(gameKey.value)
    await loadTacticalScene()
    toast.success(t('tacticalBoard'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    creatingBoard.value = false
  }
}

async function handleSelectScene(sceneId: string) {
  if (!gameKey.value) return
  try {
    await catalogApi.activateTacticalScene(gameKey.value, sceneId, activeSceneRevision.value)
    await loadTacticalScene(sceneId)
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function handleImportScene(file: File) {
  if (!gameKey.value) return
  try {
    const raw = await file.text()
    const definition = JSON.parse(raw)
    await catalogApi.importTacticalScene(gameKey.value, definition)
    toast.success(t('importSuccess'))
    await loadTacticalScene()
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function handleDeleteScene(sceneId: string) {
  if (!gameKey.value) return
  const ok = await toast.confirm({ title: t('delete'), content: sceneId, danger: true })
  if (!ok) return
  try {
    await catalogApi.deleteTacticalScene(gameKey.value, sceneId, activeSceneRevision.value)
    toast.success(t('deleted'))
    await loadTacticalScene()
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function handleMoveToken(tokenId: string, x: number, y: number) {
  if (!gameKey.value || !activeScene.value) return
  try {
    const res = await catalogApi.updateTacticalToken(
      gameKey.value,
      activeScene.value.canonical_id,
      tokenId,
      { position: { x, y } },
      activeSceneRevision.value,
    )
    if (res.revision !== undefined) activeSceneRevision.value = res.revision
  } catch (err) {
    toast.error(errorMessage(err))
    await loadTacticalScene(activeScene.value.canonical_id)
  }
}

async function handleUpdateToken(tokenId: string, patch: Record<string, unknown>) {
  if (!gameKey.value || !activeScene.value) return
  try {
    await catalogApi.updateTacticalToken(gameKey.value, activeScene.value.canonical_id, tokenId, patch, activeSceneRevision.value)
    await loadTacticalScene(activeScene.value.canonical_id)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleAddWall(payload: { endpoints: { x0: number; y0: number; x1: number; y1: number }; door?: number }) {
  if (!gameKey.value || !activeScene.value) return
  try {
    await catalogApi.addTacticalWall(gameKey.value, activeScene.value.canonical_id, payload, activeSceneRevision.value)
    await loadTacticalScene(activeScene.value.canonical_id)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleAddLight(payload: { position: { x: number; y: number }; radius: { dim: number; bright: number }; color: string }) {
  if (!gameKey.value || !activeScene.value) return
  try {
    await catalogApi.addTacticalLight(gameKey.value, activeScene.value.canonical_id, payload, activeSceneRevision.value)
    await loadTacticalScene(activeScene.value.canonical_id)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleUpdateScene(patch: Record<string, unknown>) {
  if (!gameKey.value || !activeScene.value) return
  try {
    await catalogApi.updateTacticalScene(gameKey.value, activeScene.value.canonical_id, patch, activeSceneRevision.value)
    await loadTacticalScene(activeScene.value.canonical_id)
  } catch (err) { toast.error(errorMessage(err)) }
}

async function handleAddToken(payload: { name: string; disposition: 'friendly' | 'neutral' | 'hostile' }) {
  if (!gameKey.value || !activeScene.value) return
  try {
    const ox = activeScene.value.dimensions?.offset_x || 0
    const oy = activeScene.value.dimensions?.offset_y || 0
    const cell = activeScene.value.grid?.size || 100
    await catalogApi.addTacticalToken(gameKey.value, activeScene.value.canonical_id, {
      name: payload.name,
      disposition: payload.disposition,
      position: { x: ox + cell * 2, y: oy + cell * 2 },
      size: { width: 1, height: 1 },
    })
    await loadTacticalScene(activeScene.value.canonical_id)
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function handleDeleteToken(tokenId: string) {
  if (!gameKey.value || !activeScene.value) return
  try {
    await catalogApi.deleteTacticalToken(gameKey.value, activeScene.value.canonical_id, tokenId)
    await loadTacticalScene(activeScene.value.canonical_id)
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function handleAddEncounter(payload: { name: string; count: number; challenge_rating: string }) {
  if (!gameKey.value) return
  try {
    if (!activeScene.value) { await catalogApi.quickBattleScene(gameKey.value); await loadTacticalScene() }
    if (activeScene.value) {
      const ox = activeScene.value.dimensions?.offset_x || 0
      const oy = activeScene.value.dimensions?.offset_y || 0
      const cell = activeScene.value.grid?.size || 100
      for (let i = 0; i < payload.count; i++) {
        const res = await catalogApi.addTacticalToken(gameKey.value, activeScene.value.canonical_id, {
          name: payload.count > 1 ? `${payload.name} #${i + 1}` : payload.name,
          disposition: 'hostile',
          position: { x: ox + cell * (2 + (i % 5)), y: oy + cell * (2 + Math.floor(i / 5)) },
          size: { width: 1, height: 1 },
        })
        if (res && typeof (res as Record<string, unknown>).revision === 'number') activeSceneRevision.value = Number((res as Record<string, unknown>).revision)
      }
      await loadTacticalScene(activeScene.value.canonical_id)
    }
    toast.success(t('addEncounter'))
    await loadGame()
  } catch (err) { toast.error(errorMessage(err)) }
}

async function submitAction(text: string, selectedSkill?: string) {
  if (!gameKey.value) return
  submitting.value = true
  try {
    const ent = sampleGestureEntropy()
    await gamesApi.submitAction(gameKey.value, {
      action: text,
      text,
      ...(activeUserId.value ? { user_id: activeUserId.value } : {}),
      ...(selectedSkill ? { selected_skill: selectedSkill } : {}),
      ...(ent ? { entropy: ent.entropy, entropy_source: ent.entropySource } : {}),
    })
    await loadGame()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

async function handleClearDirector() {
  if (!gameKey.value) return
  try {
    await gamesApi.directorClear(gameKey.value)
    await loadGame()
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function handleReroll(round: number, guidance = '', tempOffset = 0) {
  if (!gameKey.value) return
  submitting.value = true
  try {
    await gamesApi.rerollRound(gameKey.value, round, guidance, tempOffset)
    await loadGame()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

async function handleSelectSwipe(round: number, swipeIndex: number) {
  if (!gameKey.value) return
  submitting.value = true
  try {
    await gamesApi.selectSwipe(gameKey.value, round, swipeIndex)
    await loadGame()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

async function handleDeletePin(pinId: string) {
  if (!gameKey.value) return
  try {
    await gamesApi.deletePin(gameKey.value, pinId)
    await loadGame()
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function handleContinue(round: number) {
  if (!gameKey.value) return
  submitting.value = true
  try {
    await gamesApi.continueStory(gameKey.value, round)
    await loadGame()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

async function handleEditNarration(round: number, text: string) {
  if (!gameKey.value) return
  submitting.value = true
  try {
    await gamesApi.editNarration(gameKey.value, round, text)
    await loadGame()
    toast.success(t('settingsSaved'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

async function handlePin(content: string, round: number) {
  if (!gameKey.value) return
  try {
    await gamesApi.pinMemory(gameKey.value, content, round)
    await loadGame()
    toast.success(t('pinned'))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function handleFact(content: string, round: number) {
  if (!gameKey.value) return
  try {
    await gamesApi.addFact(gameKey.value, content, round)
    toast.success(t('factRecorded'))
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function togglePause() {
  if (!game.value) return
  submitting.value = true
  try {
    if (game.value.state === 'paused') await gamesApi.resume(game.value.game_key)
    else await gamesApi.pause(game.value.game_key)
    await loadGame()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

async function handleAdvanceRound() {
  if (!gameKey.value) return
  submitting.value = true
  try {
    await gamesApi.advance(gameKey.value)
    await loadGame()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

async function handleRollbackRound() {
  if (!gameKey.value) return
  const ok = await toast.confirm({ title: t('rollbackRound'), content: t('rollbackRound'), confirmText: t('confirm'), danger: true })
  if (!ok) return
  submitting.value = true
  try {
    await gamesApi.rollback(gameKey.value)
    await loadGame()
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

function openHub(tab: 'combat' | 'rest' | 'talk' | 'seats' | 'travel' | 'prefs') {
  hubTab.value = tab
  hubOpen.value = true
}

function stopAudio() {
  stopBrowserSpeak()
  if (activeAudio) {
    activeAudio.pause()
    activeAudio = null
  }
  if (activeAudioUrl) {
    URL.revokeObjectURL(activeAudioUrl)
    activeAudioUrl = ''
  }
  speakingKey.value = ''
}

async function handleSpeak(key: string, text: string) {
  if (speakingKey.value === key) {
    speakEpoch += 1
    stopAudio()
    return
  }
  if (!gameKey.value || !text.trim()) return
  const epoch = ++speakEpoch
  stopAudio()
  speakingKey.value = key
  try {
    const res = await gamesApi.speech(gameKey.value, text.slice(0, 1200))
    if (epoch !== speakEpoch) return
    const ct = res.headers.get('content-type') || ''
    if (ct.includes('audio')) {
      const blob = await res.blob()
      if (epoch !== speakEpoch) return
      activeAudioUrl = URL.createObjectURL(blob)
      activeAudio = new Audio(activeAudioUrl)
      activeAudio.onended = stopAudio
      activeAudio.onerror = stopAudio
      await activeAudio.play()
      return
    }
    if (!browserSpeak(text.slice(0, 1200), stopAudio)) stopAudio()
  } catch {
    if (epoch !== speakEpoch) return
    if (!browserSpeak(text.slice(0, 1200), stopAudio)) stopAudio()
  }
}

async function handleRevealCheck(checkId: string) {
  if (!gameKey.value || !checkId) return
  try {
    await playDeepApi.revealCheck(gameKey.value, checkId)
    await loadGame()
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

async function handleGenerateSceneArt() {
  if (!gameKey.value) return
  submitting.value = true
  try {
    await gamesApi.generateSceneImage(gameKey.value)
    await loadGame()
    toast.success(t('generateSceneArt'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    submitting.value = false
  }
}

// Smooth Drag Resizer for Sidebar
let resizing = false
function startResize(e: PointerEvent) {
  cleanupResize?.()
  resizing = true
  const startX = e.clientX
  const startW = dockWidth.value
  const onMove = (ev: PointerEvent) => {
    if (!resizing) return
    const delta = dockSide.value === 'left' ? ev.clientX - startX : startX - ev.clientX
    dockWidth.value = Math.max(250, Math.min(460, startW + delta))
  }
  const onUp = () => {
    resizing = false
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    window.removeEventListener('pointercancel', onUp)
    cleanupResize = null
  }
  cleanupResize = onUp
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
  window.addEventListener('pointercancel', onUp)
}

// Live SSE / Peer Stream Subscription
let eventSource: EventSource | null = null
let sseRefreshTimer: number | null = null

function closeStream() {
  streamEpoch += 1
  if (sseRefreshTimer) { window.clearTimeout(sseRefreshTimer); sseRefreshTimer = null }
  if (sseReconnectTimer) { window.clearTimeout(sseReconnectTimer); sseReconnectTimer = null }
  if (unsubPeer) { unsubPeer(); unsubPeer = null }
  if (eventSource) { eventSource.close(); eventSource = null }
}

async function connectStream() {
  closeStream()
  const epoch = streamEpoch
  if (!gameKey.value) return
  const scheduleRefresh = () => {
    if (epoch !== streamEpoch) return
    liveNarration.value = ''
    if (sseRefreshTimer) window.clearTimeout(sseRefreshTimer)
    sseRefreshTimer = window.setTimeout(() => {
      if (epoch !== streamEpoch) return
      void loadGame()
      if (boardOpen.value) void loadTacticalScene()
    }, 320)
  }
  const peerClient = activePeerGameClient()
  if (peerClient && peerClient.handlesGamePath(`/games/${encodeURIComponent(gameKey.value)}`)) {
    sseDisconnected.value = false
    unsubPeer = peerClient.subscribe(scheduleRefresh)
    return
  }
  try {
    const es = await openGameEventSource(gameKey.value)
    if (epoch !== streamEpoch) { es.close(); return }
    eventSource = es
    sseDisconnected.value = false
    sseRetryCount = 0
    es.onopen = () => { sseDisconnected.value = false; sseRetryCount = 0 }
    es.onerror = () => {
      if (epoch !== streamEpoch) return
      sseDisconnected.value = true
      es.close()
      eventSource = null
      const delay = Math.min(15000, 1500 * Math.pow(2, sseRetryCount++))
      sseReconnectTimer = window.setTimeout(() => {
        if (epoch === streamEpoch) void connectStream()
      }, delay)
    }
    es.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data || '{}') as Record<string, unknown>
        if (data.type === 'baseline' || data.type === 'heartbeat') return
        if (data.type === 'narration_delta' && typeof data.delta === 'string') { liveNarration.value += data.delta; return }
        if (data.type === 'narration_reset') { liveNarration.value = ''; return }
      } catch { /* fallback refresh */ }
      scheduleRefresh()
    }
    es.addEventListener('narration_delta', (ev) => { try { const d = JSON.parse((ev as MessageEvent).data || '{}') as Record<string, unknown>; if (typeof d.delta === 'string') liveNarration.value += d.delta } catch { /* ignore */ } })
    es.addEventListener('narration_reset', () => { liveNarration.value = '' })
    es.addEventListener('update', scheduleRefresh)
    es.addEventListener('round', scheduleRefresh)
    es.addEventListener('tactical_scene', scheduleRefresh)
  } catch { /* ignore */ }
}
watch(gameKey, () => { void loadGame().then(() => { if (game.value) void connectStream() }) })
onMounted(() => { setGestureTrackingActive(true); void loadGame().then(() => { if (game.value) { void connectStream(); void loadTacticalScene() } }) })
onBeforeUnmount(() => { setGestureTrackingActive(false); cleanupResize?.(); speakEpoch += 1; closeStream(); stopAudio() })
</script>

<template>
  <div class="relative h-[100dvh] w-full flex flex-col overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]">
    <!-- Immersive Scene Atmospheric Backdrop -->
    <div class="pointer-events-none fixed inset-0 z-0 overflow-hidden">
      <div
        class="absolute inset-0 bg-cover bg-center scale-[1.03]"
        :class="mode === 'dark' ? 'opacity-[0.18]' : 'opacity-[0.06]'"
        :style="{ backgroundImage: `url('${sceneBackdropUrl}')` }"
      />
      <div
        class="absolute inset-0"
        :style="mode === 'dark'
          ? 'background: radial-gradient(ellipse 75% 45% at 50% 0%, var(--accent-glow), transparent 60%), linear-gradient(180deg, rgba(8,11,19,0.55) 0%, rgba(8,11,19,0.92) 52%, rgba(8,11,19,0.98) 100%);'
          : 'background: linear-gradient(180deg, rgba(243,241,235,0.75) 0%, rgba(243,241,235,0.95) 100%);'"
      />
    </div>

    <!-- Grand Immersive Play Header -->
    <header class="relative z-10 h-[54px] shrink-0 px-3.5 md:px-5 border-b border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] backdrop-blur-xl flex items-center justify-between gap-3">
      <div class="flex items-center gap-3 min-w-0">
        <DfButton size="icon" variant="outline" @click="router.push('/overview')">
          <ArrowLeft class="h-4 w-4" />
        </DfButton>
        <div class="min-w-0">
          <h1 class="df-display text-[17px] font-bold text-[var(--text-primary)] truncate leading-tight">
            {{ game?.world_name || gameKey || t('navPlay') }}
          </h1>
          <p v-if="game" class="text-[11px] text-[var(--text-muted)] truncate">
            {{ ruleDisplayName }} · {{ t('roundLabel', { round: game.round_number || 1 }) }}
          </p>
        </div>
      </div>

      <!-- Centered Live Turn Strip with Circular Monogram Avatars -->
      <div v-if="game?.table_surface?.turn_strip?.length" class="hidden lg:flex items-center gap-1.5 px-2">
        <span
          v-for="item in game.table_surface.turn_strip.slice(0, 8)"
          :key="item.id"
          :title="item.name"
          class="h-7 pl-1 pr-2.5 rounded-full border text-[11px] font-medium inline-flex items-center gap-1.5"
          :class="item.state === 'active'
            ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : item.state === 'submitted'
              ? 'border-emerald-400/50 bg-emerald-500/15 text-emerald-400'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
        >
          <PortraitImage
            :portrait="players.find(p => p.user_id === item.id || p.character_name === item.name)?.character_sheet?.portrait"
            :rule-id="game?.rule_id"
            :seed="item.id || item.name"
            :name="item.name"
            :size="20"
            class="shrink-0"
          />
          <span class="truncate max-w-[76px]">{{ item.name }}</span>
        </span>
      </div>

      <div class="flex items-center gap-1.5">
        <DfButton size="xs" :variant="boardOpen ? 'primary' : 'outline'" @click="toggleBoard">
          <Compass class="h-3.5 w-3.5" />
          <span class="hidden sm:inline">{{ t('tacticalBoard') }}</span>
        </DfButton>
        <DfButton size="icon" variant="ghost" :title="t('cinemaMode')" @click="cinemaMode = !cinemaMode">
          <Minimize2 v-if="cinemaMode" class="h-4 w-4 text-[var(--accent-strong)]" />
          <Maximize2 v-else class="h-4 w-4" />
        </DfButton>
        <DfButton
          v-if="!cinemaMode"
          size="icon"
          variant="ghost"
          :title="t('mirrorDock')"
          @click="dockSide = dockSide === 'left' ? 'right' : 'left'"
        >
          <PanelRight v-if="dockSide === 'left'" class="h-4 w-4" />
          <PanelLeft v-else class="h-4 w-4" />
        </DfButton>
        <DfButton size="icon" variant="ghost" @click="toggleThemeMode">
          <Sun v-if="mode === 'dark'" class="h-4 w-4" />
          <Moon v-else class="h-4 w-4" />
        </DfButton>
      </div>
    </header>

    <!-- Adaptive Atmospheric Scene Banner (dark art in Dark mode, warm parchment in Light mode) -->
    <div
      v-if="game && !cinemaMode && !boardOpen"
      class="relative z-10 h-11 shrink-0 px-4 md:px-5 border-b border-[var(--border-subtle)] overflow-hidden flex items-center justify-between gap-4"
      :class="mode === 'dark' ? 'df-on-media' : 'bg-[var(--glass-bg)]'"
    >
      <div
        v-if="mode === 'dark'"
        class="pointer-events-none absolute inset-0 bg-cover bg-center opacity-35"
        :style="{ backgroundImage: `url('${sceneBackdropUrl}')` }"
      />
      <div
        v-if="mode === 'dark'"
        class="pointer-events-none absolute inset-0"
        style="background: linear-gradient(90deg, rgba(8,11,19,0.92) 0%, rgba(8,11,19,0.72) 55%, rgba(8,11,19,0.92) 100%);"
      />
      <div class="relative z-10 flex items-center gap-2.5 min-w-0 flex-1 overflow-hidden">
        <span class="text-[10.5px] font-bold uppercase tracking-wider text-[var(--accent-strong)] shrink-0">{{ t('currentScene') }}</span>
        <span class="text-xs truncate min-w-0 flex-1" :class="mode === 'dark' ? 'text-slate-200' : 'text-[var(--text-primary)]'">{{ game.scene || game.world_name }}</span>
      </div>
      <div class="relative z-10 flex items-center gap-2 shrink-0">
        <span
          v-if="sseDisconnected"
          class="px-2 py-0.5 rounded-full text-[10.5px] bg-amber-500/20 border border-amber-400/40 text-amber-300"
        >
          {{ t('sseReconnecting') }}
        </span>
        <span
          class="px-2 py-0.5 rounded-full text-[10.5px] font-mono whitespace-nowrap"
          :class="mode === 'dark' ? 'bg-black/50 border border-white/15 text-slate-200' : 'bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] text-[var(--text-secondary)]'"
        >
          {{ t('roundLabel', { round: game.round_number || 1 }) }}
        </span>
      </div>
    </div>

    <!-- Centered Empty / Error Recovery State -->
    <div v-if="!gameKey || (!loading && !game)" class="relative z-10 flex-1 grid place-items-center p-6">
      <div class="df-hero-frame df-liquid-glass max-w-md w-full rounded-3xl p-8 text-center space-y-4">
        <p v-if="showEyebrow" class="df-eyebrow">ADVENTURE TABLE</p>
        <h2 class="df-display text-xl font-bold text-[var(--text-primary)]">
          {{ loadError || t('chooseSavePrompt') }}
        </h2>
        <p class="text-xs text-[var(--text-muted)]">{{ t('overviewSubtitle') }}</p>
        <div class="flex items-center justify-center gap-2.5 pt-2">
          <DfButton variant="primary" size="md" @click="router.push('/overview')">
            <ArrowLeft class="h-4 w-4" />
            <span>{{ t('backToOverview') }}</span>
          </DfButton>
          <DfButton v-if="gameKey" variant="outline" size="md" @click="loadGame">
            <RefreshCw class="h-4 w-4" />
            <span>{{ t('refresh') }}</span>
          </DfButton>
        </div>
      </div>
    </div>

    <!-- Main Play Workspace Body -->
    <div v-else class="relative z-10 flex-1 min-h-0 flex overflow-hidden" :class="dockSide === 'right' ? 'flex-row-reverse' : 'flex-row'">
      <template v-if="!cinemaMode">
        <nav class="w-14 shrink-0 border-x border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] backdrop-blur-xl flex flex-col items-center py-2.5 gap-1.5 select-none">
          <button
            v-for="tab in ([
              { id: 'character', label: t('character'), icon: User },
              { id: 'party', label: t('party'), icon: Users },
              { id: 'scene', label: t('scene'), icon: Compass },
              { id: 'gm', label: t('gmWorkbench'), icon: Sliders },
            ] as const)"
            :key="tab.id"
            type="button"
            :title="tab.label"
            class="w-11 py-1.5 rounded-xl flex flex-col items-center justify-center gap-0.5 transition-colors cursor-pointer border"
            :class="sidebarOpen && activeTab === tab.id
              ? 'bg-[var(--bg-active)] border-[var(--accent-border)] text-[var(--accent-strong)]'
              : 'border-transparent text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)]'"
            @click="if (sidebarOpen && activeTab === tab.id) { sidebarOpen = false; mobileDrawerOpen = false } else { activeTab = tab.id; sidebarOpen = true; mobileDrawerOpen = true }"
          >
            <component :is="tab.icon" class="h-[17px] w-[17px]" />
            <span class="text-[9.5px] leading-none truncate max-w-[42px]">{{ tab.label.slice(0, 2) }}</span>
          </button>
        </nav>

        <!-- Single Responsive PlaySidebar (mobile slide-over + desktop docked) -->
        <div
          v-if="mobileDrawerOpen && game"
          class="md:hidden fixed inset-0 z-30 bg-black/60"
          @click="mobileDrawerOpen = false"
        />
        <aside
          v-if="(sidebarOpen || mobileDrawerOpen) && game"
          class="min-h-0 flex-col bg-[var(--glass-bg)] backdrop-blur-xl border-[var(--border-subtle)]"
          :class="[
            mobileDrawerOpen ? 'fixed inset-y-0 left-0 z-40 flex w-[84vw] max-w-[340px] bg-[var(--bg-surface-1)] border-r shadow-2xl md:static md:z-auto md:w-auto md:max-w-none md:shadow-none md:bg-[var(--glass-bg)]' : 'hidden md:flex',
            sidebarOpen ? 'md:flex' : 'md:hidden',
            dockSide === 'left' ? 'md:border-r' : 'md:border-l',
          ]"
          :style="sidebarOpen ? { width: `${dockWidth}px` } : undefined"
        >
          <div class="md:hidden h-11 px-3.5 border-b border-[var(--border-subtle)] flex items-center justify-between shrink-0">
            <strong class="text-xs font-bold text-[var(--accent-strong)] truncate">{{ game.world_name || gameKey }}</strong>
            <button type="button" class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)]" @click="mobileDrawerOpen = false">
              <X class="h-4 w-4" />
            </button>
          </div>
          <PlaySidebar
            :game="game"
            :players="players"
            :npcs="npcs"
            :private-messages="privateMessages"
            :scenes="scenesList"
            :active-scene-id="activeScene?.canonical_id"
            :scene-backdrop-url="sceneBackdropUrl"
            :active-user-id="activeUserId"
            :game-key="gameKey"
            :active-tab="activeTab"
            :party-split-opposite="partySplitOpposite"
            :busy="submitting"
            @open-board="mobileDrawerOpen = false; toggleBoard()"
            @select-scene="mobileDrawerOpen = false; boardOpen = true; handleSelectScene($event)"
            @select-user="selectPlayUser"
            @open-map-page="router.push({ name: 'map', query: { game: gameKey } })"
            @traveled="loadGame"
            @open-edit-char="mobileDrawerOpen = false; editingPlayer = $event"
            @toggle-party-split="partySplitOpposite = !partySplitOpposite"
            @toggle-pause="togglePause"
            @advance-round="handleAdvanceRound"
            @rollback-round="handleRollbackRound"
            @open-recap="mobileDrawerOpen = false; recapModalOpen = true"
            @open-invite="mobileDrawerOpen = false; inviteModalOpen = true"
            @generate-scene-art="handleGenerateSceneArt"
            @open-memory="router.push({ name: 'memory', query: { game: gameKey } })"
            @open-lorebook="router.push({ name: 'lorebook', query: { game: gameKey } })"
            @open-characters="router.push({ name: 'characters', query: { game: gameKey } })"
            @jump-round="mobileDrawerOpen = false; chronicleRef?.scrollToRound?.($event)"
            @add-pin="handlePin"
            @delete-pin="handleDeletePin"
          />
        </aside>

        <!-- Drag Resizer -->
        <div
          v-if="sidebarOpen"
          class="hidden md:block w-1 shrink-0 cursor-col-resize hover:bg-[var(--accent)]/50 transition-colors"
          @pointerdown="startResize"
        />
      </template>

      <!-- Center Stage -->
      <div class="flex-1 min-w-0 min-h-0 flex flex-col">
        <div class="flex-1 min-h-0 flex flex-col lg:flex-row overflow-hidden">
          <div v-if="boardOpen" class="flex-1 min-w-0 min-h-0 p-2 sm:p-3">
            <TacticalBoardPanel
              :scene="activeScene"
              :scenes="scenesList"
              :game-key="gameKey"
              :creating="creatingBoard"
              @quick-battle="createQuickBattle"
              @select-scene="handleSelectScene"
              @import-scene="handleImportScene"
              @delete-scene="handleDeleteScene"
              @move-token="handleMoveToken"
              @update-token="handleUpdateToken"
              @add-token="handleAddToken"
              @delete-token="handleDeleteToken"
              @add-wall="handleAddWall"
              @add-light="handleAddLight"
              @update-scene="handleUpdateScene"
              @add-encounter="handleAddEncounter"
              @close="boardOpen = false"
            />
          </div>

          <div
            class="min-h-0 flex flex-col"
            :class="boardOpen ? 'hidden lg:flex w-[clamp(330px,34%,430px)] shrink-0 border-l border-[var(--border-subtle)]' : 'flex-1 min-w-0'"
          >
            <PlayChronicle
              ref="chronicleRef"
              :log="gameLog"
              :players="players" :rule-id="String(game?.rule_id || '')"
              :submitted-actions="game?.multiplayer?.submitted_actions || []"
              :gm-title="gmTitle"
              :compact="boardOpen"
              :busy="submitting"
              :speaking-key="speakingKey"
              :dice-reveal-mode="logDiceRevealMode || String((game as unknown as Record<string, unknown>)?.dice_reveal_mode || '')"
              :check-reveals="checkReveals"
              :live-narration="liveNarration"
              :round-images="roundImages"
              @reroll="handleReroll"
              @select-swipe="handleSelectSwipe"
              @continue="handleContinue"
              @edit="handleEditNarration"
              @pin="handlePin"
              @fact="handleFact"
              @speak="handleSpeak"
              @reveal-check="handleRevealCheck"
            />
          </div>
        </div>

        <PlayCombatLiveBar
          :gameplay="rulesetGameplay"
          :active-user-id="activeUserId"
          @open-combat="rulesetDrawerOpen = true"
        />

        <PlayPendingBanner :game-key="gameKey" :game="game" @refresh="loadGame" />

        <PlayComposer
          :game-key="gameKey"
          :quick-actions="game?.quick_actions || []"
          :action-deck="game?.table_surface?.action_deck || []"
          :skills="activePlayerSkills"
          :director-armed="Boolean(game?.table_chronicle?.director?.armed)"
          :director-text="game?.table_chronicle?.director?.text || ''"
          :gm-title="gmTitle"
          :paused="game?.state === 'paused'"
          :submitting="submitting"
          :board-open="boardOpen"
          :show-combat-btn="hasAuthoritativeCombat"
          :combat-active="Boolean((rulesetGameplay?.combat as Record<string, unknown> | undefined)?.status === 'active')"
          @submit="submitAction"
          @clear-director="handleClearDirector"
          @free-roll="rollModalOpen = true"
          @ask-gm="askGmModalOpen = true"
          @open-director="directorModalOpen = true"
          @open-recap="recapModalOpen = true"
          @open-hub="openHub"
          @open-ruleset="rulesetDrawerOpen = true"
          @open-workbench="deepWorkbenchOpen = true"
          @toggle-board="toggleBoard"
          @toggle-pause="togglePause"
        />
      </div>

      <!-- Opposite-Side Independently Scrollable Party Dock -->
      <aside
        v-if="!cinemaMode && partySplitOpposite && game"
        class="hidden lg:flex w-[272px] shrink-0 flex-col min-h-0 bg-[var(--glass-bg)] backdrop-blur-xl border-[var(--border-subtle)]"
        :class="dockSide === 'left' ? 'border-l' : 'border-r'"
      >
        <div class="h-11 px-4 shrink-0 border-b border-[var(--border-subtle)] flex items-center justify-between">
          <span class="text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
            <Users class="h-3.5 w-3.5" />
            {{ t('party') }} ({{ players.length }})
          </span>
          <button type="button" class="h-6 w-6 rounded grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" @click="partySplitOpposite = false">
            <X class="h-3.5 w-3.5" />
          </button>
        </div>
        <div class="p-3 space-y-2.5 overflow-y-auto flex-1 min-h-0">
          <article
            v-for="p in players"
            :key="p.user_id"
            class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/75 p-3 space-y-1.5"
          >
            <div class="flex items-center justify-between gap-2">
              <strong class="df-display text-sm font-bold text-[var(--text-primary)] truncate">{{ p.character_name }}</strong>
              <span class="text-[10.5px] text-[var(--accent-strong)] font-semibold">Lv.{{ p.character_sheet?.level || 1 }}</span>
            </div>
            <p v-if="p.character_sheet?.max_hp" class="text-[11px] font-mono text-[var(--text-muted)]">
              HP {{ p.character_sheet.hp }} / {{ p.character_sheet.max_hp }}
            </p>
          </article>
        </div>
      </aside>
    </div>

    <PlayToolsModals
      v-model:roll-open="rollModalOpen"
      v-model:ask-gm-open="askGmModalOpen"
      v-model:director-open="directorModalOpen"
      v-model:recap-open="recapModalOpen"
      v-model:invite-open="inviteModalOpen"
      :game-key="gameKey"
      :run-id="game?.run_id"
      :gm-title="gmTitle"
      :active-user-id="activeUserId"
      @refresh="loadGame"
    />

    <PlayTableHubModal
      :open="hubOpen"
      :initial-tab="hubTab"
      :game-key="gameKey"
      :game="game"
      :players="players"
      @close="hubOpen = false"
      @refresh="loadGame"
    />

    <PlayCharacterModal
      :open="Boolean(editingPlayer)"
      :game-key="gameKey" :rule-id="String(game?.rule_id || '')"
      :player="editingPlayer"
      @close="editingPlayer = null"
      @refresh="loadGame"
    />

    <RulesetPlayDrawer
      v-model:open="rulesetDrawerOpen"
      :game-key="gameKey"
      :players="players"
      :active-user-id="activeUserId"
      @gameplay-updated="(gp) => { rulesetGameplay = gp }"
      @refresh="loadGame"
    />

    <PlayDeepPanelsModal
      v-model:open="deepWorkbenchOpen"
      :game-key="gameKey"
      :game="game"
      :players="players"
      :active-user-id="activeUserId"
      @refresh="loadGame"
    />
  </div>
</template>
