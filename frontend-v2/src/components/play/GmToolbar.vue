<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { NIcon } from 'naive-ui'
import {
  PlayForwardOutline, ArrowUndoOutline, ShareOutline, BugOutline,
  BookOutline, PeopleOutline, LockOpenOutline, LockClosedOutline,
  SettingsOutline, PlaySkipForwardOutline, DownloadOutline, RefreshOutline,
  TrashOutline, SendOutline, ImageOutline, MapOutline,
  ReaderOutline,
  CashOutline,
  StopCircleOutline,
} from '@vicons/ionicons5'
import type { GameDetail, GmStyle, LogEntry, Player, StoryMode } from '@/api/types'
import { useLocale } from '@/composables/useLocale'
import GmWorkspace from '@/features/play/workbench/GmWorkspace.vue'
import { gameLorebookCopy } from './gameLorebookCopy'
import StoryPortraits from '@/features/play/story/StoryPortraits.vue'
import GameSessionPreferences from '@/features/play/preferences/GameSessionPreferences.vue'
import GameDefaultActions from '@/features/play/preferences/GameDefaultActions.vue'
import RunStoryPanel from '@/features/play/run-story/RunStoryPanel.vue'
import RunFinalePanel from '@/features/play/run-story/RunFinalePanel.vue'
import TravelApprovalCard from '@/features/play/travel/TravelApprovalCard.vue'
import { pendingPostChecks } from '@/features/play/check-decisions/projection'

const props = defineProps<{ detail: GameDetail; players: Player[]; isGm: boolean; recapBusy?: boolean; manualImageEnabled?: boolean; manualImageBusy?: boolean; needsAttention?: boolean; gameKey?: string; log?: LogEntry[]; ruleId?: string }>()
// 强制推进 = 中止在飞生成并重新处理本回合；只有本轮真的在判定/生成时才有意义
// （平时点它等同于「推进」，所以平时禁用，避免两个按钮行为重复）。
const forceAdvanceAvailable = computed(() => props.detail?.state === 'active_judgment')
// 判定阶段仍有未处理的幸运 / 孤注一掷：同一个强制推进会按原结果关闭它们。
const continueAsFailure = computed(() => forceAdvanceAvailable.value && pendingPostChecks(props.detail).length > 0)
const emit = defineEmits<{
  advance: []
  'force-advance': []
  rollback: []
  recap: []
  invite: []
  'bot-bind': []
  mode: []
  'narrative-perspective': [perspective: 'auto' | 'immersive' | 'third_person']
  'story-mode': [payload: { mode: StoryMode }]
  'gm-style': [payload: { gm_style: GmStyle | null }]
  'advancement-control': [payload: Record<string, string | number>]
  access: []
  command: [text: string]
  perception: [uid: string, text: string]
  export: []
  reset: []
  restart: []
  'world-switch': []
  'lorebooks': []
  'game-settings': []
  'scene-image': []
  'map-background': []
  payment: []
  'generate-current-round': []
  refresh: []
}>()

const cmdText = ref('')
const percTarget = ref('')
const percText = ref('')
const xpAwards = reactive<Record<string, number>>({})
const workspace = ref<InstanceType<typeof GmWorkspace> | null>(null)
const preferencesRevision = ref(0)
defineExpose({ openSection: (section: 'advance' | 'party' | 'settings') => workspace.value?.select(section) })
const { t, locale } = useLocale()
const gameLorebookText = computed(() => gameLorebookCopy(locale.value))

// 当前对局 GM 叙事风格：detail.gm_style_override === null/undefined → 跟随世界；
// 显式 dict（含全缺省）→ 对局覆盖。draft 用纯 string 承载控件值，保存时收敛。
const gmStyleFollowWorld = computed(() => props.detail?.gm_style_override == null)
const gmStyleDraft = reactive({ tone: '', verbosity: 'normal', pace: 'normal', custom_instructions: '' })
watch(() => props.detail?.gm_style_override, (override) => {
  const style: GmStyle = override ?? {}
  gmStyleDraft.tone = String(style.tone ?? '')
  gmStyleDraft.verbosity = String(style.verbosity ?? 'normal')
  gmStyleDraft.pace = String(style.pace ?? 'normal')
  gmStyleDraft.custom_instructions = String(style.custom_instructions ?? '')
}, { immediate: true })

