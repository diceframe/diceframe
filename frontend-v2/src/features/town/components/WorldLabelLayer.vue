<script setup lang="ts">
import { computed } from 'vue'
import { useTownStore } from '../store'

const store = useTownStore()

interface WorldAnchorView {
  id: string
  name: string
  isPlayer: boolean
  isSpeaking: boolean
  isFollowed: boolean
  isInspected: boolean
  accentColor: string
  speech: string
  innerThought: string
  x: number
  y: number
}

/**
 * Rock-solid world-space labels & single-active-speaker full dialogue bubble.
 * - Nameplates stay strictly anchored to each character's head (ZERO jumping when characters pass each other).
 * - Only the active speaker shows a full, un-truncated, high-contrast speech bubble at any moment,
 *   eliminating multi-bubble overlap by design without shrinking or clipping dialogue text.
 */
const anchors = computed<WorldAnchorView[]>(() => {
  const town = store.activeTown
  if (!town) return []
  const now = Date.now()
  const npcMap = new Map(town.npcs.map((n) => [n.id, n]))
  const bubbleMap = store.activeBubbleMap

  const list: WorldAnchorView[] = []
  for (const a of store.overlayAnchors) {
    const isPlayer = a.id === 'player'
    const npc = isPlayer ? null : npcMap.get(a.id)
    const b = bubbleMap[a.id]
    const isSpeaking = Boolean(b && b.isPrimary && b.expiresAt > now && b.speech)

    list.push({
      id: a.id,
      name: isPlayer ? a.name || town.playerProfile?.name || store.copy.wizardPlayerNameDefault : npc?.name || a.name || a.id,
      isPlayer,
      isSpeaking,
      isFollowed: store.followedNpcId === a.id,
      isInspected: store.inspectedNpcId === a.id,
      accentColor: isPlayer ? '#34d399' : npc?.accentColor || '#e6b85c',
      speech: isSpeaking && b ? b.speech : '',
      innerThought: isSpeaking && b ? b.innerThought : '',
      x: Math.round(a.screenX),
      y: Math.round(a.screenY),
    })
  }
  return list
})

function onClickAnchor(id: string, isPlayer: boolean) {
  if (isPlayer) return
  store.inspectNpc(id, true)
}
</script>

