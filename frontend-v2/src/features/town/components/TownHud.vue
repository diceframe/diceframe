<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useTownStore } from '../store'
import TownIcon from './TownIcon.vue'

const store = useTownStore()
const router = useRouter()

const stageMinimized = ref(false)
const displayPopoverOpen = ref(false)
const trpgFeedOpen = computed({
  get: () => store.trpgFeedOpen,
  set: (v: boolean) => {
    store.trpgFeedOpen = v
  },
})
const trpgFeedTab = ref<'all' | 'drama' | 'checks'>('all')
const wwTargetId = ref('')
const scenarioActionBusy = ref(false)
let lastAutoOpenedTownId = ''

const werewolfState = computed(() =>
  store.activeTown?.scenarioKind === 'werewolf' ? (store.activeTown.werewolfGame ?? null) : null,
)
const werewolfAliveCount = computed(
  () => (werewolfState.value?.seats ?? []).filter((s) => s.alive).length,
)
const battleRoyaleState = computed(() =>
  store.activeTown?.scenarioKind === 'battle_royale' ? (store.activeTown.battleRoyale ?? null) : null,
)
const brAliveCount = computed(
  () => (battleRoyaleState.value?.survivors ?? []).filter((s) => s.alive).length,
)
const councilVoteState = computed(() =>
  store.activeTown?.scenarioKind === 'council_vote' ? (store.activeTown.councilVote ?? null) : null,
)
const relicHuntState = computed(() =>
  store.activeTown?.scenarioKind === 'relic_hunt' ? (store.activeTown.relicHunt ?? null) : null,
)
const isMysteryMode = computed(() => (store.activeTown?.scenarioKind || 'mystery') === 'mystery')
const isSliceOfLifeMode = computed(() => store.activeTown?.scenarioKind === 'slice_of_life')
const activeScenarioHud = computed(() => {
  const kind = store.activeTown?.scenarioKind || 'mystery'
  return store.copy.v4.scenarioHud[kind] ?? store.copy.v4.scenarioHud.mystery
})

watch(
  () => store.activeTown?.id,
  (tid) => {
    if (!tid || tid === lastAutoOpenedTownId) return
    lastAutoOpenedTownId = tid
    const sk = store.activeTown?.scenarioKind
    if (sk === 'werewolf' || sk === 'battle_royale' || sk === 'council_vote' || sk === 'relic_hunt') {
      store.trpgFeedOpen = true
      store.sidePanelCollapsed = true
    }
  },
  { immediate: true },
)

async function stepWerewolf(action: 'next_phase' | 'toggle_hide' | 'reset') {
  if (scenarioActionBusy.value) return
  scenarioActionBusy.value = true
  try {
    await store.runWerewolfAction({
      action,
      targetNpcId: action === 'next_phase' ? wwTargetId.value : '',
    })
  } finally {
    scenarioActionBusy.value = false
  }
}

async function stepBattleRoyale(action: 'advance_ring' | 'reset') {
  if (scenarioActionBusy.value) return
  scenarioActionBusy.value = true
  try {
    await store.runBattleRoyaleAction({ action })
  } finally {
    scenarioActionBusy.value = false
  }
}

interface TrpgFeedTurnLine {
  id: string
  speakerId: string
  speakerName: string
  listenerName: string
  speechText: string
  thoughtText: string
}

interface TrpgFeedItem {
  id: string
  kind: 'drama' | 'check'
  day: number
  timeLabel: string
  speakerId?: string
  speakerName: string
  partnerName?: string
  locationLabel?: string
  causeLabel?: string
  beatText?: string
  effectText?: string
  actionText?: string
  speechText: string
  thoughtText?: string
  turns?: TrpgFeedTurnLine[]
  badgeText?: string
  badgeTone?: 'good' | 'bad' | 'neutral'
}

const trpgFeedItems = computed<TrpgFeedItem[]>(() => {
  const town = store.activeTown
  if (!town) return []
  const npcNameById = new Map<string, string>(town.npcs.map((n) => [n.id, n.name]))
  const items: TrpgFeedItem[] = []

  // liveEvents is stored newest-first (index 0 is latest)
  const events = (town.liveEvents ?? []).slice(0, 20)
  for (const ev of events) {
    const locText = formatLocation(ev.locationId || '')
    const rawTurns = ev.turns ?? []
    if (rawTurns.length === 0) continue

    const turnLines: TrpgFeedTurnLine[] = rawTurns.map((t, ti) => {
      const fallbackPartnerId = t.speakerId === ev.speakerAId ? ev.speakerBId : ev.speakerAId
      const resolvedListener =
        t.listenerName ||
        (t.listenerId ? npcNameById.get(t.listenerId) : '') ||
        npcNameById.get(fallbackPartnerId) ||
        ''
      return {
        id: `${ev.id}-t${ti}`,
        speakerId: t.speakerId,
        speakerName: t.speakerName || npcNameById.get(t.speakerId) || '',
        listenerName: resolvedListener && resolvedListener !== t.speakerName ? resolvedListener : '',
        speechText: t.speech || '',
        thoughtText: t.innerThought || '',
      }
    })

    const causeKey = ev.triggerCause || ''
    const rawCause = (ev.topicCause || '').trim()
    const causeLabel =
      rawCause && !store.copy.v4.triggerCauseLabels[rawCause]
        ? rawCause
        : store.copy.v4.triggerCauseLabels[causeKey || rawCause] || ''

    const effectText = ev.worldEffect ? store.copy.v4.formatWorldEffect(ev.worldEffect) : ''
    const beatText = ev.scenarioBeat ? store.copy.v4.formatScenarioBeat(ev.scenarioBeat) : ''
    const firstTurn = turnLines[0]

    items.push({
      id: ev.id,
      kind: 'drama',
      day: Number(ev.day || town.day || 1),
      timeLabel: ev.timeText || '',
      speakerId: firstTurn.speakerId,
      speakerName: firstTurn.speakerName,
      partnerName: firstTurn.listenerName,
      locationLabel: locText,
      causeLabel,
      beatText,
      effectText,
      actionText: ev.hearsay || '',
      speechText: firstTurn.speechText,
      thoughtText: firstTurn.thoughtText,
      turns: turnLines,
      badgeText: ev.clueTitle || '',
      badgeTone: ev.clueTitle ? 'good' : 'neutral',
    })
  }

  // checkLog is also stored newest-first (index 0 is latest)
  const checks = (town.checkLog ?? []).slice(0, 12)
  for (const ck of checks) {
    const isOk = ck.outcome === 'success' || ck.outcome === 'crit_success'
    items.push({
      id: `ck-${ck.id}`,
      kind: 'check',
      day: Number(ck.day || town.day || 1),
      timeLabel: `D${ck.day}`,
      speakerName: ck.targetName || ck.skill,
      speechText: ck.approach || ck.skill,
      thoughtText: ck.unlockedClue ? ck.unlockedClue.clueKey : '',
      badgeText: `d${ck.dieSides}=${ck.roll} (${ck.total}/${ck.dc})`,
      badgeTone: isOk ? 'good' : 'bad',
    })
  }
  if (trpgFeedTab.value === 'drama') return items.filter((it) => it.kind === 'drama')
  if (trpgFeedTab.value === 'checks') return items.filter((it) => it.kind === 'check')
  return items
})

const trpgFeedGrouped = computed(() => {
  const list = trpgFeedItems.value
  let lastDay = -1
  return list.map((item) => {
    const showDayHeader = item.day !== lastDay
    lastDay = item.day
    return { item, showDayHeader }
  })
})

function toggleTrpgFeed() {
  trpgFeedOpen.value = !trpgFeedOpen.value
  if (trpgFeedOpen.value) {
    store.sidePanelCollapsed = true
    displayPopoverOpen.value = false
  }
}

const uiScalePct = computed(() => Math.round(store.uiScale * 100))

function onUiScaleInput(e: Event) {
  const val = Number((e.target as HTMLInputElement).value)
  store.setUiScale(val / 100)
}

const SHICHEN = ['子时', '丑时', '寅时', '卯时', '辰时', '巳时', '午时', '未时', '申时', '酉时', '戌时', '亥时']

const clockDisplay = computed(() => {
  const town = store.activeTown
  if (!town) return '08:00'
  const m = Math.floor(town.minutesOfDay) % 1440
  const hh = String(Math.floor(m / 60)).padStart(2, '0')
  const mm = String(m % 60).padStart(2, '0')
  if (town.timeFormat === 'ancient_chinese') {
    const idx = Math.floor(((m + 60) % 1440) / 120)
    const half = ((m + 60) % 120) < 60 ? '初' : '正'
    return `${SHICHEN[idx]}${half} · ${hh}:${mm}`
  }
  return `${hh}:${mm}`
})

const clockWeatherIcon = computed(() => {
  const town = store.activeTown
  if (!town) return 'sun'
  if (town.weather === 'rainy') return 'rain'
  const m = Math.floor(town.minutesOfDay) % 1440
  return m >= 1170 || m < 345 ? 'moon' : 'sun'
})

function toggleDisplayPopover() {
  displayPopoverOpen.value = !displayPopoverOpen.value
  if (displayPopoverOpen.value) {
    store.sidePanelCollapsed = true
  }
}

function toggleCodexPanel() {
  store.sidePanelCollapsed = !store.sidePanelCollapsed
  if (!store.sidePanelCollapsed) {
    displayPopoverOpen.value = false
    trpgFeedOpen.value = false
  }
}

const currentPhaseText = computed(() => {
  if (werewolfState.value) {
    return store.copy.v4.werewolfPhases[werewolfState.value.phase] || werewolfState.value.phase
  }
  if (battleRoyaleState.value) {
    return store.copy.v4.battleRoyaleTideLabel(battleRoyaleState.value.tideRing, battleRoyaleState.value.maxRings)
  }
  if (councilVoteState.value) {
    return store.copy.v4.councilPhases[councilVoteState.value.phase] || councilVoteState.value.phase
  }
  if (relicHuntState.value) {
    return store.copy.v4.relicNames[relicHuntState.value.relicKey] || relicHuntState.value.relicKey
  }
  const sc = store.activeTown?.scenario
  if (!sc) return ''
  return sc.currentPhase || sc.phases?.[sc.phaseIndex ?? 0] || ''
})

