<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { townSound } from '../sound'
import { useTownStore } from '../store'
import type { TownSkillCheckRecord, TownSkillName } from '../types'
import TownIcon from './TownIcon.vue'

const store = useTownStore()

const activeTab = ref<'check' | 'accuse'>('check')
const selectedSkill = ref<TownSkillName>('perception')
const selectedTargetKey = ref('scene:town_square')
const approachText = ref('')
const rolling = ref(false)
const rollingDisplayNum = ref(12)
const latestResult = ref<TownSkillCheckRecord | null>(null)
const accusedNpcId = ref('')
const motiveNote = ref('')
const accusing = ref(false)

const skills: TownSkillName[] = ['perception', 'insight', 'persuasion', 'stealth']

const targetOptions = computed(() => {
  const town = store.activeTown
  if (!town) return []
  const list: Array<{ key: string; targetType: 'npc' | 'object' | 'scene'; targetId: string; label: string }> = [
    { key: 'scene:town_square', targetType: 'scene', targetId: 'town_square', label: town.name },
  ]
  for (const n of town.npcs) {
    list.push({ key: `npc:${n.id}`, targetType: 'npc', targetId: n.id, label: `${n.name} (${n.roleTitle})` })
  }
  for (const o of town.interactiveObjects ?? []) {
    list.push({ key: `object:${o.id}`, targetType: 'object', targetId: o.id, label: o.name })
  }
  return list
})

const avatarStats = computed(() => store.activeTown?.avatarStats ?? { perception: 2, insight: 2, persuasion: 2, stealth: 2 })
const ruleSystem = computed(() => store.activeTown?.ruleSystem ?? 'd20')
const checkLog = computed(() => store.activeTown?.checkLog ?? [])

watch(
  () => store.diceCheckOpen,
  (open) => {
    if (!open) return
    activeTab.value = 'check'
    latestResult.value = null
    const t = store.diceCheckTarget
    if (t?.targetId) {
      selectedTargetKey.value = `${t.targetType}:${t.targetId}`
    }
    if (!accusedNpcId.value && store.activeTown?.npcs?.length) {
      accusedNpcId.value = store.activeTown.npcs[0].id
    }
  },
)

async function handleRoll() {
  if (rolling.value || !store.activeTown) return
  rolling.value = true
  townSound.click()
  const maxFace = ruleSystem.value === 'd100' ? 100 : 20
  const spinTimer = window.setInterval(() => {
    rollingDisplayNum.value = 1 + Math.floor(Math.random() * maxFace)
  }, 55)
  try {
    const [rawType, ...rest] = selectedTargetKey.value.split(':')
    const targetType = (rawType === 'npc' || rawType === 'object' ? rawType : 'scene') as 'npc' | 'object' | 'scene'
    const targetId = rest.join(':') || 'town_square'
    const [res] = await Promise.all([
      store.runSkillCheck({
        targetType,
        targetId,
        skill: selectedSkill.value,
        approach: approachText.value.trim(),
      }),
      new Promise((resolve) => window.setTimeout(resolve, 460)),
    ])
    if (res?.ok && res.check) {
      latestResult.value = res.check
      rollingDisplayNum.value = res.check.roll
      if (res.check.outcome === 'crit_success' || res.check.outcome === 'success') {
        townSound.sealContract()
      }
      approachText.value = ''
    }
  } finally {
    window.clearInterval(spinTimer)
    rolling.value = false
  }
}

async function handleAccuse() {
  if (accusing.value || !accusedNpcId.value) return
  accusing.value = true
  try {
    await store.submitAccusation(accusedNpcId.value, motiveNote.value.trim())
  } finally {
    accusing.value = false
  }
}
</script>

