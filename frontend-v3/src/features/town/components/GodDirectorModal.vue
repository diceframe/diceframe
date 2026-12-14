<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useTownStore } from '../store'
import type { TownScenarioKind, TownStoryteller } from '../types'
import TownIcon from './TownIcon.vue'

const store = useTownStore()
const activePanel = ref<'events' | 'scenario' | 'bulletin' | 'sandbox'>('events')
const customEventText = ref('')
const sandboxInput = ref('')
const bulTitle = ref('')
const bulContent = ref('')
const bulAnon = ref(true)
const postingBul = ref(false)
const storytellers: TownStoryteller[] = ['peaceful', 'dramatic', 'randy']
const scenarioKinds: TownScenarioKind[] = ['mystery', 'werewolf', 'battle_royale', 'council_vote', 'relic_hunt', 'slice_of_life']
const lobbyCandidateId = ref('')
const lobbyVoterId = ref('')
const confrontTargetId = ref('')
const confrontClueId = ref('')

const activeScenarioKind = computed<TownScenarioKind>(() => store.activeTown?.scenarioKind || 'mystery')
const councilVote = computed(() => store.activeTown?.councilVote ?? null)
const relicHunt = computed(() => store.activeTown?.relicHunt ?? null)
const discoveredClues = computed(() => (store.activeTown?.fateSeed?.clues ?? []).filter((c) => c.discovered))

async function handleLobbyVoter() {
  const cand = lobbyCandidateId.value || councilVote.value?.candidates?.[0]?.npcId
  const voter = lobbyVoterId.value || store.activeTown?.npcs?.[0]?.id
  if (!cand || !voter) return
  await store.runCouncilAction({ action: 'lobby', candidateId: cand, targetNpcId: voter })
}

async function handleConfrontSubmit() {
  const npcId = confrontTargetId.value || store.activeTown?.npcs?.[0]?.id
  const clueId = confrontClueId.value || discoveredClues.value[0]?.id
  if (!npcId || !clueId) return
  await store.confrontNpc(npcId, clueId)
}

async function submitBulletin() {
  if (!bulContent.value.trim() || postingBul.value) return
  postingBul.value = true
  try {
    const res = await store.postTownBulletin({
      title: bulTitle.value.trim(),
      content: bulContent.value.trim(),
      isAnonymous: bulAnon.value,
      isRumor: bulAnon.value,
    })
    if (res?.ok) {
      bulTitle.value = ''
      bulContent.value = ''
    }
  } finally {
    postingBul.value = false
  }
}

watch(
  () => store.sandboxNpcId,
  (id) => {
    if (id && store.godDirectorOpen) {
      activePanel.value = 'sandbox'
    }
  },
)

watch(
  () => store.godDirectorOpen,
  (open) => {
    if (open && !store.sandboxNpcId && store.activeTown?.npcs.length) {
      store.sandboxNpcId = store.activeTown.npcs[0].id
    }
    if (open && !store.sandboxDisguise) {
      store.sandboxDisguise = store.copy.v2.sandboxDisguises[0] || ''
    }
    if (open && store.activeTown) {
      if (!lobbyVoterId.value && store.activeTown.npcs.length) {
        lobbyVoterId.value = store.activeTown.npcs[0].id
      }
      if (!lobbyCandidateId.value && store.activeTown.councilVote?.candidates?.length) {
        lobbyCandidateId.value = store.activeTown.councilVote.candidates[0].npcId
      }
      if (!confrontTargetId.value && store.activeTown.npcs.length) {
        confrontTargetId.value = store.activeTown.npcs[0].id
      }
      if (!confrontClueId.value && discoveredClues.value.length) {
        confrontClueId.value = discoveredClues.value[0].id
      }
    }
  },
)

const activeSandboxNpc = computed(() => {
  if (!store.activeTown || !store.sandboxNpcId) return null
  return store.activeTown.npcs.find((n) => n.id === store.sandboxNpcId) ?? null
})

