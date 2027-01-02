<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useTownStore } from '../store'
import TownIcon from './TownIcon.vue'

const store = useTownStore()

type CodexTab = 'live' | 'relations' | 'director'
const activeTab = ref<CodexTab>('live')
const whisperDraft = ref('')
const editName = ref('')
const editRole = ref('')
const editPersona = ref('')
const editArtExtra = ref('')
const savingProfile = ref(false)
const sendingWhisper = ref(false)
const uploadingPortrait = ref(false)
const uploadingSprite = ref(false)
const generatingNpcSprite = ref(false)

const npc = computed(() => {
  const town = store.activeTown
  if (!town || !store.inspectedNpcId) return null
  return town.npcs.find((n) => n.id === store.inspectedNpcId) ?? null
})

const isFollowed = computed(() => Boolean(npc.value && store.followedNpcId === npc.value.id))
const isPossessed = computed(() => Boolean(npc.value && store.activeTown?.socialLinks?.possessNpcId === npc.value.id))
const isCompanion = computed(() => Boolean(npc.value && store.activeTown?.socialLinks?.companionNpcId === npc.value.id))
const activeAppointment = computed(() =>
  npc.value ? (store.activeTown?.socialLinks?.appointments ?? []).find((a) => a.npcId === npc.value?.id) ?? null : null,
)
const isClearedSuspect = computed(() => Boolean(npc.value && (store.activeTown?.clearedNpcIds ?? []).includes(npc.value.id)))
const discoveredClues = computed(() => (store.activeTown?.fateSeed?.clues ?? []).filter((c) => c.discovered))
const appointLocId = ref('')
const confrontClueId = ref('')

async function togglePossess() {
  if (!npc.value) return
  if (isPossessed.value) {
    await store.setSocialLink({ action: 'unpossess' })
  } else {
    await store.setSocialLink({ action: 'possess', npcId: npc.value.id })
  }
}

async function toggleCompanion() {
  if (!npc.value) return
  if (isCompanion.value) {
    await store.setSocialLink({ action: 'unfollow' })
  } else {
    await store.setSocialLink({ action: 'follow', npcId: npc.value.id })
  }
}

async function scheduleAppoint() {
  if (!npc.value) return
  const loc = appointLocId.value || store.activeTown?.locations?.[0]?.id || 'main_area'
  await store.setSocialLink({ action: 'appoint', npcId: npc.value.id, locationId: loc })
}

async function cancelAppoint() {
  if (!npc.value) return
  await store.setSocialLink({ action: 'cancel_appointment', npcId: npc.value.id })
}

async function doConfront() {
  if (!npc.value) return
  const cid = confrontClueId.value || discoveredClues.value[0]?.id
  if (!cid) return
  await store.confrontNpc(npc.value.id, cid)
}

const relationList = computed(() => {
  if (!npc.value?.relations) return []
  return Object.entries(npc.value.relations)
    .map(([targetId, entry]) => ({
      targetId,
      targetName: entry.targetName || targetId,
      score: entry.score ?? 50,
      label: entry.label || '',
    }))
    .sort((a, b) => b.score - a.score)
})

const needsBars = computed(() => {
  const n = npc.value?.needs
  if (!n) return []
  const labels = store.copy.v2.needsLabels
  return [
    { key: 'energy', label: labels.energy, val: n.energy ?? 75, color: '#34d399' },
    { key: 'social', label: labels.social, val: n.social ?? 65, color: '#60a5fa' },
    { key: 'curiosity', label: labels.curiosity, val: n.curiosity ?? 70, color: '#c084fc' },
    { key: 'peace', label: labels.peace, val: n.peace ?? 68, color: '#f2cf83' },
  ]
})

const speakingNpcId = computed(() => store.activeStageTurn?.speakerId ?? '')

function formatLocation(locId: string): string {
  const town = store.activeTown
  if (!town) return locId
  const loc = town.locations?.find((l) => l.id === locId)
  if (loc?.name) return loc.name
  return town.themeLabels?.landmarks?.[locId] || store.copy.v2.regionNames[locId] || locId
}