const clues = computed(() => store.activeTown?.scenario?.clues ?? [])
const fateClues = computed(() => store.activeTown?.fateSeed?.clues ?? [])
const unlockedClueCount = computed(
  () => clues.value.filter((c) => c.unlocked).length + fateClues.value.filter((c) => c.discovered).length,
)
const totalClueCount = computed(() => clues.value.length + fateClues.value.length)
const doomClock = computed(() => store.activeTown?.doomClock ?? null)
const hasEnding = computed(() => Boolean(store.activeTown?.endingState))

const timelineFrames = computed(() => store.activeTown?.timelineHistory ?? [])

const speakerNpc = computed(() => {
  const t = store.activeStageTurn
  if (!t || !store.activeTown) return null
  return store.activeTown.npcs.find((n) => n.id === t.speakerId) ?? null
})

const listenerNpc = computed(() => {
  const t = store.activeStageTurn
  if (!t?.listenerId || !store.activeTown) return null
  return store.activeTown.npcs.find((n) => n.id === t.listenerId) ?? null
})

const orderedWardrobe = computed(() => {
  const curWorld = store.activeTown?.themeId || 'qingyun'
  const list = [...store.wardrobe]
  list.sort((a, b) => {
    const aSame = a.worldId === curWorld ? 0 : 1
    const bSame = b.worldId === curWorld ? 0 : 1
    return aSame - bSame
  })
  return list
})

const minimapBgUrl = computed(() => {
  const town = store.activeTown
  if (!town) return ''
  if (store.hd2dMinimapUrl) return store.hd2dMinimapUrl
  if (town.mapUrl?.startsWith('/api/town/custom-maps/')) return town.mapUrl
  return town.thumbnailUrl || town.mapUrl || `/v2-assets/town-assets/worlds/${town.themeId || 'qingyun'}/thumbnail.jpg`
})

function formatLocation(locId: string): string {
  const town = store.activeTown
  if (!town) return locId
  const loc = town.locations?.find((l) => l.id === locId)
  if (loc?.name) return loc.name
  return town.themeLabels?.landmarks?.[locId] || store.copy.v2.regionNames[locId] || locId
}

function goBackLobby() {
  store.stopSimulationLoop()
  void router.push('/town')
}

function cycleSpeed() {
  const nextSpeed = store.timeSpeed === 0.5 ? 1 : store.timeSpeed === 1 ? 2 : 0.5
  store.setSimulationSpeed(nextSpeed)
}

function onMinimapClick(e: MouseEvent) {
  const el = e.currentTarget as HTMLElement | null
  if (!el) return
  const rect = el.getBoundingClientRect()
  const nx = (e.clientX - rect.left) / Math.max(1, rect.width)
  const ny = (e.clientY - rect.top) / Math.max(1, rect.height)
  store.panCameraToNorm(nx, ny)
}

function onReplayRange(e: Event) {
  const val = Number((e.target as HTMLInputElement).value)
  if (!store.replayMode) store.enterReplayMode()
  store.scrubReplay(val)
}

function onHotkeys(e: KeyboardEvent) {
  const tag = (e.target as HTMLElement | null)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
  if (e.key === '1') {
    store.toggleAvatarMode()
  } else if (e.key === '2') {
    store.openDiceCheck()
  } else if (e.key === '3') {
    store.worldForgeOpen = !store.worldForgeOpen
  } else if (e.key === '4') {
    store.godDirectorOpen = !store.godDirectorOpen
  } else if (e.key === '5') {
    store.dfImportOpen = !store.dfImportOpen
  } else if (e.key === '6') {
    store.worldIntroOpen = !store.worldIntroOpen
  } else if (e.key.toLowerCase() === 'e' && store.avatarMode && store.nearbyInteractable) {
    e.preventDefault()
    const near = store.nearbyInteractable
    if (near.targetType === 'npc') {
      store.openDialogue(near.targetId)
    } else {
      store.openDiceCheck({ targetType: 'object', targetId: near.targetId, name: near.name })
    }
  } else if (e.key === 'Escape') {
    displayPopoverOpen.value = false
  }
}

onMounted(() => window.addEventListener('keydown', onHotkeys))
onBeforeUnmount(() => window.removeEventListener('keydown', onHotkeys))
</script>