<template>
  <div v-if="store.diceCheckOpen && store.activeTown" class="town-overlay-backdrop" @click.self="store.diceCheckOpen = false">
    <div class="tw-card dice-dialog">
      <header class="dice-header">
        <div>
          <h3><TownIcon name="dice" :size="18" /> {{ store.copy.v4.diceModalTitle }}</h3>
          <p>{{ store.copy.v4.diceModalSubtitle }}</p>
        </div>
        <button data-df-ui="town" class="town-btn town-btn-sm" @click="store.diceCheckOpen = false">
          <TownIcon name="close" :size="14" />
        </button>
      </header>

      <div class="dice-tabs">
        <button
          data-df-ui="town"
          class="town-btn town-btn-sm"
          :class="{ 'town-btn-brass': activeTab === 'check' }"
          @click="activeTab = 'check'"
        >
          <TownIcon name="dice" :size="13" />
          <span>{{ store.copy.v4.diceCheckTab }}</span>
        </button>
        <button
          v-if="(store.activeTown.scenarioKind || 'mystery') === 'mystery'"
          data-df-ui="town"
          class="town-btn town-btn-sm"
          :class="{ 'town-btn-danger': activeTab === 'accuse' }"
          @click="activeTab = 'accuse'"
        >
          <TownIcon name="sparkles" :size="13" />
          <span>{{ store.copy.v4.diceAccuseTab }}</span>
        </button>
      </div>

      <!-- TAB 1: Skill Check Stage -->
      <div v-if="activeTab === 'check'" class="dice-body">
        <div class="dice-left">
          <label class="dice-field">
            <span>{{ store.copy.v4.diceTargetLabel }}</span>
            <select v-model="selectedTargetKey">
              <option v-for="opt in targetOptions" :key="opt.key" :value="opt.key">
                {{ opt.label }}
              </option>
            </select>
          </label>

          <div class="dice-field">
            <span>{{ store.copy.v4.diceSkillLabel }}</span>
            <div class="skill-grid">
              <button
                v-for="sk in skills"
                :key="sk"
                data-df-ui="town"
                class="skill-card"
                :class="{ active: selectedSkill === sk }"
                @click="selectedSkill = sk"
              >
                <div class="skill-card-top">
                  <strong>{{ store.copy.v4.skills[sk].label }}</strong>
                  <span class="skill-mod">+{{ avatarStats[sk] }}</span>
                </div>
                <small>{{ store.copy.v4.skills[sk].desc }}</small>
              </button>
            </div>
          </div>

          <label class="dice-field">
            <textarea
              v-model="approachText"
              rows="2"
              :placeholder="store.copy.v4.diceApproachPlaceholder"
            />
          </label>

          <button
            data-df-ui="town"
            class="town-btn town-btn-brass dice-roll-cta"
            :disabled="rolling"
            @click="handleRoll"
          >
            <TownIcon name="dice" :size="16" />
            <span>{{ rolling ? store.copy.v4.diceRolling : store.copy.v4.diceRollBtn }} ({{ ruleSystem.toUpperCase() }})</span>
          </button>
        </div>

        <div class="dice-right">
          <div class="dice-stage" :class="[latestResult?.outcome || '', { spinning: rolling }]">
            <div class="dice-poly">{{ ruleSystem === 'narrative' ? 'RP' : rollingDisplayNum }}</div>
            <template v-if="latestResult">
              <div class="dice-stamp" :class="latestResult.outcome">
                {{ store.copy.v4.outcomes[latestResult.outcome] }}
              </div>
              <div v-if="latestResult.ruleSystem === 'd20'" class="dice-math">
                d20 ({{ latestResult.roll }}) + {{ latestResult.modifier }} = {{ latestResult.total }} / DC {{ latestResult.dc }}
              </div>
              <div v-else-if="latestResult.ruleSystem === 'd100'" class="dice-math">
                d100 ({{ latestResult.roll }}) &le; {{ latestResult.dc }}
              </div>
              <p v-if="latestResult.unlockedClue" class="dice-clue-hit">
                {{ store.copy.v4.clueKeys[latestResult.unlockedClue.clueKey] || latestResult.unlockedClue.clueKey }}
              </p>
            </template>
          </div>

          <div class="dice-log-box">
            <h4>{{ store.copy.v4.diceLogTitle }}</h4>
            <div v-if="checkLog.length === 0" class="dice-empty">{{ store.copy.v4.diceNoLogsYet }}</div>
            <div v-else class="dice-log-list">
              <div v-for="item in checkLog.slice(0, 6)" :key="item.id" class="dice-log-row">
                <span class="log-badge" :class="item.outcome">{{ store.copy.v4.outcomes[item.outcome] }}</span>
                <span class="log-text">
                  {{ store.copy.v4.skills[item.skill].label }} · {{ item.targetName }}
                  <template v-if="item.ruleSystem !== 'narrative'"> ({{ item.total }} / {{ item.dc }})</template>
                </span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- TAB 2: Formal Accusation & Confrontation -->
      <div v-else class="accuse-body">
        <h4>{{ store.copy.v4.diceAccuseTitle }}</h4>
        <label class="dice-field">
          <span>{{ store.copy.v4.diceAccuseSelectLabel }}</span>
          <select v-model="accusedNpcId">
            <option v-for="n in store.activeTown.npcs" :key="n.id" :value="n.id">
              {{ n.name }} · {{ n.roleTitle }}
            </option>
            <option value="peace_pact">{{ store.copy.v4.dicePeacePactOption }}</option>
          </select>
        </label>
        <label class="dice-field">
          <textarea
            v-model="motiveNote"
            rows="3"
            :placeholder="store.copy.v4.diceAccuseMotivePlaceholder"
          />
        </label>
        <button
          data-df-ui="town"
          class="town-btn town-btn-danger dice-roll-cta"
          :disabled="accusing"
          @click="handleAccuse"
        >
          <TownIcon name="sparkles" :size="15" />
          <span>{{ store.copy.v4.diceAccuseSubmitBtn }}</span>
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.dice-dialog {
  width: min(820px, 95vw);
  max-height: 88vh;
  overflow-y: auto;
  padding: 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.dice-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.dice-header h3 {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 18px;
}
.dice-header p {
  margin: 4px 0 0;
  font-size: 12.5px;
  color: var(--tw-parchment-muted);
}
.dice-tabs {
  display: flex;
  gap: 8px;
}
.dice-body {
  display: grid;
  grid-template-columns: 1.15fr 0.95fr;
  gap: 16px;
}
.dice-left,
.dice-right,
.accuse-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.dice-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12.5px;
  font-weight: 600;
}
.skill-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.skill-card {
  text-align: left;
  padding: 9px 11px;
  border-radius: 10px;
  border: 1px solid var(--tw-brass-dim);
  background: var(--tw-input-bg);
  color: var(--tw-parchment);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.skill-card.active {
  border-color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
}
.skill-card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.skill-mod {
  font-size: 12px;
  font-weight: 800;
  color: var(--tw-brass);
}
.skill-card small {
  font-size: 11px;
  color: var(--tw-parchment-muted);
  font-weight: 400;
}
.dice-roll-cta {
  padding: 11px 16px;
  font-size: 14px;
}
.dice-stage {
  border: 1.5px solid var(--tw-brass-dim);
  border-radius: 14px;
  padding: 18px 14px;
  background: var(--tw-input-bg);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  min-height: 156px;
  justify-content: center;
}
.dice-poly {
  width: 68px;
  height: 68px;
  border-radius: 18px;
  border: 2px solid var(--tw-brass);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 28px;
  font-weight: 900;
  color: var(--tw-brass-bright);
  background: var(--tw-brass-faint);
}
.dice-stage.spinning .dice-poly {
  animation: diceBounce 0.16s infinite alternate;
}
@keyframes diceBounce {
  from { transform: scale(0.95) rotate(-6deg); }
  to { transform: scale(1.06) rotate(6deg); }
}
.dice-stamp {
  font-size: 15px;
  font-weight: 900;
  padding: 3px 12px;
  border-radius: 99px;
}
.dice-stamp.crit_success,
.dice-stamp.success {
  background: rgba(52, 211, 153, 0.2);
  color: var(--tw-jade);
}
.dice-stamp.failure,
.dice-stamp.crit_failure {
  background: rgba(224, 90, 90, 0.2);
  color: var(--tw-crimson);
}
.dice-math {
  font-size: 12px;
  color: var(--tw-parchment-muted);
}
.dice-clue-hit {
  margin: 4px 0 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--tw-brass-faint);
  border-left: 3px solid var(--tw-brass);
  font-size: 12.5px;
  line-height: 1.45;
}
.dice-log-box h4 {
  margin: 0 0 6px;
  font-size: 13px;
}
.dice-empty {
  font-size: 12px;
  color: var(--tw-parchment-muted);
}
.dice-log-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.dice-log-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  padding: 5px 8px;
  border-radius: 8px;
  background: var(--tw-input-bg);
}
.log-badge {
  font-size: 10.5px;
  font-weight: 800;
  padding: 2px 7px;
  border-radius: 99px;
  flex-shrink: 0;
}
.log-badge.crit_success,
.log-badge.success {
  background: rgba(52, 211, 153, 0.18);
  color: var(--tw-jade);
}
.log-badge.failure,
.log-badge.crit_failure {
  background: rgba(224, 90, 90, 0.18);
  color: var(--tw-crimson);
}
@media (max-width: 720px) {
  .dice-body {
    grid-template-columns: 1fr;
  }
}
</style>