function triggerCard(kind: string) {
  store.triggerGodEvent(
    kind as 'festival_now' | 'caravan_now' | 'gold_rush' | 'blessing_rain' | 'anonymous_letter' | 'secret_rumor',
    customEventText.value.trim(),
  )
  customEventText.value = ''
  store.godDirectorOpen = false
}

async function submitSandbox() {
  const txt = sandboxInput.value.trim()
  if (!txt) return
  sandboxInput.value = ''
  await store.sendSandboxMessage(txt)
}
</script>

<template>
  <div
    v-if="store.godDirectorOpen && store.activeTown"
    class="town-overlay-backdrop"
    @click.self="store.godDirectorOpen = false"
  >
    <div class="tw-card tw-god-modal">
      <div class="tw-god-head">
        <div class="tw-god-tabs">
          <button
            data-df-ui="town"
            class="tw-god-tab"
            :class="{ active: activePanel === 'events' }"
            @click="activePanel = 'events'"
          >
            <TownIcon name="sparkles" :size="15" />
            <span>{{ store.copy.v2.godEventsTitle }}</span>
          </button>
          <button
            data-df-ui="town"
            class="tw-god-tab"
            :class="{ active: activePanel === 'scenario' }"
            @click="activePanel = 'scenario'"
          >
            <TownIcon name="dice" :size="15" />
            <span>{{ store.copy.v4.scenarioConsoleTabTitle }}</span>
          </button>
          <button
            data-df-ui="town"
            class="tw-god-tab"
            :class="{ active: activePanel === 'bulletin' }"
            @click="activePanel = 'bulletin'"
          >
            <TownIcon name="scroll" :size="15" />
            <span>{{ store.copy.v4.bulletinTabTitle }} ({{ store.activeTown.bulletinBoard?.length ?? 0 }})</span>
          </button>
          <button
            data-df-ui="town"
            class="tw-god-tab"
            :class="{ active: activePanel === 'sandbox' }"
            @click="activePanel = 'sandbox'"
          >
            <TownIcon name="users" :size="15" />
            <span>{{ store.copy.v2.sandboxTitle }}</span>
          </button>
        </div>
        <button data-df-ui="town" class="town-btn" @click="store.godDirectorOpen = false">
          <TownIcon name="close" :size="15" />
        </button>
      </div>

      <!-- Panel A: World Event Cards + Live Storyteller Switcher -->
      <div v-if="activePanel === 'events'" class="tw-god-body town-scroll">
        <div class="tw-storyteller-bar">
          <span class="tw-st-label">{{ store.copy.v4.storytellerLabel }}</span>
          <div class="tw-st-chips">
            <button
              v-for="st in storytellers"
              :key="st"
              data-df-ui="town"
              class="town-btn town-btn-sm"
              :class="{ 'town-btn-brass': (store.activeTown.storyteller || 'dramatic') === st }"
              @click="store.changeStoryteller(st)"
            >
              {{ store.copy.v4.storytellers[st].title }}
            </button>
          </div>
        </div>
        <p class="tw-god-sub">{{ store.copy.v2.godEventsSubtitle }}</p>
        <input
          v-model="customEventText"
          class="town-input"
          :placeholder="store.copy.v2.customEventPlaceholder"
        />
        <div class="tw-event-grid">
          <button
            v-for="card in store.copy.v2.godEventCards"
            :key="card.kind"
            data-df-ui="town"
            class="tw-event-card"
            :class="`tone-${card.tone}`"
            @click="triggerCard(card.kind)"
          >
            <strong>{{ card.title }}</strong>
            <span>{{ card.desc }}</span>
          </button>
        </div>
      </div>

      <!-- Panel A2: Multi-Scenario Rule Engine Console (Mystery Confrontation / Council Vote / Unique Relic Hunt) -->
      <div v-else-if="activePanel === 'scenario'" class="tw-god-body town-scroll">
        <div class="tw-storyteller-bar">
          <span class="tw-st-label">{{ store.copy.v4.scenarioKindLabel }}</span>
          <div class="tw-st-chips">
            <button
              v-for="sk in scenarioKinds"
              :key="sk"
              data-df-ui="town"
              class="town-btn town-btn-sm"
              :class="{ 'town-btn-brass': activeScenarioKind === sk }"
              @click="store.changeScenarioKind(sk)"
            >
              {{ store.copy.v4.scenarioKinds[sk].title }}
            </button>
          </div>
        </div>

        <!-- 1. TRPG Mystery: Evidence Confrontation -->
        <div v-if="activeScenarioKind === 'mystery'" class="tw-bul-composer">
          <div class="tw-bul-head">
            <strong>{{ store.copy.v4.confrontTitle }}</strong>
            <small v-if="(store.activeTown.confrontationBonus ?? 0) > 0">
              {{ store.copy.v4.confrontBonusBadge(store.activeTown.confrontationBonus ?? 0) }}
            </small>
          </div>
          <p v-if="discoveredClues.length === 0" class="tw-god-sub">{{ store.copy.v4.confrontNoClues }}</p>
          <div v-else class="tw-st-chips">
            <select v-model="confrontTargetId" class="town-input">
              <option v-for="n in store.activeTown.npcs" :key="n.id" :value="n.id">{{ n.name }}</option>
            </select>
            <select v-model="confrontClueId" class="town-input">
              <option v-for="cl in discoveredClues" :key="cl.id" :value="cl.id">
                {{ store.copy.v4.clueKeys[cl.clueKey] || cl.clueKey }} ({{ cl.targetName }})
              </option>
            </select>
            <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" @click="handleConfrontSubmit">
              {{ store.copy.v4.confrontBtn }}
            </button>
          </div>
          <div v-if="store.activeTown.confrontationLog?.length" class="tw-bul-list">
            <div v-for="rec in store.activeTown.confrontationLog" :key="rec.id" class="tw-event-card">
              <strong>{{ rec.npcName }}</strong>
              <span>{{ store.copy.v4.confrontOutcomeLabels[rec.outcome] || rec.outcome }}</span>
            </div>
          </div>
        </div>

        <!-- 2. Council Vote State Machine -->
        <div v-else-if="activeScenarioKind === 'council_vote' && councilVote" class="tw-bul-composer">
          <div class="tw-bul-head">
            <strong>{{ store.copy.v4.councilTopics[councilVote.topicKey] || councilVote.topicKey }}</strong>
            <small>{{ store.copy.v4.councilPhases[councilVote.phase] || councilVote.phase }}</small>
          </div>
          <div class="tw-st-chips">
            <select v-model="lobbyVoterId" class="town-input">
              <option v-for="n in store.activeTown.npcs" :key="n.id" :value="n.id">{{ n.name }}</option>
            </select>
            <select v-model="lobbyCandidateId" class="town-input">
              <option v-for="c in councilVote.candidates" :key="c.npcId" :value="c.npcId">{{ c.name }}</option>
            </select>
            <button
              v-if="councilVote.phase === 'campaign' || councilVote.phase === 'speeches'"
              data-df-ui="town"
              class="town-btn town-btn-sm town-btn-indigo"
              @click="handleLobbyVoter"
            >
              {{ store.copy.v4.councilLobbyBtn }}
            </button>
            <button
              v-if="councilVote.phase !== 'verdict'"
              data-df-ui="town"
              class="town-btn town-btn-sm town-btn-brass"
              @click="store.runCouncilAction({ action: 'next_phase' })"
            >
              {{ store.copy.v4.councilNextPhaseBtn }}
            </button>
            <button
              v-else
              data-df-ui="town"
              class="town-btn town-btn-sm town-btn-green"
              @click="store.runCouncilAction({ action: 'reset' })"
            >
              {{ store.copy.v4.councilResetBtn }}
            </button>
          </div>
          <div v-if="councilVote.winnerName" class="tw-event-card">
            <strong>{{ store.copy.v4.councilWinnerBanner(councilVote.winnerName) }}</strong>
          </div>
          <div v-if="councilVote.ballots.length" class="tw-bul-list">
            <div v-for="b in councilVote.ballots" :key="b.voterId" class="tw-event-card">
              <div class="tw-bul-head">
                <strong>{{ b.voterName }} → {{ b.candidateName }}</strong>
                <small>{{ store.copy.v4.councilReasonLabels[b.reasonKey] || b.reasonKey }}</small>
              </div>
            </div>
          </div>
        </div>

        <!-- 3. Unique Relic Hunt State Machine -->
        <div v-else-if="activeScenarioKind === 'relic_hunt' && relicHunt" class="tw-bul-composer">
          <div class="tw-bul-head">
            <strong>{{ store.copy.v4.relicNames[relicHunt.relicKey] || relicHunt.relicKey }}</strong>
            <small>{{ store.copy.v4.relicHolderLabel }}: {{ relicHunt.holderName }}</small>
          </div>
          <div v-if="relicHunt.holderType === 'player'" class="tw-event-card">
            <strong>{{ store.copy.v4.relicOwnedBadge }}</strong>
          </div>
          <div v-else class="tw-st-chips">
            <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" @click="store.runRelicAction({ action: 'trade', targetNpcId: relicHunt.holderId })">
              {{ store.copy.v4.relicTradeBtn }}
            </button>
            <button data-df-ui="town" class="town-btn town-btn-sm town-btn-danger" @click="store.runRelicAction({ action: 'steal', targetNpcId: relicHunt.holderId })">
              {{ store.copy.v4.relicStealBtn }}
            </button>
            <button data-df-ui="town" class="town-btn town-btn-sm town-btn-green" @click="store.runRelicAction({ action: 'ally', targetNpcId: relicHunt.holderId })">
              {{ store.copy.v4.relicAllyBtn }}
            </button>
          </div>
          <div v-if="relicHunt.transferLog.length" class="tw-bul-list">
            <div v-for="(tr, idx) in relicHunt.transferLog" :key="idx" class="tw-event-card">
              <strong>D{{ tr.day }} · {{ tr.from }} → {{ tr.to }}</strong>
              <span>{{ tr.method }}</span>
            </div>
          </div>
        </div>
        <!-- 4. Werewolf / Battle Royale Quick Jump to Docked Live Console -->
        <div
          v-else-if="activeScenarioKind === 'werewolf' || activeScenarioKind === 'battle_royale'"
          class="tw-bul-composer"
        >
          <div class="tw-bul-head">
            <strong>{{ store.copy.v4.scenarioKinds[activeScenarioKind].title }}</strong>
          </div>
          <p class="tw-god-sub">{{ store.copy.v4.scenarioKinds[activeScenarioKind].desc }}</p>
          <button
            data-df-ui="town"
            class="town-btn town-btn-sm town-btn-brass"
            @click="store.godDirectorOpen = false; store.sidePanelCollapsed = true; store.trpgFeedOpen = true"
          >
            {{ store.copy.v4.hd2dForgeOpenLiveConsoleBtn }}
          </button>
        </div>
      </div>

      <!-- Panel B: Physical Town Bulletin Board & Anonymous Letters (my_ai_town books) -->
      <div v-else-if="activePanel === 'bulletin'" class="tw-god-body town-scroll">
        <div class="tw-bul-composer">
          <input v-model="bulTitle" type="text" :placeholder="store.copy.v4.bulletinTitlePlaceholder" />
          <textarea v-model="bulContent" rows="2" :placeholder="store.copy.v4.bulletinContentPlaceholder" />
          <div class="tw-bul-foot">
            <label class="tw-bul-check">
              <input v-model="bulAnon" type="checkbox" />
              <span>{{ store.copy.v4.bulletinAnonLabel }}</span>
            </label>
            <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" :disabled="postingBul || !bulContent.trim()" @click="submitBulletin">
              {{ store.copy.v4.bulletinPostBtn }}
            </button>
          </div>
        </div>
        <p v-if="!(store.activeTown.bulletinBoard?.length)" class="tw-god-sub">{{ store.copy.v4.bulletinEmpty }}</p>
        <div v-else class="tw-bul-list">
          <div v-for="note in store.activeTown.bulletinBoard" :key="note.id" class="tw-event-card">
            <div class="tw-bul-head">
              <strong>{{ note.title }}</strong>
              <small>{{ note.authorName }} · {{ store.copy.v4.bulletinReadCount(note.readByNpcIds.length) }}</small>
            </div>
            <span>{{ note.content }}</span>
          </div>
        </div>
      </div>

      <!-- Panel C: WorldX Isolated Sandbox Chat -->
      <div v-else class="tw-god-body">
        <p class="tw-god-sub">{{ store.copy.v2.sandboxSubtitle }}</p>

        <div class="tw-sb-controls">
          <div class="tw-sb-cast">
            <button
              v-for="n in store.activeTown.npcs"
              :key="n.id"
              data-df-ui="town"
              class="tw-sb-npc-btn"
              :class="{ active: store.sandboxNpcId === n.id }"
              @click="store.sandboxNpcId = n.id; store.sandboxMessages = []"
            >
              <img v-if="n.avatarUrl" :src="n.avatarUrl" :alt="n.name" class="tw-sb-ava" />
              <span>{{ n.name }}</span>
            </button>
          </div>

          <div class="tw-sb-disguise-row">
            <label>{{ store.copy.v2.sandboxDisguiseLabel }}:</label>
            <div class="tw-disguise-pills">
              <button
                v-for="d in store.copy.v2.sandboxDisguises"
                :key="d"
                data-df-ui="town"
                class="tw-disguise-chip"
                :class="{ active: store.sandboxDisguise === d }"
                @click="store.sandboxDisguise = d"
              >
                {{ d }}
              </button>
            </div>
          </div>
        </div>

        <div class="tw-sb-thread town-scroll">
          <div v-if="activeSandboxNpc && store.sandboxMessages.length === 0" class="tw-sb-intro">
            <img v-if="activeSandboxNpc.avatarUrl" :src="activeSandboxNpc.avatarUrl" :alt="activeSandboxNpc.name" class="tw-sb-intro-ava" />
            <div>
              <strong>{{ activeSandboxNpc.name }} · {{ store.npcRoleLabel(activeSandboxNpc) }}</strong>
              <p>{{ store.npcPersonalityText(activeSandboxNpc) }}</p>
            </div>
          </div>

          <div
            v-for="msg in store.sandboxMessages"
            :key="msg.id"
            class="tw-sb-msg"
            :class="msg.role"
          >
            <div class="tw-sb-bubble">
              <p>{{ msg.text }}</p>
              <div v-if="msg.innerThought" class="tw-sb-mind">
                <span class="tw-mind-badge">{{ store.copy.v2.mindBadge }}</span>
                <span>{{ msg.innerThought }}</span>
              </div>
            </div>
          </div>
        </div>

        <form class="tw-sb-form" @submit.prevent="submitSandbox()">
          <input
            v-model="sandboxInput"
            class="town-input"
            :disabled="store.sandboxSending"
            :placeholder="store.copy.v2.sandboxInputPlaceholder"
          />
          <button
            data-df-ui="town"
            type="submit"
            class="town-btn town-btn-indigo"
            :disabled="store.sandboxSending || !sandboxInput.trim()"
          >
            {{ store.sandboxSending ? '...' : store.copy.v2.sandboxSendBtn }}
          </button>
        </form>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tw-god-modal {
  width: min(740px, 94vw);
  max-height: 86vh;
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.tw-god-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.tw-god-tabs {
  display: flex;
  gap: 8px;
}

.tw-god-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  border-radius: 10px;
  border: 1px solid rgba(212, 166, 86, 0.25);
  background: rgba(16, 22, 34, 0.85);
  color: #b5ab98;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
}
.tw-god-tab.active {
  background: linear-gradient(180deg, #b68436, #8b5e21);
  border-color: #f2cf83;
  color: #fffaf0;
}

.tw-god-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  overflow-y: auto;
}