<template>
  <div v-if="store.activeTown" class="tw-rpg-hud" :style="{ '--tw-ui-scale': String(store.uiScale) }">
    <!-- TOP-LEFT: Sculpted Diegetic World Crest & Time Chronometer (NO full-width SaaS top bar!) -->
    <div class="tw-corner-tl">
      <div class="tw-crest-cluster tw-glass-dark">
        <button
          data-df-ui="town"
          class="tw-shield-btn"
          :title="store.copy.v2.backToLobbyBtn"
          @click="goBackLobby"
        >
          <TownIcon name="arrow-left" :size="15" />
        </button>

        <div class="tw-crest-meta">
          <div class="tw-crest-title-row">
            <strong class="tw-crest-name">{{ store.activeTown.name }}</strong>
            <span v-if="currentPhaseText" class="tw-act-badge">{{ currentPhaseText }}</span>
          </div>
          <div class="tw-crest-clock-row">
            <span class="tw-clock-readout">
              <TownIcon :name="clockWeatherIcon" :size="12" />
              {{ store.copy.dayFormat(1, store.copy.seasons[store.activeTown.season], store.activeTown.day) }} · {{ clockDisplay }}
            </span>
            <span
              v-if="werewolfState"
              class="tw-doom-pill rising"
              @click="trpgFeedOpen = true; store.sidePanelCollapsed = true"
            >
              <TownIcon name="moon" :size="11" />
              {{ store.copy.v4.werewolfAliveCount(werewolfAliveCount, werewolfState.seats.length) }}
            </span>
            <span
              v-else-if="battleRoyaleState"
              class="tw-doom-pill critical"
              @click="trpgFeedOpen = true; store.sidePanelCollapsed = true"
            >
              <TownIcon name="compass" :size="11" />
              {{ store.copy.v4.battleRoyaleTideLabel(battleRoyaleState.tideRing, battleRoyaleState.maxRings) }}
            </span>
            <span
              v-else-if="councilVoteState"
              class="tw-doom-pill rising"
              @click="trpgFeedOpen = true; store.sidePanelCollapsed = true"
            >
              <TownIcon name="scroll" :size="11" />
              {{ store.copy.v4.scenarioKinds.council_vote.title }}
            </span>
            <span
              v-else-if="relicHuntState"
              class="tw-doom-pill rising"
              @click="trpgFeedOpen = true; store.sidePanelCollapsed = true"
            >
              <TownIcon name="sparkles" :size="11" />
              {{ store.copy.v4.relicHolderLabel }}: {{ relicHuntState.holderName }}
            </span>
            <span
              v-else-if="doomClock && doomClock.enabled && doomClock.remaining > 0 && !hasEnding"
              class="tw-doom-pill"
              :class="doomClock.urgency"
              @click="store.openDiceCheck()"
            >
              <TownIcon name="dice" :size="11" />
              {{ store.copy.v4.doomClockRemaining(doomClock.remaining, doomClock.total) }}
            </span>
            <span v-else-if="!hasEnding" class="tw-aquarium-pill">
              {{ store.copy.v4.aquariumBadge }}
            </span>
            <button
              v-if="hasEnding"
              data-df-ui="town"
              class="tw-ending-pill"
              @click="store.endingModalOpen = true"
            >
              <TownIcon name="scroll" :size="11" />
              {{ store.copy.v4.endingModalTitle }}
            </button>
          </div>
        </div>

        <div class="tw-crest-divider" />

        <div class="tw-transport-cluster">
          <button
            data-df-ui="town"
            class="tw-icon-gem"
            :class="{ active: store.isRunning && !store.replayMode }"
            :title="store.isRunning ? store.copy.v2.pauseSim : store.copy.v2.playSim"
            @click="store.replayMode ? store.exitReplayMode() : store.toggleSimulation()"
          >
            <TownIcon :name="store.isRunning && !store.replayMode ? 'pause' : 'play'" :size="13" />
          </button>

          <button
            data-df-ui="town"
            class="tw-icon-gem tw-speed-gem"
            :class="{ active: store.timeSpeed !== 1 }"
            :title="store.copy.v2.paceHint(store.timeSpeed)"
            @click="cycleSpeed"
          >
            {{ store.timeSpeed }}x
          </button>

          <button
            data-df-ui="town"
            class="tw-icon-gem"
            :disabled="store.tickInFlight"
            :title="store.copy.v2.nextBeat"
            @click="store.triggerTickNow()"
          >
            <TownIcon name="step-forward" :size="13" />
          </button>
        </div>
      </div>

      <!-- Compact live scenario notification pill when paused/replay -->
      <div v-if="store.replayMode" class="tw-replay-pill">
        <span class="tw-replay-dot" />
        <span>{{ store.copy.v2.replayScrubLabel(store.replayIndex + 1, timelineFrames.length) }}</span>
        <button data-df-ui="town" class="tw-replay-exit" @click="store.exitReplayMode()">
          {{ store.copy.v2.liveModeBtn }}
        </button>
      </div>

      <!-- Contextual 3-Step Onboarding Ribbon (dismissible & persisted) -->
      <div v-if="!store.onboardingDismissed" class="tw-onboard-card tw-glass-dark">
        <div class="tw-onboard-head">
          <strong>{{ store.copy.v4.onboardingTitle }}</strong>
          <button data-df-ui="town" class="tw-scale-chip" @click="store.dismissOnboarding()">
            {{ store.copy.v4.onboardingDismissBtn }}
          </button>
        </div>
        <ul class="tw-onboard-list">
          <li v-for="(stepText, idx) in activeScenarioHud.onboardingSteps" :key="idx">{{ stepText }}</li>
        </ul>
      </div>
    </div>

    <!-- TOP-RIGHT: Floating RPG Utility Ribbon & Codex Bookmark Toggle -->
    <div class="tw-corner-tr" :class="{ shifted: trpgFeedOpen || !store.sidePanelCollapsed }">
      <div class="tw-util-ribbon tw-glass-dark">
        <button
          data-df-ui="town"
          class="tw-util-btn"
          title="-"
          @click="store.requestCamera('zoom_out')"
        >
          <TownIcon name="zoom-out" :size="14" />
        </button>
        <button
          data-df-ui="town"
          class="tw-util-btn"
          title="+"
          @click="store.requestCamera('zoom_in')"
        >
          <TownIcon name="zoom-in" :size="14" />
        </button>
        <button
          data-df-ui="town"
          class="tw-util-btn"
          :title="store.copy.v2.zoomReset"
          @click="store.requestCamera('reset')"
        >
          <TownIcon name="compass" :size="14" />
        </button>
        <button
          data-df-ui="town"
          class="tw-util-btn"
          :class="{ active: displayPopoverOpen }"
          :title="store.copy.v2.displaySettingsBtn"
          @click="toggleDisplayPopover"
        >
          <TownIcon name="menu" :size="14" />
        </button>
        <div class="tw-util-sep" />
        <button
          data-df-ui="town"
          class="tw-util-text-btn"
          :class="{ active: trpgFeedOpen }"
          @click="toggleTrpgFeed"
        >
          <TownIcon name="book" :size="13" />
          <span>{{ activeScenarioHud.feedBtn }}</span>
        </button>
        <div class="tw-util-sep" />
        <button
          data-df-ui="town"
          class="tw-util-text-btn tw-codex-trigger"
          :class="{ active: !store.sidePanelCollapsed }"
          @click="toggleCodexPanel"
        >
          <TownIcon name="users" :size="13" />
          <span>{{ store.copy.v2.codexTabCast }} ({{ store.activeTown.npcs.length }})</span>
        </button>
      </div>

      <!-- Display / Theme / Audio / AI Setup Popover -->
      <div v-if="displayPopoverOpen" class="tw-scale-popover tw-glass-dark">
        <div class="tw-scale-head">
          <span>{{ store.copy.v4.themeLabel }}</span>
        </div>
        <div class="tw-theme-toggle-row">
          <button
            data-df-ui="town"
            class="tw-scale-chip"
            :class="{ active: store.uiTheme === 'obsidian' }"
            @click="store.setUiTheme('obsidian')"
          >
            {{ store.copy.v4.themeObsidian }}
          </button>
          <button
            data-df-ui="town"
            class="tw-scale-chip"
            :class="{ active: store.uiTheme === 'parchment' }"
            @click="store.setUiTheme('parchment')"
          >
            {{ store.copy.v4.themeParchment }}
          </button>
        </div>

        <div class="tw-scale-head">
          <span>{{ store.copy.v4.soundLabel }}</span>
          <button
            data-df-ui="town"
            class="tw-scale-chip"
            :class="{ active: store.soundEnabled }"
            @click="store.setSoundEnabled(!store.soundEnabled)"
          >
            {{ store.soundEnabled ? store.copy.v4.soundOn : store.copy.v4.soundOff }}
          </button>
        </div>

        <div class="tw-scale-head">
          <span>{{ store.copy.v2.uiScaleLabel }}</span>
          <strong>{{ uiScalePct }}%</strong>
        </div>
        <input
          type="range"
          min="75"
          max="135"
          step="5"
          :value="uiScalePct"
          class="tw-rail-slider"
          @input="onUiScaleInput"
        />
        <div class="tw-scale-presets">
          <button data-df-ui="town" class="tw-scale-chip" :class="{ active: uiScalePct === 85 }" @click="store.setUiScale(0.85)">
            85%
          </button>
          <button data-df-ui="town" class="tw-scale-chip" :class="{ active: uiScalePct === 100 }" @click="store.setUiScale(1)">
            100%
          </button>
          <button data-df-ui="town" class="tw-scale-chip" :class="{ active: uiScalePct === 115 }" @click="store.setUiScale(1.15)">
            115%
          </button>
          <button data-df-ui="town" class="tw-scale-chip" :class="{ active: uiScalePct === 130 }" @click="store.setUiScale(1.3)">
            130%
          </button>
        </div>

        <div v-if="!store.activeShareCode" class="tw-popover-share">
          <div class="tw-scale-head">
            <span>{{ store.copy.shareTitle }}</span>
            <code v-if="store.activeTown.shareCode" class="tw-share-code-pill">
              {{ store.activeTown.id }}:{{ store.activeTown.shareCode }}
            </code>
          </div>
          <div class="tw-popover-share-row">
            <button
              v-if="!store.activeTown.shareCode"
              data-df-ui="town"
              class="town-btn town-btn-green town-btn-sm tw-share-full"
              @click="store.updateShareStatus(false)"
            >
              <TownIcon name="share" :size="13" />
              <span>{{ store.copy.shareEnableBtn }}</span>
            </button>
            <template v-else>
              <button
                data-df-ui="town"
                class="town-btn town-btn-green town-btn-sm tw-share-grow"
                @click="store.copyShareLink()"
              >
                <TownIcon name="share" :size="13" />
                <span>{{ store.copy.shareCopyBtn }}</span>
              </button>
              <button
                data-df-ui="town"
                class="town-btn town-btn-danger town-btn-sm"
                @click="store.updateShareStatus(true)"
              >
                {{ store.copy.shareDisableBtn }}
              </button>
            </template>
          </div>
        </div>

        <button
          data-df-ui="town"
          class="town-btn town-btn-indigo town-btn-sm tw-popover-ai-btn"
          @click="displayPopoverOpen = false; store.aiSetupOpen = true"
        >
          <TownIcon name="sparkles" :size="13" />
          <span>{{ store.copy.v4.aiSetupBtn }}</span>
        </button>
      </div>
    </div>

    <!-- BOTTOM-LEFT: Brass-Framed Tactical Minimap + 6-Slot RPG Action Hotbar -->
    <div class="tw-corner-bl">
      <!-- 6-Slot RPG Hotbar above minimap (2x3 grid, crisp short labels, zero truncation) -->
      <div class="tw-hotbar">
        <button
          data-df-ui="town"
          class="tw-hot-slot"
          :class="{ active: store.avatarMode }"
          :title="store.avatarMode ? store.copy.v2.exitAvatarBtn : store.copy.v2.enterAvatarBtn"
          @click="store.toggleAvatarMode()"
        >
          <span class="tw-hotkey">1</span>
          <TownIcon name="users" :size="14" />
          <span class="tw-hot-label">
            {{ store.avatarMode ? store.copy.v2.hotbarExitAvatar : store.copy.v2.hotbarAvatar }}
          </span>
        </button>

        <button
          data-df-ui="town"
          class="tw-hot-slot brass"
          :title="store.copy.v4.diceModalTitle"
          @click="store.openDiceCheck()"
        >
          <span class="tw-hotkey">2</span>
          <TownIcon name="dice" :size="14" />
          <span class="tw-hot-label">{{ store.copy.v4.hotbarDice }}</span>
        </button>

        <button
          data-df-ui="town"
          class="tw-hot-slot"
          :title="store.copy.v4.forgeTitle"
          @click="store.worldForgeOpen = true"
        >
          <span class="tw-hotkey">3</span>
          <TownIcon name="seed" :size="14" />
          <span class="tw-hot-label">{{ store.copy.v4.hotbarForge }}</span>
        </button>

        <button
          data-df-ui="town"
          class="tw-hot-slot indigo"
          :title="store.copy.v2.godDirectorBtn"
          @click="store.godDirectorOpen = true"
        >
          <span class="tw-hotkey">4</span>
          <TownIcon name="sparkles" :size="14" />
          <span class="tw-hot-label">{{ store.copy.v2.hotbarDirector }}</span>
        </button>

        <button
          data-df-ui="town"
          class="tw-hot-slot"
          :title="store.copy.v2.dfInviteBtn"
          @click="store.dfImportOpen = true"
        >
          <span class="tw-hotkey">5</span>
          <TownIcon name="plus" :size="14" />
          <span class="tw-hot-label">{{ store.copy.v2.hotbarCards }}</span>
        </button>

        <button
          data-df-ui="town"
          class="tw-hot-slot"
          :title="activeScenarioHud.chronicleLabel"
          @click="store.worldIntroOpen = true"
        >
          <span class="tw-hotkey">6</span>
          <TownIcon name="scroll" :size="14" />
          <span class="tw-hot-label">{{ activeScenarioHud.chronicleLabel }}</span>
          <span v-if="isMysteryMode && totalClueCount > 0" class="tw-clue-seal">{{ unlockedClueCount }}/{{ totalClueCount }}</span>
        </button>
      </div>

      <!-- Brass-Framed Tactical Radar Minimap -->
      <div class="tw-radar-frame" @click="onMinimapClick">
        <div class="tw-radar-inner">
          <img v-if="minimapBgUrl" :src="minimapBgUrl" alt="" class="tw-radar-img" />
          <div
            class="tw-radar-viewbox"
            :style="{
              left: `${store.cameraViewportNorm.x * 100}%`,
              top: `${store.cameraViewportNorm.y * 100}%`,
              width: `${store.cameraViewportNorm.w * 100}%`,
              height: `${store.cameraViewportNorm.h * 100}%`,
            }"
          />
          <span
            v-for="dot in store.minimapDots"
            :key="dot.id"
            class="tw-radar-dot"
            :class="{
              player: dot.isPlayer,
              speaking: dot.isSpeaking,
              followed: dot.isFollowed,
            }"
            :style="{ left: `${dot.nx * 100}%`, top: `${dot.ny * 100}%` }"
          />
        </div>
        <span class="tw-compass-n">N</span>
      </div>
    </div>

    <!-- BOTTOM-CENTER: JRPG Visual-Novel Portrait Dialogue Stage + Avatar Skin Tray -->
    <div class="tw-stage-dock" :class="{ shifted: trpgFeedOpen || !store.sidePanelCollapsed }">
      <!-- Avatar Mode Costume Switcher & Walk Controls Tray -->
      <div v-if="store.avatarMode" class="tw-avatar-tray tw-glass-dark">
        <div class="tw-avatar-tray-row">
          <span class="tw-tray-tag">{{ store.copy.v2.avatarSkinLabel }}</span>
          <div class="tw-skin-scroller">
            <button
              v-for="skin in orderedWardrobe"
              :key="skin.id"
              data-df-ui="town"
              class="tw-skin-token"
              :class="{ active: store.avatarSpriteUrl === skin.spriteSheetUrl }"
              :title="skin.label"
              @click="store.updatePlayerProfile({ spriteSheetUrl: skin.spriteSheetUrl, avatarUrl: skin.portraitUrl })"
            >
              <img :src="skin.portraitUrl" :alt="skin.label" />
            </button>
          </div>
        </div>
        <div class="tw-walk-guide">{{ store.copy.v2.avatarWalkGuide }}</div>
      </div>

      <!-- Minimized Subtitle Chip when player hides dialogue stage -->
      <button
        v-if="stageMinimized"
        data-df-ui="town"
        class="tw-stage-restore tw-glass-dark"
        @click="stageMinimized = false"
      >
        <TownIcon name="message" :size="14" />
        <span class="tw-restore-line">
          <strong v-if="store.activeStageTurn">{{ store.activeStageTurn.speakerName }}:</strong>
          {{ store.activeStageTurn?.speech || store.copy.v2.stageListening }}
        </span>
        <span class="tw-restore-chip">{{ store.copy.v2.expandStageBtn }}</span>
      </button>

      <!-- Full JRPG Portrait Dialogue Box -->
      <div v-else class="tw-jrpg-stage tw-rpg-panel">
        <!-- Protruding Speaker Bust Portrait -->
        <div
          v-if="speakerNpc?.avatarUrl"
          class="tw-portrait-bezel speaker"
          @click="store.inspectNpc(speakerNpc.id, true)"
        >
          <img :src="speakerNpc.avatarUrl" :alt="speakerNpc.name" />
        </div>

        <div class="tw-jrpg-body">
          <!-- Nameplate & Meta Ribbon -->
          <div class="tw-jrpg-header">
            <div class="tw-jrpg-speaker">
              <strong v-if="store.activeStageTurn">{{ store.activeStageTurn.speakerName }}</strong>
              <strong v-else>{{ store.activeTown.name }}</strong>
              <span v-if="store.activeStageTurn?.roleTitle" class="tw-role-tag">
                {{ store.activeStageTurn.roleTitle }}
              </span>
              <span v-if="listenerNpc" class="tw-listener-chip" @click="store.inspectNpc(listenerNpc.id, true)">
                <img v-if="listenerNpc.avatarUrl" :src="listenerNpc.avatarUrl" :alt="listenerNpc.name" />
                <span>{{ store.copy.v2.talkingToLabel(listenerNpc.name) }}</span>
              </span>
            </div>

            <div class="tw-jrpg-meta">
              <span v-if="store.activeStageTurn" class="tw-loc-stamp">
                {{ formatLocation(store.activeStageTurn.locationId) }} · {{ store.activeStageTurn.timeText }}
              </span>
              <button
                data-df-ui="town"
                class="tw-stage-min-btn"
                :title="store.copy.v2.minimizeStageBtn"
                @click="stageMinimized = true"
              >
                <TownIcon name="chevron-down" :size="14" />
              </button>
            </div>
          </div>

          <!-- Stage Action Cue -->
          <p v-if="store.activeStageTurn?.action" class="tw-stage-action">
            {{ store.activeStageTurn.action }}
          </p>

          <!-- Main Spoken Line -->
          <p v-if="store.activeStageTurn" class="tw-jrpg-speech">
            “{{ store.activeStageTurn.speech }}”
          </p>
          <p v-else class="tw-jrpg-speech muted">
            {{ store.copy.v2.stageListening }}
          </p>

          <!-- Warm Amber Inner Monologue Strip (lives cleanly inside dialogue stage, NEVER overlaps on map!) -->
          <div v-if="store.activeStageTurn?.innerThought" class="tw-jrpg-mind">
            <span class="tw-mind-tag">{{ store.copy.v2.mindBadge }}</span>
            <span class="tw-mind-copy">{{ store.activeStageTurn.innerThought }}</span>
          </div>

          <!-- Integrated Chronicle Filmstrip Scrubber -->
          <div v-if="timelineFrames.length > 0" class="tw-chronicle-rail">
            <button
              data-df-ui="town"
              class="tw-live-chip"
              :class="{ live: !store.replayMode }"
              @click="store.replayMode ? store.exitReplayMode() : store.enterReplayMode()"
            >
              <span class="tw-live-led" />
              <span>{{ store.replayMode ? store.copy.v2.replayModeBtn : store.copy.v2.liveModeBtn }}</span>
            </button>
            <input
              type="range"
              min="0"
              :max="Math.max(0, timelineFrames.length - 1)"
              :value="store.replayMode ? store.replayIndex : timelineFrames.length - 1"
              class="tw-rail-slider"
              @input="onReplayRange"
            />
            <span class="tw-rail-count">
              {{ store.replayMode ? store.replayIndex + 1 : timelineFrames.length }}/{{ timelineFrames.length }}
            </span>
            <button
              data-df-ui="town"
              class="tw-fork-mini"
              :title="store.copy.v2.forkTimelineBtn"
              @click="store.forkCurrentTimeline()"
            >
              <TownIcon name="sparkles" :size="11" />
              <span>{{ store.copy.v2.forkTimelineBtn }}</span>
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- WORLD LORE & CLUES CASEBOARD MODAL (Teleported to .town-screen so it never clips under HUD z-index/pointer-events) -->
    <Teleport to=".town-screen">
      <div
        v-if="store.worldIntroOpen"
        class="town-overlay-backdrop"
        @click.self="store.worldIntroOpen = false"
      >
        <div class="tw-card tw-lore-modal">
          <div class="tw-modal-head">
            <div>
              <h3>{{ store.activeTown.scenario?.title || store.activeTown.name }}</h3>
              <p class="tw-modal-sub">{{ store.copy.v2.worldIntroTitle }}</p>
            </div>
            <button data-df-ui="town" class="town-btn" @click="store.worldIntroOpen = false">
              <TownIcon name="close" :size="15" />
            </button>
          </div>

          <p class="tw-scenario-hook">
            {{ store.activeTown.scenario?.hook || store.activeTown.welcomeBanner?.text }}
          </p>

          <div v-if="store.activeTown.scenario?.phases?.length" class="tw-phase-track">
            <span
              v-for="(p, idx) in store.activeTown.scenario.phases"
              :key="p"
              class="tw-phase-pill"
              :class="{ active: idx === (store.activeTown.scenario?.phaseIndex ?? 0) }"
            >
              {{ p }}
            </span>
          </div>

          <div v-if="clues.length" class="tw-clues-section">
            <h4>{{ store.copy.v2.cluesTitle }} ({{ unlockedClueCount }}/{{ clues.length }})</h4>
            <div class="tw-clue-list">
              <div v-for="c in clues" :key="c.id" class="tw-clue-card" :class="{ unlocked: c.unlocked }">
                <div class="tw-clue-title">{{ c.unlocked ? c.title : '???' }}</div>
                <p>{{ c.unlocked ? c.detail : store.copy.v2.cluesLocked }}</p>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- Docked Live TRPG Theater Script Panel (watch AI cast act out scenes + dice checks live!) -->
    <aside v-if="trpgFeedOpen" class="tw-trpg-feed-dock tw-glass-dark">
      <div class="tw-feed-head">
        <strong>{{ activeScenarioHud.feedTitle }}</strong>
        <button data-df-ui="town" class="tw-feed-close" @click="trpgFeedOpen = false">
          <TownIcon name="close" :size="13" />
        </button>
      </div>

      <!-- Live Werewolf Console (active when scenarioKind === 'werewolf') -->
      <section v-if="werewolfState" class="tw-scenario-live-box">
        <div class="tw-sc-head">
          <strong>{{ store.copy.v4.werewolfTitle }}</strong>
          <span class="tw-sc-pill">
            R{{ werewolfState.round }} · {{ store.copy.v4.werewolfAliveCount(werewolfAliveCount, werewolfState.seats.length) }}
          </span>
        </div>
        <div class="tw-sc-phase">
          {{ store.copy.v4.werewolfPhases[werewolfState.phase] || werewolfState.phase }}
        </div>
        <div v-if="werewolfState.winner" class="tw-sc-winner">
          {{ store.copy.v4.werewolfWinnerBanner(werewolfState.winner) }}
        </div>
        <div class="tw-sc-seat-grid">
          <button
            v-for="seat in werewolfState.seats"
            :key="seat.npcId"
            data-df-ui="town"
            class="tw-sc-seat"
            :class="{ dead: !seat.alive, picked: wwTargetId === seat.npcId }"
            :disabled="!seat.alive"
            @click="wwTargetId = wwTargetId === seat.npcId ? '' : seat.npcId"
          >
            <span class="tw-sc-seat-name">{{ seat.name }}</span>
            <span class="tw-sc-seat-role">
              {{
                !seat.alive
                  ? (seat.eliminatedReason === 'exiled_by_vote' ? store.copy.v4.werewolfExiledTag : store.copy.v4.werewolfFallenTag)
                  : werewolfState.hideRoles
                    ? store.copy.v4.werewolfRoles.hidden
                    : (store.copy.v4.werewolfRoles[seat.role] || seat.role)
              }}
            </span>
          </button>
        </div>
        <div class="tw-sc-actions">
          <button
            data-df-ui="town"
            class="tw-sc-btn primary"
            :disabled="scenarioActionBusy || Boolean(werewolfState.winner)"
            @click="stepWerewolf('next_phase')"
          >
            {{ store.copy.v4.werewolfNextPhaseBtn }}
          </button>
          <button
            data-df-ui="town"
            class="tw-sc-btn"
            :disabled="scenarioActionBusy"
            @click="stepWerewolf('toggle_hide')"
          >
            {{ store.copy.v4.werewolfToggleHideBtn(werewolfState.hideRoles) }}
          </button>
          <button
            data-df-ui="town"
            class="tw-sc-btn"
            :disabled="scenarioActionBusy"
            @click="stepWerewolf('reset')"
          >
            {{ store.copy.v4.werewolfResetBtn }}
          </button>
        </div>
        <div v-if="werewolfState.nightLog.length > 0" class="tw-sc-log">
          <div v-for="(entry, i) in werewolfState.nightLog.slice(0, 4)" :key="i" class="tw-sc-log-row">
            <span>R{{ entry.round }}</span>
            <span>{{ store.copy.v4.werewolfLogLabels[entry.event] || entry.event }}</span>
            <strong v-if="entry.targetName">{{ entry.targetName }}</strong>
          </div>
        </div>
      </section>

      <!-- Live Battle Royale Console (active when scenarioKind === 'battle_royale') -->
      <section v-if="battleRoyaleState" class="tw-scenario-live-box br">
        <div class="tw-sc-head">
          <strong>{{ store.copy.v4.battleRoyaleTitle }}</strong>
          <span class="tw-sc-pill">
            {{ store.copy.v4.battleRoyaleAliveCount(brAliveCount, battleRoyaleState.survivors.length) }}
          </span>
        </div>
        <div class="tw-sc-phase">
          {{ store.copy.v4.battleRoyaleTideLabel(battleRoyaleState.tideRing, battleRoyaleState.maxRings) }}
        </div>
        <div class="tw-tide-bar">
          <div
            class="tw-tide-fill"
            :style="{ width: `${Math.min(100, (battleRoyaleState.tideRing / Math.max(1, battleRoyaleState.maxRings)) * 100)}%` }"
          />
        </div>
        <div v-if="battleRoyaleState.winnerName" class="tw-sc-winner">
          {{ store.copy.v4.battleRoyaleWinnerBanner(battleRoyaleState.winnerName) }}
        </div>
        <div class="tw-sc-seat-grid">
          <button
            v-for="sv in battleRoyaleState.survivors"
            :key="sv.npcId"
            data-df-ui="town"
            class="tw-sc-seat"
            :class="{ dead: !sv.alive }"
            @click="sv.alive && store.inspectNpc(sv.npcId, true)"
          >
            <span class="tw-sc-seat-name">{{ sv.name }}</span>
            <span class="tw-sc-seat-role">HP {{ sv.hp }} · K{{ sv.kills }}</span>
          </button>
        </div>
        <div class="tw-sc-actions">
          <button
            data-df-ui="town"
            class="tw-sc-btn primary"
            :disabled="scenarioActionBusy || Boolean(battleRoyaleState.winnerNpcId)"
            @click="stepBattleRoyale('advance_ring')"
          >
            {{ store.copy.v4.battleRoyaleAdvanceBtn }}
          </button>
          <button
            data-df-ui="town"
            class="tw-sc-btn"
            :disabled="scenarioActionBusy"
            @click="stepBattleRoyale('reset')"
          >
            {{ store.copy.v4.battleRoyaleResetBtn }}
          </button>
        </div>
        <div v-if="battleRoyaleState.combatLog.length > 0" class="tw-sc-log">
          <div v-for="(lg, i) in battleRoyaleState.combatLog.slice(0, 4)" :key="i" class="tw-sc-log-row">
            <span>T{{ lg.ring }}</span>
            <span>{{ store.copy.v4.battleRoyaleLogLabels[lg.event] || lg.event }}</span>
            <strong>{{ lg.actor }}{{ lg.target ? ` -> ${lg.target}` : '' }}</strong>
          </div>
        </div>
      </section>

      <!-- Live Council Vote Console (active when scenarioKind === 'council_vote') -->
      <section v-if="councilVoteState" class="tw-scenario-live-box">
        <div class="tw-sc-head">
          <strong>{{ store.copy.v4.councilTitle }}</strong>
          <span class="tw-sc-pill">R{{ councilVoteState.round }}</span>
        </div>
        <div class="tw-sc-phase">
          {{ store.copy.v4.councilTopics[councilVoteState.topicKey] || councilVoteState.topicKey }} ·
          {{ store.copy.v4.councilPhases[councilVoteState.phase] || councilVoteState.phase }}
        </div>
        <div v-if="councilVoteState.winnerName" class="tw-sc-winner">
          {{ store.copy.v4.councilWinnerBanner(councilVoteState.winnerName) }}
        </div>
        <div class="tw-sc-seat-grid">
          <button
            v-for="cand in councilVoteState.candidates"
            :key="cand.npcId"
            data-df-ui="town"
            class="tw-sc-seat"
            @click="store.inspectNpc(cand.npcId, true)"
          >
            <span class="tw-sc-seat-name">{{ cand.name }}</span>
            <span class="tw-sc-seat-role">{{ cand.roleTitle }}</span>
          </button>
        </div>
        <div class="tw-sc-actions">
          <button
            v-if="councilVoteState.phase !== 'verdict'"
            data-df-ui="town"
            class="tw-sc-btn primary"
            @click="store.runCouncilAction({ action: 'next_phase' })"
          >
            {{ store.copy.v4.councilNextPhaseBtn }}
          </button>
          <button
            v-else
            data-df-ui="town"
            class="tw-sc-btn primary"
            @click="store.runCouncilAction({ action: 'reset' })"
          >
            {{ store.copy.v4.councilResetBtn }}
          </button>
        </div>
        <div v-if="councilVoteState.ballots.length > 0" class="tw-sc-log">
          <div v-for="b in councilVoteState.ballots.slice(0, 4)" :key="b.voterId" class="tw-sc-log-row">
            <strong>{{ b.voterName }}</strong>
            <span>-> {{ b.candidateName }}</span>
          </div>
        </div>
      </section>

      <!-- Live Unique Relic Hunt Console (active when scenarioKind === 'relic_hunt') -->
      <section v-if="relicHuntState" class="tw-scenario-live-box">
        <div class="tw-sc-head">
          <strong>{{ store.copy.v4.relicTitle }}</strong>
          <span class="tw-sc-pill">
            {{ store.copy.v4.relicNames[relicHuntState.relicKey] || relicHuntState.relicKey }}
          </span>
        </div>
        <div class="tw-sc-phase">
          {{ store.copy.v4.relicHolderLabel }}: {{ relicHuntState.holderName }}
        </div>
        <div v-if="relicHuntState.holderType === 'player'" class="tw-sc-winner">
          {{ store.copy.v4.relicOwnedBadge }}
        </div>
        <div v-else class="tw-sc-actions">
          <button
            data-df-ui="town"
            class="tw-sc-btn primary"
            @click="store.runRelicAction({ action: 'trade', targetNpcId: relicHuntState.holderId })"
          >
            {{ store.copy.v4.relicTradeBtn }}
          </button>
          <button
            data-df-ui="town"
            class="tw-sc-btn"
            @click="store.runRelicAction({ action: 'steal', targetNpcId: relicHuntState.holderId })"
          >
            {{ store.copy.v4.relicStealBtn }}
          </button>
          <button
            data-df-ui="town"
            class="tw-sc-btn"
            @click="store.runRelicAction({ action: 'ally', targetNpcId: relicHuntState.holderId })"
          >
            {{ store.copy.v4.relicAllyBtn }}
          </button>
        </div>
      </section>

      <!-- Live Mystery Investigation Console (active when scenarioKind === 'mystery') -->
      <section v-if="isMysteryMode" class="tw-scenario-live-box">
        <div class="tw-sc-head">
          <strong>{{ store.activeTown.scenario?.title || store.copy.v4.scenarioKinds.mystery.title }}</strong>
          <span class="tw-sc-pill">{{ unlockedClueCount }}/{{ totalClueCount }}</span>
        </div>
        <div class="tw-sc-phase">{{ currentPhaseText }}</div>
        <div class="tw-sc-actions">
          <button data-df-ui="town" class="tw-sc-btn primary" @click="store.openDiceCheck()">
            {{ store.copy.v4.hotbarDice }}
          </button>
          <button data-df-ui="town" class="tw-sc-btn" @click="store.worldIntroOpen = true">
            {{ store.copy.v2.hotbarClues }}
          </button>
        </div>
      </section>

      <!-- Cozy Slice-of-Life Overview Card (active when scenarioKind === 'slice_of_life') -->
      <section v-else-if="isSliceOfLifeMode" class="tw-scenario-live-box">
        <div class="tw-sc-head">
          <strong>{{ store.activeTown.scenario?.title || store.copy.v4.scenarioKinds.slice_of_life.title }}</strong>
          <span class="tw-sc-pill">
            {{ activeScenarioHud.cozyResidentsCount ? activeScenarioHud.cozyResidentsCount(store.activeTown.npcs.length) : store.activeTown.npcs.length }}
          </span>
        </div>
        <div class="tw-sc-phase">
          {{ currentPhaseText || activeScenarioHud.cozyStatusLabel }}
        </div>
        <div class="tw-sc-actions">
          <button data-df-ui="town" class="tw-sc-btn primary" @click="store.worldForgeOpen = true">
            {{ store.copy.v4.hotbarForge }}
          </button>
          <button data-df-ui="town" class="tw-sc-btn" @click="store.worldIntroOpen = true">
            {{ activeScenarioHud.chronicleLabel }}
          </button>
        </div>
      </section>

      <div class="tw-feed-pace-bar" :class="{ paused: !store.isRunning }" @click="store.toggleSimulation()">
        <span class="tw-pace-dot" :class="{ live: store.isRunning && !store.replayMode }" />
        <span>
          {{
            store.isRunning && !store.replayMode
              ? store.copy.v4.autoPaceRunning(store.timeSpeed === 0 ? 1 : store.timeSpeed)
              : store.copy.v4.autoPacePaused
          }}
        </span>
      </div>

      <div class="tw-feed-tabs">
        <button
          data-df-ui="town"
          class="tw-feed-tab"
          :class="{ active: trpgFeedTab === 'all' }"
          @click="trpgFeedTab = 'all'"
        >
          {{ activeScenarioHud.tabAll }}
        </button>
        <button
          data-df-ui="town"
          class="tw-feed-tab"
          :class="{ active: trpgFeedTab === 'drama' }"
          @click="trpgFeedTab = 'drama'"
        >
          {{ activeScenarioHud.tabDrama }}
        </button>
        <button
          data-df-ui="town"
          class="tw-feed-tab"
          :class="{ active: trpgFeedTab === 'checks' }"
          @click="trpgFeedTab = 'checks'"
        >
          {{ activeScenarioHud.tabChecks }}
        </button>
      </div>
      <div class="tw-feed-scroll">
        <div v-if="trpgFeedGrouped.length === 0" class="tw-feed-empty">
          {{ activeScenarioHud.emptyHint }}
        </div>
        <template v-for="row in trpgFeedGrouped" :key="row.item.id">
          <div v-if="row.showDayHeader" class="tw-feed-day-sep">
            <span>{{ store.copy.v4.feedDayDivider(row.item.day) }}</span>
          </div>
          <article
            class="tw-feed-card"
            :class="{ clickable: Boolean(row.item.speakerId) }"
            @click="row.item.speakerId && store.inspectNpc(row.item.speakerId, true)"
          >
            <div v-if="row.item.beatText" class="tw-feed-beat-banner">
              {{ row.item.beatText }}
            </div>
            <div class="tw-feed-card-top">
              <span class="tw-feed-speaker">{{ row.item.speakerName }}</span>
              <span v-if="row.item.partnerName" class="tw-feed-partner">→ {{ row.item.partnerName }}</span>
              <span v-if="row.item.causeLabel" class="tw-feed-cause">{{ row.item.causeLabel }}</span>
              <span v-if="row.item.badgeText" class="tw-feed-badge" :class="row.item.badgeTone">{{ row.item.badgeText }}</span>
              <span class="tw-feed-meta">{{ row.item.timeLabel }}{{ row.item.locationLabel ? ` · ${row.item.locationLabel}` : '' }}</span>
            </div>
            <template v-if="row.item.turns && row.item.turns.length > 0">
              <div v-for="turn in row.item.turns" :key="turn.id" class="tw-feed-turn-line">
                <p class="tw-feed-speech">
                  <strong class="tw-feed-turn-who">{{ turn.speakerName }}: </strong>{{ turn.speechText }}
                </p>
                <p v-if="turn.thoughtText" class="tw-feed-thought">{{ turn.thoughtText }}</p>
              </div>
            </template>
            <template v-else>
              <p class="tw-feed-speech">{{ row.item.speechText }}</p>
              <p v-if="row.item.thoughtText" class="tw-feed-thought">{{ row.item.thoughtText }}</p>
            </template>
            <p v-if="row.item.effectText" class="tw-feed-effect">{{ row.item.effectText }}</p>
            <p v-else-if="row.item.actionText" class="tw-feed-action">{{ row.item.actionText }}</p>
          </article>
        </template>
      </div>
    </aside>

    <!-- Toast Notification -->
    <Transition name="tw-toast">
      <div v-if="store.toastMessage" class="tw-toast">
        {{ store.toastMessage }}
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.tw-rpg-hud {
  position: fixed;
  inset: 0;
  pointer-events: none;
  z-index: 30;
}