<template>
  <div class="tw-label-layer" :class="{ 'with-codex': store.trpgFeedOpen || !store.sidePanelCollapsed }">
    <div
      v-for="item in anchors"
      :key="item.id"
      class="tw-anchor-stack"
      :class="{ 'is-speaking': item.isSpeaking, 'is-player': item.isPlayer }"
      :style="{ transform: `translate3d(${item.x}px, ${item.y}px, 0) scale(${store.uiScale})` }"
    >
      <!-- Full, Crisp, Un-truncated Speech Bubble (ONLY for the active speaker -> ZERO overlap, ZERO clipping!) -->
      <div
        v-if="item.isSpeaking && item.speech"
        class="tw-speech-bubble"
        @click.stop="onClickAnchor(item.id, item.isPlayer)"
      >
        <p class="tw-bubble-speech">{{ item.speech }}</p>
        <div v-if="item.innerThought" class="tw-bubble-mind">
          <span class="tw-bubble-mind-tag">{{ store.copy.v2.mindBadge }}</span>
          <span class="tw-bubble-mind-text">{{ item.innerThought }}</span>
        </div>
      </div>

      <!-- Rock-solid Character Nameplate -->
      <button
        data-df-ui="town"
        class="tw-rpg-nameplate"
        :class="{
          player: item.isPlayer,
          speaking: item.isSpeaking,
          focused: item.isFollowed || item.isInspected,
        }"
        @click.stop="onClickAnchor(item.id, item.isPlayer)"
      >
        <span class="tw-plate-dot" :style="{ background: item.accentColor }" />
        <span>{{ item.name }}</span>
      </button>
    </div>

    <!-- Diegetic [E] Proximity Interaction Prompt in Avatar Mode -->
    <div
      v-if="store.avatarMode && store.nearbyInteractable"
      class="tw-interact-prompt tw-glass-dark"
      :style="{
        transform: `translate3d(${Math.round(store.nearbyInteractable.screenX)}px, ${Math.round(store.nearbyInteractable.screenY - 54)}px, 0)`,
      }"
    >
      <span class="tw-keycap">{{ store.copy.v4.interactPromptKey }}</span>
      <strong class="tw-interact-name">{{ store.nearbyInteractable.name }}</strong>
      <button
        v-if="store.nearbyInteractable.targetType === 'npc'"
        data-df-ui="town"
        class="town-btn town-btn-sm town-btn-brass"
        @click.stop="store.openDialogue(store.nearbyInteractable.targetId)"
      >
        {{ store.copy.v4.interactTalkBtn }}
      </button>
      <button
        data-df-ui="town"
        class="town-btn town-btn-sm town-btn-indigo"
        @click.stop="
          store.openDiceCheck({
            targetType: store.nearbyInteractable.targetType,
            targetId: store.nearbyInteractable.targetId,
            name: store.nearbyInteractable.name,
          })
        "
      >
        {{ store.copy.v4.interactCheckBtn }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.tw-label-layer {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  pointer-events: none;
  z-index: 15;
  overflow: hidden;
  transition: right 0.22s ease;
}
.tw-label-layer.with-codex {
  right: 348px;
}

.tw-anchor-stack {
  position: absolute;
  top: 0;
  left: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  margin-left: -170px;
  width: 340px;
  margin-top: -12px;
  transform-origin: center top;
  will-change: transform;
  z-index: 16;
}
.tw-anchor-stack > * {
  transform: translateY(-100%);
}
.tw-anchor-stack.is-speaking {
  z-index: 28;
}
.tw-anchor-stack.is-player {
  z-index: 24;
}

.tw-speech-bubble {
  pointer-events: auto;
  cursor: pointer;
  width: max-content;
  min-width: 180px;
  max-width: 320px;
  padding: 11px 14px;
  border-radius: 14px;
  background: linear-gradient(180deg, rgba(20, 26, 39, 0.96) 0%, rgba(13, 18, 28, 0.97) 100%);
  border: 1.5px solid rgba(235, 192, 102, 0.72);
  box-shadow: 0 12px 30px rgba(3, 6, 12, 0.62), inset 0 1px 0 rgba(255, 236, 186, 0.18);
  color: #fbf6ea;
  text-align: left;
  position: relative;
  animation: twBubblePop 0.18s ease-out;
}

.tw-speech-bubble::after {
  content: '';
  position: absolute;
  left: 50%;
  bottom: -6px;
  width: 10px;
  height: 10px;
  background: rgba(14, 19, 30, 0.97);
  border-right: 1.5px solid rgba(235, 192, 102, 0.72);
  border-bottom: 1.5px solid rgba(235, 192, 102, 0.72);
  transform: translateX(-50%) rotate(45deg);
}

.tw-bubble-speech {
  margin: 0;
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.55;
  color: #fffaf0;
  white-space: normal;
  word-break: break-word;
}

.tw-bubble-mind {
  margin-top: 7px;
  padding: 6px 9px;
  border-radius: 8px;
  background: rgba(212, 166, 86, 0.12);
  border-left: 2.5px solid #e6b85c;
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: 12px;
  line-height: 1.45;
  color: #edd8a8;
}

.tw-bubble-mind-tag {
  font-size: 10.5px;
  font-weight: 800;
  color: var(--tw-brass);
  flex-shrink: 0;
}

.tw-interact-prompt {
  position: absolute;
  top: 0;
  left: 0;
  margin-left: -130px;
  min-width: 220px;
  padding: 6px 10px;
  border-radius: 99px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  pointer-events: auto;
  z-index: 36;
  animation: twBubblePop 0.16s ease-out;
}
.tw-keycap {
  width: 22px;
  height: 22px;
  border-radius: 6px;
  background: var(--tw-brass);
  color: #16110a;
  font-weight: 900;
  font-size: 12px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.tw-interact-name {
  font-size: 12.5px;
  white-space: nowrap;
}

.tw-bubble-mind-text {
  font-style: italic;
  word-break: break-word;
}

.tw-rpg-nameplate {
  pointer-events: auto;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 10px;
  border-radius: 7px;
  border: 1px solid rgba(212, 166, 86, 0.34);
  background: rgba(13, 18, 28, 0.86);
  color: #f3ead7;
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.03em;
  white-space: nowrap;
  cursor: pointer;
  box-shadow: 0 3px 10px rgba(0, 0, 0, 0.45);
}

.tw-rpg-nameplate:hover {
  border-color: rgba(242, 207, 131, 0.82);
  background: rgba(24, 32, 48, 0.96);
}

.tw-rpg-nameplate.speaking {
  border-color: #f2cf83;
  background: rgba(38, 30, 18, 0.94);
  color: #fef0c7;
}

.tw-rpg-nameplate.player {
  border-color: rgba(52, 211, 153, 0.82);
  background: rgba(11, 46, 36, 0.94);
  color: #d1fae5;
}

.tw-rpg-nameplate.focused {
  border-color: #f2cf83;
  box-shadow: 0 0 0 2px rgba(242, 207, 131, 0.25), 0 4px 12px rgba(0, 0, 0, 0.5);
}

.tw-plate-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}

@keyframes twBubblePop {
  from {
    opacity: 0;
    transform: translateY(-90%) scale(0.95);
  }
  to {
    opacity: 1;
    transform: translateY(-100%) scale(1);
  }
}
</style>