watch(
  npc,
  (next) => {
    if (next) {
      editName.value = next.name || ''
      editRole.value = next.roleTitle || ''
      editPersona.value = next.personality || ''
      editArtExtra.value = ''
      whisperDraft.value = ''
      if (!appointLocId.value && store.activeTown?.locations?.length) {
        appointLocId.value = store.activeTown.locations[0].id
      }
      if (!confrontClueId.value && discoveredClues.value.length) {
        confrontClueId.value = discoveredClues.value[0].id
      }
    }
  },
  { immediate: true },
)

async function submitWhisper() {
  if (!npc.value || !whisperDraft.value.trim() || sendingWhisper.value) return
  sendingWhisper.value = true
  try {
    const ok = await store.sendWhisper(npc.value.id, whisperDraft.value)
    if (ok) whisperDraft.value = ''
  } finally {
    sendingWhisper.value = false
  }
}

async function saveProfile() {
  if (!npc.value || savingProfile.value) return
  savingProfile.value = true
  try {
    await store.updateNpcProfile(npc.value.id, {
      name: editName.value.trim(),
      roleTitle: editRole.value.trim(),
      personality: editPersona.value.trim(),
    })
  } finally {
    savingProfile.value = false
  }
}

async function onUploadNpcPortrait(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file || !npc.value) return
  uploadingPortrait.value = true
  try {
    const url = await store.uploadCustomPortraitFile(file)
    if (url && npc.value) {
      await store.updateNpcProfile(npc.value.id, { avatarUrl: url })
    }
  } finally {
    uploadingPortrait.value = false
    input.value = ''
  }
}

async function onUploadNpcSprite(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file || !npc.value) return
  uploadingSprite.value = true
  try {
    const res = await store.uploadCustomSpriteFile(file)
    if (res?.spriteSheetUrl && npc.value) {
      await store.updateNpcProfile(npc.value.id, { spriteSheetUrl: res.spriteSheetUrl })
    }
  } finally {
    uploadingSprite.value = false
    input.value = ''
  }
}

async function onAiGenNpcSprite21() {
  if (!npc.value || generatingNpcSprite.value) return
  generatingNpcSprite.value = true
  try {
    const res = await store.generateTownArt({
      kind: 'sprite21',
      prompt: `${editName.value || npc.value.name}, ${editRole.value || npc.value.roleTitle || 'villager'}, ${editPersona.value || npc.value.personality || ''}`,
      styleHint: 'Authentic 32-bit HD-2D pixel art RPG character spritesheet in Octopath Traveler style, crisp dark ink outlines',
      extraInstructions: editArtExtra.value.trim(),
    })
    if (res.ok && res.spriteSheetUrl && npc.value) {
      await store.updateNpcProfile(npc.value.id, { spriteSheetUrl: res.spriteSheetUrl })
    }
  } finally {
    generatingNpcSprite.value = false
  }
}

function openSandbox() {
  if (!npc.value) return
  store.openSandboxChat(npc.value.id)
}
</script>