.tw-rpg-hud button,
.tw-rpg-hud input,
.tw-crest-cluster,
.tw-util-ribbon,
.tw-hotbar,
.tw-radar-frame,
.tw-jrpg-stage,
.tw-avatar-tray,
.tw-lore-modal,
.tw-replay-pill,
.tw-stage-restore,
.tw-trpg-feed-dock {
  pointer-events: auto;
}

/* ===== TOP-LEFT: World Crest & Chronometer ===== */
.tw-corner-tl {
  position: fixed;
  top: 14px;
  left: 14px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  transform: scale(var(--tw-ui-scale, 1));
  transform-origin: top left;
}

.tw-crest-cluster {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 7px 11px 7px 8px;
  border-radius: 14px;
}

.tw-shield-btn {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  border: 1px solid rgba(212, 166, 86, 0.45);
  background: linear-gradient(180deg, rgba(46, 56, 78, 0.9), rgba(24, 30, 44, 0.95));
  color: #f2cf83;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.tw-shield-btn:hover {
  border-color: #f2cf83;
  background: rgba(64, 78, 108, 0.96);
}

.tw-crest-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.tw-crest-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tw-crest-name {
  font-family: 'Noto Serif SC', 'Georgia', serif;
  font-size: 15px;
  font-weight: 800;
  color: #f7f0df;
  letter-spacing: 0.04em;
}