.tw-god-sub {
  margin: 0;
  font-size: 13px;
  color: #b5ab98;
}

.tw-event-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 10px;
}

.tw-event-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  text-align: left;
  gap: 5px;
  padding: 13px 14px;
  border-radius: 12px;
  border: 1px solid rgba(212, 166, 86, 0.24);
  background: rgba(12, 17, 26, 0.82);
  color: #f5efe0;
  cursor: pointer;
}
.tw-event-card:hover {
  transform: translateY(-2px);
  border-color: #f2cf83;
  background: rgba(24, 31, 46, 0.92);
}
.tw-event-card strong {
  font-size: 14px;
  color: #f7e6bf;
}
.tw-event-card span {
  font-size: 12px;
  line-height: 1.45;
  color: #c2b8a3;
}
.tw-event-card.tone-indigo { border-left: 4px solid #818cf8; }
.tw-event-card.tone-rose { border-left: 4px solid #fb7185; }
.tw-event-card.tone-sky { border-left: 4px solid #38bdf8; }
.tw-event-card.tone-amber { border-left: 4px solid #fbbf24; }
.tw-event-card.tone-emerald { border-left: 4px solid #34d399; }
.tw-event-card.tone-violet { border-left: 4px solid #c084fc; }

.tw-sb-controls {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tw-sb-cast {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.tw-sb-npc-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px 4px 5px;
  border-radius: 99px;
  border: 1px solid rgba(212, 166, 86, 0.26);
  background: rgba(14, 20, 31, 0.85);
  color: #d6cebc;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.tw-sb-npc-btn.active {
  background: rgba(212, 166, 86, 0.24);
  color: #fef3c7;
  border-color: #f2cf83;
}

.tw-sb-ava {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  object-fit: cover;
}

.tw-sb-disguise-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12px;
  color: #c2b8a3;
  font-weight: 600;
}

.tw-disguise-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.tw-disguise-chip {
  padding: 3px 9px;
  border-radius: 99px;
  border: 1px solid rgba(212, 166, 86, 0.22);
  background: rgba(14, 20, 31, 0.82);
  color: #c2b8a3;
  font-size: 11.5px;
  cursor: pointer;
}
.tw-disguise-chip.active {
  background: rgba(84, 75, 196, 0.35);
  border-color: #818cf8;
  color: #e0e7ff;
  font-weight: 700;
}

.tw-sb-thread {
  min-height: 200px;
  max-height: 290px;
  overflow-y: auto;
  padding: 12px;
  border-radius: 12px;
  background: rgba(9, 13, 21, 0.78);
  border: 1px solid rgba(212, 166, 86, 0.2);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.tw-sb-intro {
  display: flex;
  gap: 12px;
  align-items: center;
  color: #c2b8a3;
  font-size: 13px;
}
.tw-sb-intro p {
  margin: 4px 0 0;
  font-size: 12.5px;
}

.tw-sb-intro-ava {
  width: 48px;
  height: 48px;
  border-radius: 12px;
  object-fit: cover;
}

.tw-sb-msg {
  display: flex;
}
.tw-sb-msg.user {
  justify-content: flex-end;
}

.tw-sb-bubble {
  max-width: 82%;
  padding: 9px 13px;
  border-radius: 12px;
  background: rgba(24, 31, 46, 0.92);
  border: 1px solid rgba(212, 166, 86, 0.26);
  color: #f5efe0;
  font-size: 13.5px;
  line-height: 1.5;
}
.tw-sb-msg.user .tw-sb-bubble {
  background: linear-gradient(180deg, #544bc4, #3d3599);
  color: #ffffff;
  border-color: rgba(165, 180, 252, 0.45);
}
.tw-sb-bubble p {
  margin: 0;
}

.tw-sb-mind {
  margin-top: 7px;
  padding-top: 6px;
  border-top: 1px dashed rgba(212, 166, 86, 0.26);
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: 12px;
  color: #f2cf83;
  font-style: italic;
}

.tw-sb-form {
  display: flex;
  gap: 8px;
}
.tw-storyteller-bar {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--tw-input-bg);
  border: 1px solid var(--tw-brass-dim);
}
.tw-st-label {
  font-size: 11.5px;
  font-weight: 700;
  color: var(--tw-parchment-muted);
}
.tw-st-chips {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.tw-bul-composer {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tw-bul-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.tw-bul-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
}
.tw-bul-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tw-bul-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  width: 100%;
}
.tw-bul-head small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
}
</style>