const tonePresets = [
  { value: '', key: 'gmStyleToneDefault' },
  { value: 'literary', key: 'gmStyleToneLiterary' },
  { value: 'direct', key: 'gmStyleToneDirect' },
  { value: 'humorous', key: 'gmStyleToneHumorous' },
  { value: 'dark', key: 'gmStyleToneDark' },
] as const
const verbosityOptions = [
  { value: 'brief', key: 'gmStyleVerbosityBrief' },
  { value: 'normal', key: 'gmStyleVerbosityNormal' },
  { value: 'detailed', key: 'gmStyleVerbosityDetailed' },
] as const
const paceOptions = [
  { value: 'slow', key: 'gmStylePaceSlow' },
  { value: 'normal', key: 'gmStylePaceNormal' },
  { value: 'fast', key: 'gmStylePaceFast' },
] as const

function saveGmStyle() {
  emit('gm-style', { gm_style: { ...gmStyleDraft } as GmStyle })
}
function setGmStyleField(field: 'tone' | 'verbosity' | 'pace', value: string) {
  gmStyleDraft[field] = value
  saveGmStyle()
}
function setGmStyleSource(followWorld: boolean) {
  if (followWorld) {
    emit('gm-style', { gm_style: null })
    return
  }
  Object.assign(gmStyleDraft, { tone: '', verbosity: 'normal', pace: 'normal', custom_instructions: '' })
  saveGmStyle()
}

function run() { if (cmdText.value.trim()) { emit('command', cmdText.value.trim()); cmdText.value = '' } }
function sendPerc() { if (percTarget.value && percText.value.trim()) { emit('perception', percTarget.value, percText.value.trim()); percText.value = '' } }
function changeNarrativePerspective(event: Event) {
  const perspective = (event.target as HTMLSelectElement).value
  if (perspective === 'auto' || perspective === 'immersive' || perspective === 'third_person') {
    emit('narrative-perspective', perspective)
  }
}
function changeStoryMode(event: Event) {
  const mode = (event.target as HTMLSelectElement).value
  if (mode === 'prose' || mode === 'dialogue') emit('story-mode', { mode })
}
function configureAdvancement(field: 'mode' | 'authority', event: Event) {
  const value = (event.target as HTMLSelectElement).value
  emit('advancement-control', {
    action: 'configure',
    mode: field === 'mode' ? value : (props.detail.advancement?.mode || 'milestone'),
    authority: field === 'authority' ? value : (props.detail.advancement?.authority || 'ai_gm'),
  })
}
function grantAdvancement(userId: string) {
  emit('advancement-control', { action: 'grant', user_id: userId })
}
function awardXp(userId: string) {
  const amount = Math.max(1, Math.trunc(Number(xpAwards[userId] || 0)))
  if (!amount) return
  emit('advancement-control', { action: 'award_xp', user_id: userId, amount })
}
</script>