.tw-act-badge {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 8px;
  border-radius: 99px;
  background: rgba(212, 166, 86, 0.16);
  border: 1px solid rgba(212, 166, 86, 0.42);
  color: #f2cf83;
  white-space: nowrap;
}

.tw-crest-clock-row {
  display: flex;
  align-items: center;
}

.tw-clock-readout {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11.5px;
  font-weight: 600;
  color: #c7bda7;
}

.tw-crest-divider {
  width: 1px;
  height: 28px;
  background: rgba(212, 166, 86, 0.25);
}

.tw-transport-cluster {
  display: flex;
  align-items: center;
  gap: 5px;
}

.tw-icon-gem {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  border: 1px solid rgba(212, 166, 86, 0.32);
  background: rgba(26, 33, 49, 0.9);
  color: #e6dcc7;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  font-size: 11px;
  font-weight: 800;
}
.tw-icon-gem:hover:not(:disabled) {
  border-color: #f2cf83;
  color: #fff;
}
.tw-icon-gem.active {
  background: linear-gradient(180deg, #c28e3a, #8d6120);
  border-color: #f6d992;
  color: #fffaf0;
}

.tw-replay-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 10px;
  border-radius: 99px;
  background: rgba(74, 24, 24, 0.92);
  border: 1px solid rgba(248, 113, 113, 0.52);
  color: #fecaca;
  font-size: 11.5px;
  font-weight: 700;
}
.tw-replay-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #f87171;
}
.tw-replay-exit {
  border: none;
  border-radius: 99px;
  padding: 2px 8px;
  background: #ef4444;
  color: #fff;
  font-size: 10.5px;
  font-weight: 800;
  cursor: pointer;
}