<template>
  <aside
    v-if="store.activeTown && !store.sidePanelCollapsed"
    class="tw-codex-drawer tw-rpg-panel"
  >
    <!-- Header -->
    <div class="tw-codex-head">
      <div class="tw-codex-title">
        <button
          v-if="npc"
          data-df-ui="town"
          class="tw-codex-back"
          @click="store.inspectNpc(null, false)"
        >
          <TownIcon name="arrow-left" :size="14" />
        </button>
        <strong>{{ npc ? npc.name : store.copy.v2.codexTabCast }}</strong>
        <span class="tw-codex-count">
          {{ npc ? store.npcRoleLabel(npc) : `${store.activeTown.npcs.length}` }}
        </span>
      </div>
      <button
        data-df-ui="town"
        class="tw-codex-close"
        @click="store.sidePanelCollapsed = true"
      >
        <TownIcon name="close" :size="14" />
      </button>
    </div>

    <!-- MODE A: Resident Roster & Recent Chronicle -->
    <div v-if="!npc" class="tw-codex-scroll">
      <div class="tw-roster-grid">
        <button
          v-for="r in store.activeTown.npcs"
          :key="r.id"
          data-df-ui="town"
          class="tw-roster-card"
          :class="{ speaking: speakingNpcId === r.id, followed: store.followedNpcId === r.id }"
          @click="store.inspectNpc(r.id, true)"
        >
          <div class="tw-roster-avatar" :style="{ borderColor: r.accentColor || '#d4a656' }">
            <img v-if="r.avatarUrl" :src="r.avatarUrl" :alt="r.name" />
            <span v-else>{{ r.name.slice(0, 1) }}</span>
          </div>
          <div class="tw-roster-info">
            <div class="tw-roster-top">
              <strong>{{ r.name }}</strong>
              <span v-if="speakingNpcId === r.id" class="tw-speak-tag">
                {{ store.copy.v2.speakingBadge }}
              </span>
            </div>
            <span class="tw-roster-role">{{ store.npcRoleLabel(r) }}</span>
            <span class="tw-roster-loc">{{ formatLocation(r.locationId || 'main_area') }}</span>
          </div>
        </button>
      </div>

      <!-- Recent World Gazette / Chronicle -->
      <div v-if="store.activeTown.gazette?.length" class="tw-codex-section">
        <h4>{{ store.copy.v2.codexTabChronicle }}</h4>
        <div class="tw-chronicle-list">
          <div v-for="g in store.activeTown.gazette.slice(0, 6)" :key="g.id" class="tw-chronicle-item">
            <span class="tw-ch-day">D{{ g.day }}</span>
            <p>{{ g.text }}</p>
          </div>
        </div>
      </div>
    </div>

    <!-- MODE B: Character Dossier -->
    <div v-else class="tw-codex-scroll">
      <div class="tw-dossier-hero">
        <div class="tw-dossier-portrait" :style="{ borderColor: npc.accentColor || '#d4a656' }">
          <img v-if="npc.avatarUrl" :src="npc.avatarUrl" :alt="npc.name" />
        </div>
        <div class="tw-dossier-meta">
          <p class="tw-dossier-persona">{{ store.npcPersonalityText(npc) }}</p>
          <div v-if="npc.traits?.length || npc.currentGoal || isClearedSuspect" class="tw-trait-row">
            <span v-for="tr in (npc.traits ?? [])" :key="tr" class="tw-trait-chip">
              {{ store.copy.v4.traitLabels[tr] || tr }}
            </span>
            <span v-if="npc.currentGoal" class="tw-goal-chip">
              {{ store.copy.v4.goalLabels[npc.currentGoal.key] || npc.currentGoal.key }}
            </span>
            <span v-if="isClearedSuspect" class="tw-goal-chip">
              {{ store.copy.v4.confrontClearedBadge }}
            </span>
          </div>
          <div class="tw-dossier-actions">
            <button
              data-df-ui="town"
              class="town-btn"
              :class="isFollowed ? 'town-btn-green' : ''"
              @click="store.toggleFollowNpc(npc.id)"
            >
              <TownIcon name="compass" :size="13" />
              <span>{{ isFollowed ? store.copy.v2.unfollowCamBtn : store.copy.v2.followCamBtn }}</span>
            </button>
            <button data-df-ui="town" class="town-btn town-btn-indigo" @click="openSandbox">
              <TownIcon name="message" :size="13" />
              <span>{{ store.copy.v2.sandboxOpenBtn }}</span>
            </button>
          </div>
        </div>
      </div>

      <!-- Phase 2 Deep Avatar Social Links (Possess / Companion Follow / Appointment / Confront Clue) -->
      <div class="tw-social-card">
        <span class="tw-social-title">{{ store.copy.v4.socialActionsTitle }}</span>
        <div class="tw-social-btn-row">
          <button
            data-df-ui="town"
            class="town-btn town-btn-sm"
            :class="isPossessed ? 'town-btn-danger' : 'town-btn-brass'"
            @click="togglePossess"
          >
            {{ isPossessed ? store.copy.v4.socialUnpossessBtn : store.copy.v4.socialPossessBtn }}
          </button>
          <button
            data-df-ui="town"
            class="town-btn town-btn-sm"
            :class="isCompanion ? 'town-btn-green' : ''"
            @click="toggleCompanion"
          >
            {{ isCompanion ? store.copy.v4.socialUnfollowBtn : store.copy.v4.socialFollowBtn }}
          </button>
        </div>

        <div class="tw-appoint-row">
          <select v-model="appointLocId" class="tw-mini-select">
            <option v-for="loc in (store.activeTown?.locations ?? [])" :key="loc.id" :value="loc.id">
              {{ loc.name }}
            </option>
          </select>
          <button v-if="!activeAppointment" data-df-ui="town" class="town-btn town-btn-sm town-btn-indigo" @click="scheduleAppoint">
            {{ store.copy.v4.socialAppointBtn }}
          </button>
          <button v-else data-df-ui="town" class="town-btn town-btn-sm" @click="cancelAppoint">
            {{ store.copy.v4.socialCancelAppointBtn }} ({{ activeAppointment.locationName }})
          </button>
        </div>

        <div v-if="discoveredClues.length > 0" class="tw-appoint-row">
          <select v-model="confrontClueId" class="tw-mini-select">
            <option v-for="cl in discoveredClues" :key="cl.id" :value="cl.id">
              {{ store.copy.v4.clueKeys[cl.clueKey] || cl.clueKey }} ({{ cl.targetName }})
            </option>
          </select>
          <button data-df-ui="town" class="town-btn town-btn-sm town-btn-brass" @click="doConfront">
            {{ store.copy.v4.confrontBtn }}
          </button>
        </div>
      </div>

      <!-- Inner Thought -->
      <div v-if="npc.innerThought" class="tw-dossier-mind">
        <span class="tw-dm-badge">{{ store.copy.v2.mindBadge }}</span>
        <p>{{ npc.innerThought }}</p>
      </div>

      <!-- RPG Needs Gauges -->
      <div v-if="needsBars.length" class="tw-needs-box">
        <div v-for="b in needsBars" :key="b.key" class="tw-need-row">
          <span class="tw-need-label">{{ b.label }}</span>
          <div class="tw-need-track">
            <div class="tw-need-fill" :style="{ width: `${b.val}%`, background: b.color }" />
          </div>
          <span class="tw-need-val">{{ b.val }}</span>
        </div>
      </div>

      <!-- Dossier Tabs -->
      <div class="tw-dossier-tabs">
        <button
          data-df-ui="town"
          class="tw-dtab"
          :class="{ active: activeTab === 'live' }"
          @click="activeTab = 'live'"
        >
          {{ store.copy.v2.inspectorTabs.live }}
        </button>
        <button
          data-df-ui="town"
          class="tw-dtab"
          :class="{ active: activeTab === 'relations' }"
          @click="activeTab = 'relations'"
        >
          {{ store.copy.v2.inspectorTabs.relations }}
        </button>
        <button
          data-df-ui="town"
          class="tw-dtab"
          :class="{ active: activeTab === 'director' }"
          @click="activeTab = 'director'"
        >
          {{ store.copy.v2.inspectorTabs.director }}
        </button>
      </div>

      <!-- Live History Tab -->
      <div v-if="activeTab === 'live'" class="tw-tab-body">
        <div v-if="npc.speechHistory?.length" class="tw-speech-feed">
          <div v-for="s in npc.speechHistory" :key="s.id" class="tw-speech-entry">
            <div class="tw-se-meta">
              <span>D{{ s.day }} {{ s.timeText }}</span>
              <span>{{ formatLocation(s.location) }}</span>
            </div>
            <p class="tw-se-line">“{{ s.speech }}”</p>
            <p v-if="s.innerThought" class="tw-se-mind">{{ s.innerThought }}</p>
          </div>
        </div>
        <p v-else class="tw-empty-note">{{ store.copy.v2.noSpeechYet }}</p>

        <div v-if="npc.memories?.length" class="tw-codex-section">
          <h4>{{ store.copy.v2.liveFeedTitle }}</h4>
          <ul class="tw-mem-list">
            <li v-for="(m, idx) in npc.memories" :key="idx">{{ m }}</li>
          </ul>
        </div>
      </div>

      <!-- Relations Tab -->
      <div v-else-if="activeTab === 'relations'" class="tw-tab-body">
        <div v-if="relationList.length" class="tw-rel-list">
          <div v-for="rel in relationList" :key="rel.targetId" class="tw-rel-item">
            <div class="tw-rel-head">
              <strong>{{ rel.targetName }}</strong>
              <span class="tw-rel-score">{{ rel.score }}/100</span>
            </div>
            <div class="tw-rel-bar">
              <div
                class="tw-rel-fill"
                :style="{
                  width: `${rel.score}%`,
                  background: rel.score >= 70 ? '#34d399' : rel.score <= 40 ? '#f87171' : '#e6b85c',
                }"
              />
            </div>
          </div>
        </div>
        <p v-else class="tw-empty-note">{{ store.copy.v2.noRelationsYet }}</p>
      </div>

      <!-- Director Tab (Whisper & Live Profile Edit) -->
      <div v-else class="tw-tab-body">
        <div class="tw-dir-box">
          <label>{{ store.copy.v2.whisperLabel }}</label>
          <textarea
            v-model="whisperDraft"
            rows="2"
            :placeholder="store.copy.v2.whisperPlaceholder"
          />
          <button
            data-df-ui="town"
            class="town-btn town-btn-indigo"
            :disabled="sendingWhisper || !whisperDraft.trim()"
            @click="submitWhisper"
          >
            <TownIcon name="sparkles" :size="13" />
            <span>{{ store.copy.v2.whisperSendBtn }}</span>
          </button>
        </div>

        <div class="tw-dir-box">
          <label>{{ store.copy.v4.castNameLabel }}</label>
          <input v-model="editName" type="text" />
          <label>{{ store.copy.v2.editRoleLabel }}</label>
          <input v-model="editRole" type="text" />
          <label>{{ store.copy.v2.editPersonalityLabel }}</label>
          <textarea v-model="editPersona" rows="3" />
          <label>{{ store.copy.v4.artExtraPromptLabel }}</label>
          <input v-model="editArtExtra" type="text" :placeholder="store.copy.v4.artExtraPromptPlaceholder" />
          <div class="tw-dir-upload-row">
            <label class="town-btn town-btn-sm town-btn-brass">
              <span>{{ store.copy.v4.customUploadPortraitBtn }}</span>
              <input type="file" accept="image/png,image/jpeg,image/webp" hidden :disabled="uploadingPortrait" @change="onUploadNpcPortrait" />
            </label>
            <label class="town-btn town-btn-sm town-btn-indigo">
              <span>{{ store.copy.v4.customUploadSpriteBtn }}</span>
              <input type="file" accept="image/png,image/jpeg,image/webp" hidden :disabled="uploadingSprite" @change="onUploadNpcSprite" />
            </label>
            <button
              data-df-ui="town"
              class="town-btn town-btn-sm town-btn-brass"
              :disabled="generatingNpcSprite"
              @click="onAiGenNpcSprite21"
            >
              <TownIcon name="sparkles" :size="12" />
              <span>{{ generatingNpcSprite ? '...' : store.copy.v4.aiGenSprite21Btn }}</span>
            </button>
            <a
              href="/shared-assets/town-assets/worlds/templates/reference-21frame.png"
              download="diceframe-21frame-template.png"
              class="town-btn town-btn-sm"
            >
              <span>{{ store.copy.v4.downloadTemplate21Btn }}</span>
            </a>
          </div>
          <button
            data-df-ui="town"
            class="town-btn town-btn-brass"
            :disabled="savingProfile"
            @click="saveProfile"
          >
            <span>{{ store.copy.v2.saveProfileBtn }}</span>
          </button>
        </div>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.tw-codex-drawer {
  position: fixed;
  top: 14px;
  right: 14px;
  bottom: 14px;
  width: 332px;
  z-index: 38;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-radius: 16px;
}