<template>
  <section v-if="isGm" class="gm-toolbar panel df-gm-console">
    <GmWorkspace ref="workspace" :needs-attention="needsAttention">
      <template #advance>
        <div class="gm-group gm-flow-group df-gm-card">
          <div class="df-gm-card__head">
            <h4>{{ t('flow') }}</h4>
            <span v-if="detail.round_number" class="df-gm-round-pill">{{ t('roundLabel', { round: detail.round_number }) }}</span>
          </div>
          <button
            type="button"
            class="df-gm-hero-cta"
            data-df-ui="button"
            @click="emit('advance')"
          >
            <NIcon :component="PlayForwardOutline" size="16" />
            <span>{{ t('advance') }}</span>
          </button>
          <div class="df-gm-flow-subgrid">
            <button type="button" @click="emit('rollback')"><NIcon :component="ArrowUndoOutline" size="14" /> {{ t('rollback') }}</button>
            <button
              type="button"
              :class="{ 'df-gm-btn--warn': forceAdvanceAvailable }"
              :disabled="!forceAdvanceAvailable"
              :title="t(continueAsFailure ? 'gmContinueAsFailureHint' : 'gmForceAdvanceHint')"
              @click="emit('force-advance')"
            ><NIcon :component="StopCircleOutline" size="14" /> {{ t(continueAsFailure ? 'gmContinueAsFailure' : 'gmForceAdvance') }}</button>
            <button type="button" :disabled="recapBusy" @click="emit('recap')"><NIcon :component="ReaderOutline" size="14" /> {{ recapBusy ? t('storyRecapGenerating') : t('storyRecapGenerate') }}</button>
            <button type="button" @click="emit('payment')"><NIcon :component="CashOutline" size="14" /> {{ t('createPaymentProposal') }}</button>
          </div>
        </div>

        <slot name="advance" />
        <RunStoryPanel v-if="gameKey" :game-key="gameKey" :revision="`${detail.round_number || 0}:${detail.gm_workspace_revision || ''}:${detail.run_lifecycle?.status}`" @changed="emit('refresh')" />
        <RunFinalePanel v-if="gameKey" :game-key="gameKey" :revision="`${detail.round_number || 0}:${detail.gm_workspace_revision || ''}:${detail.run_lifecycle?.status}`" :is-gm="isGm" @changed="emit('refresh')" />
        <TravelApprovalCard v-if="gameKey" :game-key="gameKey" :players="players" @changed="emit('refresh')" />

        <details class="perc gm-perc gm-console-section df-gm-accordion">
          <summary>{{ t('sceneImageManage') }} · {{ gameLorebookText.title }}</summary>
          <div class="gm-group gm-scene-group df-gm-scene-grid">
            <button v-if="manualImageEnabled" type="button" :disabled="manualImageBusy" @click="emit('generate-current-round')"><NIcon :component="ImageOutline" size="14" /> {{ manualImageBusy ? t('generatingImage') : t('generateRoundImage') }}</button>
            <button type="button" @click="emit('scene-image')"><NIcon :component="ImageOutline" size="14" /> {{ t('sceneImageManage') }}</button>
            <button type="button" @click="emit('map-background')"><NIcon :component="MapOutline" size="14" /> {{ t('mapBackgroundManage') }}</button>
            <button type="button" @click="emit('world-switch')"><NIcon :component="BookOutline" size="14" /> {{ t('switchLorebook') }}</button>
            <button type="button" data-testid="gm-game-lorebooks" @click="emit('lorebooks')"><NIcon :component="BookOutline" size="14" /> {{ gameLorebookText.title }}</button>
          </div>
        </details>
      </template>

      <template #party="{ active }">
        <section class="df-gm-card">
          <div class="df-gm-card__head">
            <h4>{{ t('players') }}</h4>
            <span class="df-gm-round-pill">{{ players.length }}</span>
          </div>
          <div class="df-gm-seat-actions">
            <button type="button" @click="emit('invite')"><NIcon :component="ShareOutline" size="14" /> {{ t('inviteLink') }}</button>
            <button type="button" @click="emit('bot-bind')" :title="t('botBindCopied')"><NIcon :component="BugOutline" size="14" /> {{ t('botBind') }}</button>
            <button type="button" class="df-gm-access-btn" @click="emit('access')">
              <NIcon :component="detail.player_access_open === false ? LockOpenOutline : LockClosedOutline" size="14" />
              <span>{{ detail.player_access_open === false ? t('openAccess') : t('closeAccess') }}</span>
            </button>
          </div>
        </section>

        <section class="df-gm-card df-gm-whisper">
          <div class="df-gm-card__head">
            <h4>{{ t('perceptionPrivate') }}</h4>
          </div>
          <div class="perc-row df-gm-whisper-form">
            <select v-model="percTarget">
              <option value="">{{ t('chooseCharacter') }}</option>
              <option v-for="p in players" :key="p.user_id" :value="p.user_id">{{ p.character_name }}</option>
            </select>
            <div class="df-gm-whisper-input-row">
              <input v-model="percText" :placeholder="t('perceptionPlaceholder')" @keydown.enter="sendPerc">
              <button type="button" @click="sendPerc"><NIcon :component="SendOutline" size="14" /> {{ t('send') }}</button>
            </div>
          </div>
        </section>

        <slot name="party" :active="active" />
      </template>

      <template #settings>
        <div class="gm-group gm-grow gm-command-group df-gm-card">
          <h4>{{ t('commandGroup') }}</h4>
          <div class="df-gm-command-row">
            <input v-model="cmdText" :placeholder="t('gmCommandPlaceholder')" @keydown.enter="run">
            <button type="button" @click="run"><NIcon :component="PlaySkipForwardOutline" size="14" /> {{ t('execute') }}</button>
          </div>
        </div>

        <details class="perc gm-perc gm-console-section df-gm-accordion">
          <summary>{{ t('gmNarrativeStyleTitle') }}</summary>
          <div class="gm-console-section-actions">
            <label class="gm-narrative-setting">
              <span>{{ t('narrativePerspective') }}</span>
              <select :value="detail.narrative_perspective || 'auto'" @change="changeNarrativePerspective">
                <option value="auto">{{ t('narrativeAuto') }}</option>
                <option value="immersive">{{ t('narrativeImmersive') }}</option>
                <option value="third_person">{{ t('narrativeThirdPerson') }}</option>
              </select>
              <small>{{ t('narrativeChangeHint') }}</small>
            </label>
            <label class="gm-narrative-setting">
              <span>{{ t('storyMode') }}</span>
              <select data-testid="story-mode-select" :value="detail.story_mode || 'prose'" @change="changeStoryMode">
                <option value="prose">{{ t('storyModeProse') }}</option>
                <option value="dialogue">{{ t('storyModeDialogue') }}</option>
              </select>
              <small>{{ t('storyModeHint') }}</small>
            </label>
            <div class="gm-narrative-setting">
              <span>{{ t('gmStyleTitle') }}</span>
              <div class="gm-style-source-options">
                <button type="button" :class="{ active: gmStyleFollowWorld }" @click="setGmStyleSource(true)">{{ t('gmStyleFollowWorld') }}</button>
                <button type="button" :class="{ active: !gmStyleFollowWorld }" @click="setGmStyleSource(false)">{{ t('gmStyleOverrideCurrent') }}</button>
              </div>
              <small>{{ t('gmStyleHint') }}</small>
            </div>
            <template v-if="!gmStyleFollowWorld">
              <label class="gm-narrative-setting">
                <span>{{ t('gmStyleTone') }}</span>
                <div class="gm-style-options">
                  <button v-for="preset in tonePresets" :key="preset.value" type="button"
                          :class="{ active: gmStyleDraft.tone === preset.value }"
                          @click="setGmStyleField('tone', preset.value)">{{ t(preset.key) }}</button>
                </div>
              </label>
              <label class="gm-narrative-setting">
                <span>{{ t('gmStyleVerbosity') }}</span>
                <div class="gm-style-options">
                  <button v-for="option in verbosityOptions" :key="option.value" type="button"
                          :class="{ active: gmStyleDraft.verbosity === option.value }"
                          @click="setGmStyleField('verbosity', option.value)">{{ t(option.key) }}</button>
                </div>
              </label>
              <label class="gm-narrative-setting">
                <span>{{ t('gmStylePace') }}</span>
                <div class="gm-style-options">
                  <button v-for="option in paceOptions" :key="option.value" type="button"
                          :class="{ active: gmStyleDraft.pace === option.value }"
                          @click="setGmStyleField('pace', option.value)">{{ t(option.key) }}</button>
                </div>
              </label>
              <label class="gm-narrative-setting">
                <span>{{ t('gmStyleCustom') }}</span>
                <textarea v-model="gmStyleDraft.custom_instructions" rows="3" maxlength="2000"
                          :placeholder="t('gmStyleCustomPlaceholder')" @change="saveGmStyle"></textarea>
              </label>
            </template>
            <details v-if="gameKey && log" class="perc gm-perc gm-console-section df-gm-accordion">
              <summary>{{ t('storyPortraits') }}</summary>
              <StoryPortraits :game-key="gameKey" :log="log" :rule-id="ruleId" @refresh="emit('refresh')" />
            </details>
          </div>
        </details>

        <details class="perc gm-perc gm-console-section df-gm-accordion">
          <summary>{{ t('gameSettings') }}</summary>
          <div class="df-gm-settings-stack">
            <GameSessionPreferences v-if="gameKey" :game-key="gameKey" :revision="preferencesRevision" @changed="emit('refresh')" />
            <div v-if="detail.ruleset_runtime?.id === 'core:dnd2024' && detail.advancement" class="gm-advancement-section">
              <h5 class="df-gm-subhead">{{ t('advancementPolicy') }}</h5>
              <div class="gm-advancement-settings">
                <label>
                  <span>{{ t('advancementMode') }}</span>
                  <select :value="detail.advancement.mode" @change="configureAdvancement('mode', $event)">
                    <option value="milestone">{{ t('advancementMilestone') }}</option>
                    <option value="xp">{{ t('advancementXp') }}</option>
                  </select>
                </label>
                <label>
                  <span>{{ t('advancementAuthority') }}</span>
                  <select :value="detail.advancement.authority" @change="configureAdvancement('authority', $event)">
                    <option value="ai_gm">{{ t('advancementAiGm') }}</option>
                    <option value="gm">{{ t('advancementHumanGm') }}</option>
                  </select>
                </label>
              </div>
              <div class="gm-advancement-players">
                <article v-for="row in detail.advancement.players" :key="row.user_id">
                  <div>
                    <strong>{{ row.character_name }}</strong>
                    <small v-if="row.entitled">{{ t('advancementGranted', { level: row.target_level }) }}</small>
                    <small v-else-if="detail.advancement.mode === 'xp'">XP {{ row.xp }} / {{ row.next_level_xp }}</small>
                    <small v-else>{{ t('advancementWaiting') }}</small>
                  </div>
                  <template v-if="detail.advancement.authority === 'gm' && !row.entitled && row.level < 20">
                    <button v-if="detail.advancement.mode === 'milestone'" type="button" @click="grantAdvancement(row.user_id)">{{ t('advancementGrant') }}</button>
                    <span v-else class="gm-xp-award">
                      <input v-model.number="xpAwards[row.user_id]" type="number" min="1" :placeholder="String(Math.max(1, row.next_level_xp - row.xp))">
                      <button type="button" @click="awardXp(row.user_id)">{{ t('advancementXpAward') }}</button>
                    </span>
                  </template>
                </article>
              </div>
            </div>
            <GameSessionPreferences v-if="gameKey" section="actions" :game-key="gameKey" :revision="preferencesRevision" @changed="emit('refresh')" />
            <GameDefaultActions v-if="gameKey" :game-key="gameKey" @changed="preferencesRevision++; emit('refresh')" />
            <button type="button" class="df-gm-full-btn" @click="emit('game-settings')"><NIcon :component="SettingsOutline" size="14" /> {{ t('gameSettings') }}</button>
          </div>
        </details>

        <slot name="settings" />

        <details class="perc gm-perc gm-console-section df-gm-accordion">
          <summary>{{ t('saveGroup') }}</summary>
          <div class="gm-console-section-actions df-gm-save-grid">
            <button type="button" @click="emit('mode')"><NIcon :component="PeopleOutline" size="14" /> {{ t('switchToMode', { mode: detail.solo_mode ? t('multiplayer') : t('solo') }) }}</button>
            <button type="button" @click="emit('export')"><NIcon :component="DownloadOutline" size="14" /> {{ t('export') }}</button>
            <button type="button" @click="emit('restart')"><NIcon :component="RefreshOutline" size="14" /> {{ t('restart') }}</button>
            <button type="button" class="danger" @click="emit('reset')"><NIcon :component="TrashOutline" size="14" /> {{ t('reset') }}</button>
          </div>
        </details>
      </template>
    </GmWorkspace>
  </section>