/* ===== TOP-RIGHT: Floating RPG Utility Ribbon ===== */
.tw-corner-tr {
  position: fixed;
  top: 14px;
  right: 14px;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 8px;
  transition: right 0.22s ease;
  transform: scale(var(--tw-ui-scale, 1));
  transform-origin: top right;
}
.tw-corner-tr.shifted {
  right: 358px;
}

.tw-scale-popover {
  pointer-events: auto;
  width: 210px;
  padding: 11px 12px;
  border-radius: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tw-scale-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  color: #dcd3bf;
}
.tw-scale-head strong {
  color: #f2cf83;
}
.tw-scale-presets {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 4px;
}
.tw-scale-chip {
  padding: 3px 4px;
  border-radius: 6px;
  border: 1px solid rgba(212, 166, 86, 0.24);
  background: rgba(20, 26, 39, 0.86);
  color: #c7bda7;
  font-size: 10.5px;
  font-weight: 700;
  cursor: pointer;
}
.tw-scale-chip.active,
.tw-scale-chip:hover {
  border-color: #f2cf83;
  background: rgba(212, 166, 86, 0.22);
  color: #fef3c7;
}

.tw-util-ribbon {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 5px 7px;
  border-radius: 12px;
}

.tw-util-btn {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: #dcd3bf;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.tw-util-btn:hover {
  background: rgba(212, 166, 86, 0.14);
  border-color: rgba(212, 166, 86, 0.36);
  color: #f2cf83;
}

.tw-util-sep {
  width: 1px;
  height: 20px;
  background: rgba(212, 166, 86, 0.24);
  margin: 0 3px;
}

