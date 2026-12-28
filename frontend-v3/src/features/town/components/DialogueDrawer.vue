<script setup lang="ts">
import { computed, ref } from 'vue'
import { useTownStore } from '../store'
import CharacterPortrait from './CharacterPortrait.vue'
import TownIcon from './TownIcon.vue'

const store = useTownStore()
const draftText = ref('')

const messages = computed(() => {
  if (!store.activeNpc) return []
  return store.dialogueHistory[store.activeNpc.id] ?? []
})

function onSend() {
  if (!draftText.value.trim()) return
  store.sendDialogue(draftText.value)
  draftText.value = ''
}
</script>

<template>
  <div v-if="store.activeNpc" class="dialogue-stage">
    <div class="town-parchment dialogue-box">
      <div class="dialogue-left">
        <CharacterPortrait
          :npc="store.activeNpc"
          :expression="store.activeNpc.mood"
          :image-url="store.activeNpc.avatarUrl"
          :size="136"
        />
        <div class="npc-plate">
          <strong>{{ store.activeNpc.name }}</strong>
          <span>{{ store.npcRoleLabel(store.activeNpc) }}</span>
          <small class="plate-meta">
            <TownIcon name="heart" :size="11" /> {{ store.activeNpc.trust }}
            · {{ store.copy.bondLabels[store.activeNpc.bond || 'acquaintance'] }}
            · {{ store.activeNpc.gold }}G
          </small>
        </div>
      </div>

      <div class="dialogue-right">
        <div class="dialogue-messages">
          <div
            v-for="msg in messages"
            :key="msg.id"
            class="dialogue-line"
            :class="`is-${msg.sender}`"
          >
            <span class="dialogue-bubble">
              {{ msg.text }}
              <span class="bubble-foot">
                <small v-if="msg.badge" class="dialogue-ai-tag">{{ msg.badge }}</small>
                <button
                  v-if="msg.sender === 'npc'"
                  data-df-ui="town"
                  class="tts-btn"
                  @click="store.speakNpcLine(msg.text)"
                >
                  <TownIcon name="speaker" :size="12" /> {{ store.copy.ttsSpeakBtn }}
                </button>
              </span>
            </span>
          </div>
          <div v-if="store.dialogueSending" class="dialogue-line is-system">
            <span class="dialogue-bubble">{{ store.copy.dialogueSending }}</span>
          </div>
        </div>

        <div class="dialogue-quick-actions">
          <button data-df-ui="town" class="town-btn town-btn-sm" @click="store.openBook('market')">
            <TownIcon name="coin" :size="13" /> {{ store.copy.dialogueTrade }}
          </button>
          <button data-df-ui="town" class="town-btn town-btn-sm town-btn-green" @click="store.giftActiveNpc()">
            <TownIcon name="gift" :size="13" /> {{ store.copy.dialogueGift }}
          </button>
          <button data-df-ui="town" class="town-btn town-btn-sm" @click="store.draftContractForActiveNpc()">
            <TownIcon name="scroll" :size="13" /> {{ store.copy.dialogueContract }}
          </button>
          <button
            v-if="store.activeNpc.bond !== 'partner'"
            data-df-ui="town"
            class="town-btn town-btn-sm"
            @click="store.deepenBond(store.activeNpc.id)"
          >
            <TownIcon name="heart" :size="13" /> {{ store.copy.deepenBondBtn }}
          </button>
          <button data-df-ui="town" class="town-btn town-btn-sm town-btn-wood ml-auto" @click="store.closeOverlays()">
            {{ store.copy.dialogueClose }}
          </button>
        </div>

        <form class="dialogue-input-row" @submit.prevent="onSend">
          <input
            v-model="draftText"
            class="town-input"
            :placeholder="store.copy.dialoguePlaceholder"
          />
          <button data-df-ui="town" type="submit" class="town-btn">
            {{ store.copy.dialogueSend }}
          </button>
        </form>
      </div>
    </div>
  </div>
</template>

<style scoped>
.dialogue-stage {
  position: fixed;
  inset: auto 0 18px 0;
  z-index: 320;
  display: flex;
  justify-content: center;
  padding: 0 16px;
  pointer-events: none;
}

.dialogue-box {
  pointer-events: auto;
  width: min(880px, 96vw);
  padding: 16px 18px;
  display: flex;
  gap: 18px;
  align-items: stretch;
}

.dialogue-left {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

.npc-plate {
  text-align: center;
  display: flex;
  flex-direction: column;
  line-height: 1.25;
}

.npc-plate strong {
  font-size: 16px;
  color: #3a1f0f;
}

.npc-plate span {
  font-size: 11px;
  color: #7c512d;
}

.npc-plate small {
  margin-top: 2px;
  font-size: 11px;
  font-weight: 700;
  color: #8c3c27;
}

.dialogue-right {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.dialogue-messages {
  flex: 1;
  max-height: 138px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding-right: 4px;
}

.dialogue-line {
  display: flex;
}

.dialogue-line.is-player {
  justify-content: flex-end;
}

.dialogue-line.is-system {
  justify-content: center;
}

.dialogue-bubble {
  max-width: 86%;
  padding: 7px 12px;
  border-radius: 10px;
  font-size: 14px;
  line-height: 1.45;
  background: #fff9ec;
  border: 1.5px solid #cba36b;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.dialogue-ai-tag {
  font-size: 10px;
  color: #82572e;
  opacity: 0.85;
}

.bubble-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.tts-btn {
  border: none;
  background: transparent;
  color: #7c4b22;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
  padding: 0 2px;
  margin-left: auto;
}

.tts-btn:hover {
  color: #3a1f0f;
}

.dialogue-line.is-player .dialogue-bubble {
  background: #e1f0d8;
  border-color: #7da86a;
}

.dialogue-line.is-system .dialogue-bubble {
  font-size: 12px;
  background: rgba(124, 79, 44, 0.14);
  border-style: dashed;
}

.dialogue-quick-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.ml-auto {
  margin-left: auto;
}

.dialogue-input-row {
  display: flex;
  gap: 8px;
}

@media (max-width: 640px) {
  .dialogue-stage {
    inset: auto 0 max(8px, env(safe-area-inset-bottom)) 0;
    padding: 0 8px;
  }

  .dialogue-box {
    flex-direction: column;
    max-height: 84dvh;
    width: 100%;
    padding: 12px;
    gap: 10px;
  }

  .dialogue-left {
    flex-direction: row;
    align-items: center;
    gap: 10px;
  }

  .dialogue-left :deep(.town-portrait-frame) {
    width: 48px !important;
    height: 48px !important;
    border-width: 2px;
    border-radius: 10px;
  }

  .npc-plate {
    text-align: left;
    flex: 1;
    min-width: 0;
  }

  .npc-plate strong {
    font-size: 14px;
  }

  .dialogue-right {
    width: 100%;
    flex: 1;
    min-height: 0;
  }

  .dialogue-messages {
    max-height: none;
    min-height: 110px;
  }

  .dialogue-input-row .town-input {
    font-size: 16px;
  }
}
</style>