.tw-codex-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 13px 14px;
  border-bottom: 1px solid rgba(212, 166, 86, 0.24);
  background: rgba(10, 14, 22, 0.55);
}

.tw-codex-title {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.tw-codex-title strong {
  font-family: 'Noto Serif SC', Georgia, serif;
  font-size: 16px;
  color: #f7e6bf;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.tw-codex-count {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 99px;
  background: rgba(212, 166, 86, 0.16);
  color: #e6c687;
  white-space: nowrap;
}

.tw-codex-back,
.tw-codex-close {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  border: 1px solid rgba(212, 166, 86, 0.28);
  background: rgba(24, 31, 46, 0.85);
  color: #dcd3bf;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.tw-codex-back:hover,
.tw-codex-close:hover {
  border-color: #f2cf83;
  color: #fff;
}

.tw-codex-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.tw-roster-grid {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.tw-roster-card {
  display: flex;
  align-items: center;
  gap: 11px;
  width: 100%;
  padding: 9px 10px;
  border-radius: 12px;
  border: 1px solid rgba(212, 166, 86, 0.2);
  background: rgba(13, 18, 28, 0.72);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.14s ease, background 0.14s ease, transform 0.12s ease;
}
.tw-roster-card:hover {
  border-color: rgba(242, 207, 131, 0.65);
  background: rgba(26, 34, 52, 0.88);
  transform: translateX(-2px);
}
.tw-roster-card.speaking {
  border-color: rgba(242, 207, 131, 0.82);
  background: rgba(42, 34, 20, 0.72);
}

.tw-roster-avatar {
  width: 44px;
  height: 44px;
  border-radius: 10px;
  overflow: hidden;
  border: 2px solid #d4a656;
  background: #141a27;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #f2cf83;
  font-weight: 800;
}
.tw-roster-avatar img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.tw-roster-info {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.tw-roster-top {
  display: flex;
  align-items: center;
  gap: 6px;
}
.tw-roster-top strong {
  font-size: 13.5px;
  color: #f6efe0;
}
.tw-speak-tag {
  font-size: 9.5px;
  font-weight: 800;
  padding: 1px 6px;
  border-radius: 99px;
  background: rgba(242, 207, 131, 0.22);
  color: #fde68a;
}
.tw-roster-role {
  font-size: 11.5px;
  color: #c2b8a3;
}
.tw-roster-loc {
  font-size: 10.5px;
  color: #8c96ab;
}

.tw-codex-section h4 {
  margin: 0 0 8px;
  font-size: 12.5px;
  color: #f2cf83 !important;
  letter-spacing: 0.04em;
}

.tw-chronicle-list {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.tw-chronicle-item {
  display: flex;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 9px;
  background: rgba(9, 13, 20, 0.65);
  border: 1px solid rgba(212, 166, 86, 0.16);
}
.tw-ch-day {
  font-size: 10.5px;
  font-weight: 800;
  color: #f2cf83;
  flex-shrink: 0;
}
.tw-chronicle-item p {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: #d3cab7;
}

/* Dossier Mode */
.tw-dossier-hero {
  display: flex;
  gap: 12px;
  align-items: flex-start;
}
.tw-dossier-portrait {
  width: 72px;
  height: 72px;
  border-radius: 12px;
  overflow: hidden;
  border: 2px solid #d4a656;
  flex-shrink: 0;
}
.tw-dossier-portrait img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.tw-dossier-meta {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tw-dossier-persona {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: #d6cebc;
}
.tw-dossier-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.tw-dossier-mind {
  padding: 8px 10px;
  border-radius: 10px;
  background: rgba(212, 166, 86, 0.1);
  border-left: 2.5px solid #e6b85c;
}
.tw-dm-badge {
  font-size: 10px;
  font-weight: 800;
  color: #f2cf83;
  display: block;
  margin-bottom: 3px;
}
.tw-dossier-mind p {
  margin: 0;
  font-size: 12px;
  font-style: italic;
  color: #efe3c6;
  line-height: 1.45;
}

.tw-needs-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px;
  border-radius: 10px;
  background: rgba(10, 14, 22, 0.65);
  border: 1px solid rgba(212, 166, 86, 0.16);
}
.tw-need-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11px;
}
.tw-need-label {
  width: 44px;
  color: #b8af9c;
}
.tw-need-track {
  flex: 1;
  height: 6px;
  border-radius: 99px;
  background: rgba(255, 255, 255, 0.08);
  overflow: hidden;
}
.tw-need-fill {
  height: 100%;
  border-radius: 99px;
}
.tw-need-val {
  width: 26px;
  text-align: right;
  color: #e6dcc7;
  font-weight: 700;
}

.tw-dossier-tabs {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 5px;
}
.tw-dtab {
  padding: 6px 8px;
  border-radius: 8px;
  border: 1px solid rgba(212, 166, 86, 0.22);
  background: rgba(16, 22, 34, 0.8);
  color: #b5ac9a;
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
}
.tw-dtab.active {
  background: rgba(212, 166, 86, 0.22);
  border-color: #f2cf83;
  color: #fef3c7;
}

.tw-tab-body {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.tw-speech-feed {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tw-speech-entry {
  padding: 9px 10px;
  border-radius: 10px;
  background: rgba(10, 14, 22, 0.7);
  border: 1px solid rgba(212, 166, 86, 0.16);
}
.tw-se-meta {
  display: flex;
  justify-content: space-between;
  font-size: 10.5px;
  color: #9b9380;
  margin-bottom: 4px;
}
.tw-se-line {
  margin: 0;
  font-size: 12.5px;
  color: #f5efe0;
  line-height: 1.5;
}
.tw-se-mind {
  margin: 5px 0 0;
  font-size: 11.5px;
  font-style: italic;
  color: #dfca9b;
}

.tw-mem-list {
  margin: 0;
  padding-left: 16px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 12px;
  color: #cfc6b2;
}

.tw-rel-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tw-rel-item {
  padding: 8px 10px;
  border-radius: 9px;
  background: rgba(10, 14, 22, 0.65);
  border: 1px solid rgba(212, 166, 86, 0.16);
}
.tw-rel-head {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  margin-bottom: 5px;
}
.tw-rel-score {
  color: #f2cf83;
  font-weight: 700;
}
.tw-rel-bar {
  height: 5px;
  border-radius: 99px;
  background: rgba(255, 255, 255, 0.08);
  overflow: hidden;
}
.tw-rel-fill {
  height: 100%;
  border-radius: 99px;
}

.tw-dir-box {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 10px;
  border-radius: 10px;
  background: rgba(10, 14, 22, 0.68);
  border: 1px solid rgba(212, 166, 86, 0.2);
}
.tw-dir-box label {
  font-size: 11.5px;
  font-weight: 700;
  color: #e6c687;
}

.tw-empty-note {
  margin: 8px 0;
  font-size: 12px;
  color: #8f99ad;
  text-align: center;
}
.tw-dir-upload-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px;
}
.tw-dir-upload-row .town-btn {
  width: 100%;
  padding: 0 8px !important;
  font-size: 11px;
}
.tw-trait-row {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-bottom: 6px;
}
.tw-trait-chip,
.tw-goal-chip {
  font-size: 10.5px;
  font-weight: 800;
  padding: 2px 7px;
  border-radius: 99px;
  background: var(--tw-brass-faint);
  border: 1px solid var(--tw-brass-dim);
  color: var(--tw-brass-bright);
}
.tw-goal-chip {
  color: var(--tw-jade);
  border-color: rgba(52, 211, 153, 0.42);
}
.tw-social-card {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 9px 10px;
  border-radius: 10px;
  background: var(--tw-surface-2);
  border: 1px solid var(--tw-brass-dim);
}
.tw-social-title {
  font-size: 11px;
  font-weight: 800;
  color: var(--tw-brass-bright);
}
.tw-social-btn-row,
.tw-appoint-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.tw-mini-select {
  flex: 1;
  min-width: 110px;
  padding: 4px 8px;
  border-radius: 7px;
  font-size: 11.5px;
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  border: 1px solid var(--tw-brass-dim);
}
</style>