.tw-util-text-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 30px;
  padding: 0 10px;
  border-radius: 8px;
  border: 1px solid rgba(212, 166, 86, 0.28);
  background: rgba(28, 36, 52, 0.86);
  color: #f0e6d2;
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}
.tw-util-text-btn:hover {
  border-color: #f2cf83;
  color: #fff;
}
.tw-codex-trigger.active {
  background: linear-gradient(180deg, #b68436, #875b1e);
  border-color: #f5d88f;
  color: #fff;
}

/* ===== BOTTOM-LEFT: RPG Hotbar + Brass Radar Minimap ===== */
.tw-corner-bl {
  position: fixed;
  left: 14px;
  bottom: 14px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  transform: scale(var(--tw-ui-scale, 1));
  transform-origin: bottom left;
}

.tw-hotbar {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  width: 274px;
}

.tw-hot-slot {
  position: relative;
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 7px 8px;
  border-radius: 10px;
  border: 1px solid var(--tw-brass-dim);
  background: linear-gradient(180deg, var(--tw-btn-top), var(--tw-btn-bottom));
  color: var(--tw-parchment);
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
  box-shadow: 0 6px 16px rgba(0, 0, 0, 0.24);
  transition: transform 0.12s ease, border-color 0.14s ease, background 0.14s ease;
}
.tw-hot-slot:hover {
  transform: translateY(-1px);
  border-color: #f2cf83;
}
.tw-hot-slot.active {
  background: linear-gradient(180deg, #1b8c68, #126148);
  border-color: #6ee7b7;
  color: #ecfdf5;
}
.tw-hot-slot.indigo {
  border-color: rgba(129, 140, 248, 0.48);
}
.tw-hot-slot.brass {
  border-color: rgba(230, 184, 92, 0.52);
}

.tw-hotkey {
  width: 16px;
  height: 16px;
  border-radius: 4px;
  background: rgba(212, 166, 86, 0.2);
  border: 1px solid rgba(212, 166, 86, 0.42);
  color: #f2cf83;
  font-size: 10px;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.tw-hot-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tw-clue-seal {
  margin-left: auto;
  font-size: 10px;
  font-weight: 800;
  padding: 1px 5px;
  border-radius: 99px;
  background: rgba(224, 90, 90, 0.22);
  color: #fca5a5;
}

.tw-radar-frame {
  position: relative;
  width: 264px;
  height: 148px;
  padding: 4px;
  border-radius: 12px;
  background: linear-gradient(145deg, rgba(212, 166, 86, 0.42), rgba(74, 56, 28, 0.55));
  box-shadow: 0 12px 30px rgba(0, 0, 0, 0.58);
  cursor: pointer;
}

.tw-radar-inner {
  position: relative;
  width: 100%;
  height: 100%;
  border-radius: 8px;
  overflow: hidden;
  background: #0d1320;
}

.tw-radar-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  opacity: 0.92;
  display: block;
}

.tw-radar-viewbox {
  position: absolute;
  border: 1.5px solid #f2cf83;
  background: rgba(242, 207, 131, 0.12);
  pointer-events: none;
}

.tw-radar-dot {
  position: absolute;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  transform: translate(-50%, -50%);
  background: #fbbf24;
  border: 1.5px solid #0f141e;
  pointer-events: none;
}
.tw-radar-dot.speaking {
  width: 9px;
  height: 9px;
  background: #f43f5e;
  box-shadow: 0 0 8px rgba(244, 63, 94, 0.85);
}
.tw-radar-dot.followed {
  background: #38bdf8;
}
.tw-radar-dot.player {
  width: 10px;
  height: 10px;
  background: #34d399;
  box-shadow: 0 0 8px rgba(52, 211, 153, 0.9);
}

.tw-compass-n {
  position: absolute;
  top: 7px;
  right: 10px;
  font-family: Georgia, serif;
  font-size: 10px;
  font-weight: 800;
  color: #f2cf83;
  text-shadow: 0 1px 4px #000;
  pointer-events: none;
}

/* ===== BOTTOM-CENTER: JRPG Portrait Dialogue Stage ===== */
.tw-stage-dock {
  position: fixed;
  bottom: 14px;
  left: calc(50% + 90px);
  transform: translateX(-50%) scale(var(--tw-ui-scale, 1));
  transform-origin: bottom center;
  width: min(650px, calc(100vw - 280px));
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 8px;
  transition: left 0.22s ease, width 0.22s ease;
}
.tw-stage-dock.shifted {
  left: calc(50% - 70px);
  width: min(580px, calc(100vw - 610px));
}

.tw-avatar-tray {
  padding: 7px 12px;
  border-radius: 12px;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.tw-avatar-tray-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.tw-tray-tag {
  font-size: 11px;
  font-weight: 700;
  color: #f2cf83;
  white-space: nowrap;
  flex-shrink: 0;
}

.tw-skin-scroller {
  display: flex;
  align-items: center;
  gap: 6px;
  overflow-x: auto;
  padding: 2px 0;
}

.tw-skin-token {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  padding: 0;
  overflow: hidden;
  border: 2px solid rgba(212, 166, 86, 0.35);
  background: #161d2b;
  flex-shrink: 0;
  cursor: pointer;
  transition: transform 0.14s ease, border-color 0.14s ease;
}
.tw-skin-token:hover {
  transform: scale(1.08);
  border-color: #f2cf83;
}
.tw-skin-token.active {
  border-color: #34d399;
  box-shadow: 0 0 0 2px rgba(52, 211, 153, 0.28);
  transform: scale(1.1);
}
.tw-skin-token img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.tw-walk-guide {
  font-size: 11px;
  color: #a7b4c8;
  letter-spacing: 0.02em;
}

.tw-stage-restore {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 14px;
  border-radius: 12px;
  color: #f5efe0;
  font-size: 13px;
  cursor: pointer;
  text-align: left;
}
.tw-restore-line {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tw-restore-chip {
  font-size: 11px;
  font-weight: 700;
  color: #f2cf83;
  flex-shrink: 0;
}

.tw-jrpg-stage {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 13px 16px 10px;
  border-radius: 16px;
  border: 1.5px solid rgba(212, 166, 86, 0.5);
  box-shadow:
    0 18px 44px rgba(4, 7, 14, 0.68),
    inset 0 1px 0 rgba(242, 207, 131, 0.24);
}

.tw-portrait-bezel {
  width: 82px;
  height: 82px;
  border-radius: 14px;
  overflow: hidden;
  border: 2px solid #d4a656;
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.55), 0 0 0 3px rgba(212, 166, 86, 0.16);
  background: #141a27;
  flex-shrink: 0;
  cursor: pointer;
  margin-top: -22px;
}
.tw-portrait-bezel img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.tw-jrpg-body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.tw-jrpg-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.tw-jrpg-speaker {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  min-width: 0;
}

.tw-jrpg-speaker strong {
  font-family: 'Noto Serif SC', 'Georgia', serif;
  font-size: 15.5px;
  color: #f7e6bf;
  letter-spacing: 0.03em;
}

.tw-role-tag {
  font-size: 10.5px;
  font-weight: 700;
  padding: 1px 7px;
  border-radius: 6px;
  background: rgba(212, 166, 86, 0.16);
  border: 1px solid rgba(212, 166, 86, 0.34);
  color: #e6c687;
}

.tw-listener-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 1px 7px 1px 2px;
  border-radius: 99px;
  background: rgba(30, 41, 59, 0.72);
  border: 1px solid rgba(148, 163, 184, 0.25);
  color: #cbd5e1;
  font-size: 11px;
  cursor: pointer;
}
.tw-listener-chip img {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  object-fit: cover;
}

.tw-jrpg-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.tw-loc-stamp {
  font-size: 11px;
  color: var(--tw-parchment-dim);
  white-space: nowrap;
}

.tw-stage-min-btn {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-btn-top);
  color: var(--tw-parchment-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.tw-stage-min-btn:hover {
  border-color: var(--tw-brass);
  color: var(--tw-parchment);
}

.tw-stage-action {
  margin: 0;
  font-size: 11.5px;
  font-style: italic;
  color: var(--tw-parchment-muted);
}

.tw-jrpg-speech {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.56;
  color: var(--tw-parchment);
  font-weight: 500;
}
.tw-jrpg-speech.muted {
  color: var(--tw-parchment-dim);
  font-size: 13px;
}

.tw-jrpg-mind {
  display: flex;
  align-items: baseline;
  gap: 7px;
  padding: 5px 9px;
  border-radius: 8px;
  background: var(--tw-brass-faint);
  border-left: 2.5px solid var(--tw-brass);
  font-size: 12px;
  line-height: 1.45;
  color: var(--tw-bubble-mind-text);
}

.tw-mind-tag {
  font-size: 10px;
  font-weight: 800;
  color: var(--tw-brass-bright);
  letter-spacing: 0.04em;
  flex-shrink: 0;
}

.tw-mind-copy {
  font-style: italic;
}

/* Integrated Chronicle Scrubber Rail */
.tw-chronicle-rail {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
  padding-top: 6px;
  border-top: 1px solid rgba(212, 166, 86, 0.18);
}

.tw-live-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 99px;
  border: 1px solid rgba(212, 166, 86, 0.34);
  background: rgba(28, 36, 52, 0.88);
  color: #d7ccb5;
  font-size: 10.5px;
  font-weight: 700;
  cursor: pointer;
}
.tw-live-chip.live {
  border-color: rgba(52, 211, 153, 0.5);
  color: #a7f3d0;
}
.tw-live-led {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #f59e0b;
}
.tw-live-chip.live .tw-live-led {
  background: #34d399;
}

.tw-rail-slider {
  flex: 1;
  accent-color: #d4a656;
  height: 4px;
  cursor: pointer;
}

.tw-rail-count {
  font-size: 10.5px;
  font-weight: 700;
  color: #9f9682;
  min-width: 34px;
  text-align: right;
}

.tw-fork-mini {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 7px;
  border: 1px solid rgba(212, 166, 86, 0.32);
  background: rgba(212, 166, 86, 0.12);
  color: #f2cf83;
  font-size: 10.5px;
  font-weight: 700;
  cursor: pointer;
  white-space: nowrap;
}
.tw-fork-mini:hover {
  border-color: #f2cf83;
  background: rgba(212, 166, 86, 0.22);
}

/* ===== LORE & CLUES MODAL ===== */
.tw-lore-modal {
  width: min(580px, 92vw);
  max-height: 82vh;
  overflow-y: auto;
  padding: 22px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.tw-modal-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.tw-modal-head h3 {
  margin: 0;
  font-size: 19px;
}
.tw-modal-sub {
  margin: 3px 0 0;
  font-size: 12px;
  color: var(--tw-parchment-dim);
}

.tw-scenario-hook {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--tw-parchment);
  padding: 12px 14px;
  border-radius: 10px;
  background: var(--tw-input-bg);
  border-left: 3px solid var(--tw-brass);
}

.tw-phase-track {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.tw-phase-pill {
  padding: 4px 10px;
  border-radius: 99px;
  font-size: 11.5px;
  font-weight: 700;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-parchment-dim);
}
.tw-phase-pill.active {
  background: var(--tw-brass-faint);
  border-color: var(--tw-brass);
  color: var(--tw-brass-bright);
}

.tw-clues-section h4 {
  margin: 0 0 10px;
  font-size: 14px;
  color: var(--tw-brass-bright) !important;
}

.tw-clue-list {
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.tw-clue-card {
  padding: 10px 13px;
  border-radius: 10px;
  background: var(--tw-input-bg);
  border: 1px dashed var(--tw-brass-dim);
}
.tw-clue-card.unlocked {
  border-style: solid;
  border-color: var(--tw-brass);
  background: var(--tw-brass-faint);
}
.tw-clue-title {
  font-size: 13px;
  font-weight: 800;
  color: var(--tw-parchment);
  margin-bottom: 4px;
}
.tw-clue-card p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--tw-parchment-muted);
}

/* Toast */
.tw-toast {
  position: fixed;
  top: 72px;
  left: 50%;
  transform: translateX(-50%);
  padding: 9px 18px;
  border-radius: 10px;
  background: rgba(16, 21, 32, 0.94);
  border: 1px solid rgba(242, 207, 131, 0.58);
  color: #f8ecd0;
  font-size: 13px;
  font-weight: 700;
  box-shadow: 0 12px 30px rgba(0, 0, 0, 0.55);
  z-index: 80;
}
.tw-toast-enter-active,
.tw-toast-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}
.tw-toast-enter-from,
.tw-toast-leave-to {
  opacity: 0;
  transform: translate(-50%, -8px);
}