</template>

<style scoped>
.df-gm-card {
  display: grid;
  gap: 10px;
  padding: 12px;
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-md);
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--df-surface-2) 78%, var(--df-surface-1)),
    color-mix(in srgb, var(--df-surface-1) 96%, var(--df-canvas))
  );
}

.df-gm-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.df-gm-card__head h4,
.df-gm-card > h4 {
  margin: 0;
  font-family: var(--df-font-title);
  font-size: 13px;
  letter-spacing: 0.04em;
  color: var(--df-accent-strong);
}

.df-gm-round-pill {
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--df-accent) 44%, transparent);
  background: color-mix(in srgb, var(--df-accent) 14%, var(--df-surface-1));
  color: var(--df-accent-strong);
  font-size: 11px;
  font-weight: 700;
}

.df-gm-hero-cta {
  grid-column: 1 / -1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  min-height: 44px;
  padding: 8px 14px;
  border-radius: var(--df-radius-md);
  border: 1px solid color-mix(in srgb, var(--df-accent-strong) 78%, #fff);
  background: linear-gradient(180deg, #e7c47a 0%, #c79a48 56%, #a67a2d 100%);
  color: #191206;
  font-family: var(--df-font-title);
  font-size: 14px;
  font-weight: 800;
  letter-spacing: 0.04em;
  cursor: pointer;
  box-shadow:
    inset 0 1px 0 rgba(255, 248, 224, 0.52),
    0 6px 18px rgba(199, 154, 72, 0.28);
  transition: transform 0.14s ease, filter 0.14s ease;
}

.df-gm-hero-cta:hover {
  filter: brightness(1.07);
  transform: translateY(-1px);
}

.df-gm-hero-cta:active {
  transform: translateY(0);
}

.df-gm-flow-subgrid {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
}

.df-gm-flow-subgrid button,
.df-gm-scene-grid button,
.df-gm-seat-actions button,
.df-gm-save-grid button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 34px;
  padding: 6px 8px;
  font-size: 12px;
}

.df-gm-btn--warn {
  border-color: color-mix(in srgb, var(--df-warning) 70%, var(--df-border));
  color: var(--df-warning);
  background: color-mix(in srgb, var(--df-warning) 14%, var(--df-surface-1));
}

.df-gm-scene-grid,
.df-gm-save-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  padding-top: 8px;
}

.df-gm-seat-actions {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
}

.df-gm-access-btn {
  grid-column: 1 / -1;
}

.df-gm-whisper-form {
  display: grid;
  gap: 7px;
}

.df-gm-whisper-input-row,
.df-gm-command-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 6px;
}

.df-gm-accordion {
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-md);
  background: color-mix(in srgb, var(--df-surface-1) 92%, transparent);
  padding: 0 11px;
}

.df-gm-accordion > summary {
  display: flex;
  align-items: center;
  min-height: 40px;
  font-family: var(--df-font-title);
  font-size: 13px;
  font-weight: 700;
  color: var(--df-text-secondary);
  cursor: pointer;
}

.df-gm-accordion[open] {
  padding-bottom: 11px;
}

.df-gm-accordion[open] > summary {
  color: var(--df-accent-strong);
  border-bottom: 1px solid var(--df-border-soft);
  margin-bottom: 8px;
}

.df-gm-settings-stack {
  display: grid;
  gap: 10px;
}

.df-gm-subhead {
  margin: 0 0 6px;
  font-size: 12px;
  color: var(--df-accent-strong);
}

.df-gm-full-btn {
  width: 100%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 36px;
}
</style>