/* v4 Doom Clock, Aquarium Badge, Onboarding Card & Theme Controls */
.tw-doom-pill,
.tw-aquarium-pill,
.tw-ending-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 99px;
  font-size: 10.5px;
  font-weight: 800;
  margin-left: 6px;
  cursor: pointer;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-brass-faint);
  color: var(--tw-parchment);
}
.tw-doom-pill.rising {
  border-color: rgba(245, 158, 11, 0.65);
  color: #f59e0b;
}
.tw-doom-pill.critical,
.tw-doom-pill.expired {
  border-color: rgba(224, 90, 90, 0.72);
  background: rgba(224, 90, 90, 0.18);
  color: var(--tw-crimson);
}
.tw-aquarium-pill {
  cursor: default;
  border-color: rgba(52, 211, 153, 0.48);
  color: var(--tw-jade);
}
.tw-ending-pill {
  background: linear-gradient(180deg, #b68436, #8b5e21);
  color: #fffaf0;
}
.tw-onboard-card {
  margin-top: 8px;
  width: min(390px, 82vw);
  padding: 10px 13px;
  border-radius: 12px;
  pointer-events: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.tw-onboard-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
}
.tw-onboard-list {
  margin: 0;
  padding-left: 16px;
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 11.5px;
  line-height: 1.45;
  color: var(--tw-parchment-muted);
}
.tw-theme-toggle-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
  margin-bottom: 6px;
}
.tw-popover-share {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 8px;
  margin-top: 6px;
  border-top: 1px solid var(--tw-brass-dim);
}

.tw-share-code-pill {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 6px;
  background: var(--tw-brass-faint);
  color: var(--tw-brass-bright);
  border: 1px solid var(--tw-brass-dim);
  max-width: 140px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tw-popover-share-row {
  display: flex;
  gap: 6px;
  align-items: center;
}

.tw-share-full {
  width: 100%;
}

.tw-share-grow {
  flex: 1;
}

.tw-popover-ai-btn {
  width: 100%;
  margin-top: 6px;
}

/* ===== DOCKED LIVE TRPG THEATER FEED ===== */
.tw-trpg-feed-dock {
  position: fixed;
  top: 64px;
  right: 14px;
  bottom: 94px;
  width: 332px;
  border-radius: 14px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  z-index: 34;
}

.tw-feed-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px 8px;
  border-bottom: 1px solid var(--tw-brass-dim);
  color: var(--tw-parchment);
  font-size: 13px;
}

.tw-feed-close {
  border: none;
  background: transparent;
  color: var(--tw-parchment-muted);
  cursor: pointer;
  padding: 2px;
}

.tw-feed-tabs {
  display: flex;
  gap: 6px;
  padding: 8px 10px;
  border-bottom: 1px solid var(--tw-brass-dim);
}

.tw-feed-tab {
  flex: 1;
  border: 1px solid var(--tw-brass-dim);
  background: linear-gradient(180deg, var(--tw-btn-top), var(--tw-btn-bottom));
  color: var(--tw-parchment-muted);
  font-size: 11px;
  font-weight: 700;
  padding: 5px 6px;
  border-radius: 8px;
  cursor: pointer;
}

.tw-feed-tab.active {
  background: var(--tw-brass-faint);
  border-color: var(--tw-brass);
  color: var(--tw-parchment);
  font-weight: 800;
}

.tw-feed-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tw-feed-empty {
  color: var(--tw-parchment-dim);
  font-size: 12px;
  text-align: center;
  padding: 24px 12px;
}

.tw-feed-card {
  padding: 9px 10px;
  border-radius: 10px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.tw-feed-card.clickable {
  cursor: pointer;
}

.tw-feed-card.clickable:hover {
  border-color: var(--tw-brass);
}

.tw-feed-card-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  font-size: 11px;
}

.tw-feed-speaker {
  font-weight: 800;
  color: var(--tw-brass-bright);
}

.tw-feed-partner {
  color: var(--tw-parchment-muted);
}

.tw-feed-meta {
  margin-left: auto;
  color: var(--tw-parchment-dim);
  font-size: 10px;
}

.tw-feed-badge {
  padding: 1px 6px;
  border-radius: 99px;
  font-size: 10px;
  font-weight: 700;
}

.tw-feed-badge.good {
  background: rgba(18, 120, 84, 0.16);
  color: var(--tw-jade);
}

.tw-feed-badge.bad {
  background: rgba(184, 41, 41, 0.16);
  color: var(--tw-crimson);
}

.tw-feed-action {
  margin: 0;
  font-size: 11px;
  color: var(--tw-parchment-muted);
  font-style: italic;
}

.tw-feed-speech {
  margin: 0;
  font-size: 12px;
  line-height: 1.48;
  color: var(--tw-parchment);
}

.tw-feed-thought {
  margin: 2px 0 0;
  padding: 4px 7px;
  border-radius: 6px;
  background: var(--tw-brass-faint);
  font-size: 11px;
  line-height: 1.4;
  color: var(--tw-bubble-mind-text);
  font-style: italic;
}

.tw-feed-pace-bar {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 12px;
  font-size: 11px;
  color: var(--tw-parchment-muted);
  background: rgba(18, 120, 84, 0.12);
  border-bottom: 1px solid var(--tw-brass-dim);
  cursor: pointer;
}

.tw-feed-pace-bar.paused {
  background: rgba(184, 134, 58, 0.12);
}

.tw-pace-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--tw-parchment-dim);
  flex-shrink: 0;
}

.tw-pace-dot.live {
  background: var(--tw-jade);
  box-shadow: 0 0 6px var(--tw-jade);
}

.tw-feed-day-sep {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 4px 0 2px;
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.06em;
  color: var(--tw-brass-bright);
}

.tw-feed-day-sep::before,
.tw-feed-day-sep::after {
  content: '';
  flex: 1;
  height: 1px;
  background: var(--tw-brass-dim);
}

.tw-feed-beat-banner {
  padding: 4px 8px;
  border-radius: 6px;
  background: rgba(212, 166, 86, 0.18);
  border: 1px solid rgba(212, 166, 86, 0.42);
  color: var(--tw-brass-bright);
  font-size: 11px;
  font-weight: 700;
}

.tw-feed-cause {
  padding: 1px 6px;
  border-radius: 99px;
  background: rgba(148, 163, 184, 0.15);
  color: var(--tw-parchment-muted);
  font-size: 10px;
  font-weight: 600;
}

.tw-feed-turn-line {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-top: 3px;
}

.tw-feed-turn-who {
  color: var(--tw-brass-bright);
  font-weight: 700;
}

.tw-feed-effect {
  margin: 3px 0 0;
  padding: 4px 8px;
  border-radius: 6px;
  background: rgba(18, 120, 84, 0.16);
  border-left: 2px solid var(--tw-jade);
  color: var(--tw-jade);
  font-size: 11px;
  font-weight: 700;
}

.tw-scenario-live-box {
  padding: 10px;
  border-bottom: 1px solid var(--tw-brass-dim);
  background: var(--tw-obsidian-soft);
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.tw-scenario-live-box.br {
  background: var(--tw-obsidian-soft);
}

.tw-sc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 12px;
  color: var(--tw-brass-bright);
}

.tw-sc-pill {
  font-size: 10px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
}

.tw-sc-phase {
  font-size: 11px;
  font-weight: 700;
  color: var(--tw-parchment);
}

.tw-tide-bar {
  height: 6px;
  border-radius: 99px;
  background: var(--tw-input-bg);
  overflow: hidden;
  border: 1px solid rgba(14, 165, 233, 0.45);
}

.tw-tide-fill {
  height: 100%;
  background: linear-gradient(90deg, #0ea5e9, #f97316);
  transition: width 0.25s ease;
}

.tw-sc-winner {
  padding: 5px 8px;
  border-radius: 8px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass);
  color: var(--tw-brass-bright);
  font-size: 11px;
  font-weight: 800;
}

.tw-sc-seat-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 5px;
}

.tw-sc-seat {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  padding: 4px 7px;
  border-radius: 7px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  font-size: 10.5px;
  cursor: pointer;
  text-align: left;
}

.tw-sc-seat.picked {
  border-color: var(--tw-brass);
  background: var(--tw-brass-faint);
}

.tw-sc-seat.dead {
  opacity: 0.48;
  text-decoration: line-through;
  cursor: default;
}

.tw-sc-seat-name {
  font-weight: 700;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tw-sc-seat-role {
  font-size: 9.5px;
  color: var(--tw-parchment-muted);
  white-space: nowrap;
}

.tw-sc-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.tw-sc-btn {
  border: 1px solid var(--tw-brass-dim);
  background: linear-gradient(180deg, var(--tw-btn-top), var(--tw-btn-bottom));
  color: var(--tw-parchment);
  font-size: 11px;
  font-weight: 700;
  border-radius: 8px;
  padding: 4px 8px;
  cursor: pointer;
}

.tw-sc-btn.primary {
  background: linear-gradient(180deg, #d99b38, #9c6b20);
  border-color: #f6d992;
  color: #fffaf0;
}

.tw-sc-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.tw-sc-log {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding-top: 4px;
  border-top: 1px dashed var(--tw-brass-dim);
}

.tw-sc-log-row {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 10.5px;
  color: var(--tw-parchment-muted);
}

.tw-sc-log-row strong {
  color: var(--tw-brass-bright);
}
</style>
