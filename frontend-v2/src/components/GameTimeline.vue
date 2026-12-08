<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { NIcon } from 'naive-ui'
import { CheckmarkCircleOutline, WarningOutline, InformationCircleOutline, ReaderOutline } from '@vicons/ionicons5'
import type { CheckResult, LogEntry, ManualRollTimelineEntry, PublicAction, Player, StoryRecap, CheckRevealRecord, StorySequence } from '@/api/types'
import type { DiceTag } from '@/utils/play'
import { parseAction, playerColor } from '@/utils/play'
import { api } from '@/api/client'
import { parseGMText, splitNarrationParagraphs, type LoreKeywords } from '@/utils/renderer'
import { useLocale } from '@/composables/useLocale'
import PortraitImage from '@/components/PortraitImage.vue'
import CheckRevealCard from '@/components/play/CheckRevealCard.vue'
import SceneImageBlock from '@/components/play/SceneImageBlock.vue'
import { autoCastSpeakerVoice, initializeTts, speakingKey, ttsStop, ttsSupported, ttsToggle, ttsToggleSequence, type SpeakSequenceItem } from '@/utils/tts'
import StorySequenceView from '@/features/play/story/StorySequence.vue'
import { isStorySequence } from '@/features/play/story/story'
import HonorBadgePin from '@/features/honors/HonorBadgePin.vue'
import { useHonorsDisplay } from '@/features/honors/useHonorsDisplay'

const props = defineProps<{ log: LogEntry[]; live: PublicAction[]; players: Player[]; npcs?: Array<Record<string, unknown>>; round: number; lore?: LoreKeywords; gameKey?: string; ruleId?: string; processing?: boolean; isGm?: boolean; liveNarration?: string; liveStory?: StorySequence | null; pendingChecks?: CheckResult[]; revealChecks?: CheckResult[]; currentUserId?: string; luckBusyId?: string; revealBusyIds?: string[]; manualRolls?: ManualRollTimelineEntry[]; checkReveals?: Record<string, CheckRevealRecord>; diceRevealMode?: string; decisionReadonly?: boolean }>()
const emit = defineEmits<{ refresh: []; luck: [check: CheckResult, spend: boolean]; reveal: [check: CheckResult] }>()
const { activeCredential } = useHonorsDisplay()
// The plaque belongs to whoever activated it on this installation (the host),
// so the pin rides on the owner's messages for the whole table. An empty
// owner_uid means a legacy credential that has not been backfilled yet; until
// the owner's client refreshes state, keep the per-device (viewer) behavior.
const honorOwnerUid = computed(() => activeCredential.value?.owner_uid || '')
function honorPinFor(uid?: string): boolean {
  if (honorOwnerUid.value) return uid === honorOwnerUid.value
  return Boolean(props.currentUserId && uid === props.currentUserId)
}
const clickRevealOn = computed(() => props.diceRevealMode === 'click')
function revealOf(check: CheckResult): CheckRevealRecord | null {
  const id = String(check.check_id || '')
  return (id && props.checkReveals?.[id]) || null
}
function canReveal(check: CheckResult): boolean {
  return !!props.isGm || (!!props.currentUserId && String(check.actor_uid || '') === props.currentUserId)
}

const box = ref<HTMLElement | null>(null), hasNew = ref(false), awayFromBottom = ref(false)
const swipeError = ref<{ round: number; message: string } | null>(null)
const swipeBusyRound = ref<number | null>(null)
const INITIAL_VISIBLE_ROUNDS = 20
const ROUND_BATCH_SIZE = 20
const visibleRoundCount = ref(INITIAL_VISIBLE_ROUNDS)
function name(uid: string, fallback?: string) { return fallback || props.players.find(p => p.user_id === uid)?.character_name || uid || t('characters') }
function portrait(uid: string) { return props.players.find(p => p.user_id === uid)?.character_sheet?.portrait }

interface Act { uid: string; text: string; dice: DiceTag | null }
function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' ? value as Record<string, unknown> : {}
}
function toAct(input: unknown): Act {
  const source = record(input)
  const full = String(source.text || source.action || input || '')
  const { text, dice } = parseAction(full)
  return { uid: String(source.user_id || ''), text, dice }
}
function actions(entry: LogEntry): Act[] {
  const raw = entry.player_actions || entry.actions || []
  if (Array.isArray(raw)) return raw.map(toAct).filter(action => action.uid !== 'system')
  if (raw && typeof raw === 'object') return Object.entries(raw).map(([uid, text]) => { const p = parseAction(String(text)); return { uid, text: p.text, dice: p.dice } }).filter(action => action.uid !== 'system')
  return []
}
function checks(entry: LogEntry): CheckResult[] {
  return Array.isArray(entry.check_results) ? entry.check_results : []
}
function systemChanges(entry: LogEntry): string[] {
  return Array.isArray(entry.state_changes)
    ? entry.state_changes.map(change => String(change || '').trim()).filter(Boolean)
    : []
}
function systemChangeClass(change: string): string {
  if (/待确认|未扣款|未发放|失败|可能未更新|等待|pending|failed|not granted|out of date/i.test(change)) return 'pending'
  if (/获得|完成|成功|升级|复活|gained|completed|success|revived/i.test(change)) return 'good'
  return ''
}
function sceneImageAsset(entry: LogEntry): string {
  const record = entry.scene_image
  if (!record || record.status !== 'ready') return ''
  const reference = record.reference
  return reference?.kind === 'generated' ? String(reference.asset_id || '') : ''
}
function recaps(entry: LogEntry): StoryRecap[] {
  return Array.isArray(entry.story_recaps)
    ? entry.story_recaps.filter(recap => recap && typeof recap.text === 'string' && recap.text.trim())
    : []
}
function recapRange(recap: StoryRecap): string {
  const from = Number(recap.from_round || 0)
  const to = Number(recap.to_round || from)
  if (from === 0 && to === 0) return t('storyRecapOpening')
  if (from === 0) return t('storyRecapOpeningRange', { to })
  return from === to
    ? t('storyRecapSingleRound', { round: to })
    : t('storyRecapRange', { from, to })
}
function liveAct(a: PublicAction): Act { return toAct(a) }
function canDecideLuck(check: CheckResult): boolean {
  return !!props.isGm || (!!props.currentUserId && check.actor_uid === props.currentUserId)
}
const activeChecks = computed(() => props.revealChecks?.length ? props.revealChecks : (props.pendingChecks || []))
function emitLuck(check: CheckResult, spend: boolean) { emit('luck', check, spend) }

const visibleLog = computed(() => props.log.slice(-visibleRoundCount.value))
const hiddenRoundCount = computed(() => Math.max(0, props.log.length - visibleLog.value.length))
// 条目对象在日志未变时保持引用稳定；按条目缓存 GM 解析，避免每次渲染重解析全部可见回合。
const gmParseCache = new WeakMap<object, { lore: unknown; parsed: ReturnType<typeof parseGMText> }>()
function gmOf(entry: LogEntry): ReturnType<typeof parseGMText> | null {
  if (!entry.gm_response) return null
  const hit = gmParseCache.get(entry)
  if (hit && hit.lore === props.lore) return hit.parsed
  const parsed = parseGMText(String(entry.gm_response), props.lore)
  gmParseCache.set(entry, { lore: props.lore, parsed })
  return parsed
}
const liveSignature = computed(() => (props.live || []).map(action => `${action.user_id}:${String(action.text || '')}:${action.dice_pending ? 1 : 0}`).join('|'))
function manualRollsForRound(round: number): ManualRollTimelineEntry[] {
  return (props.manualRolls || []).filter(item => Number(item.round_number || 0) === round)
}
function manualRollTitle(roll: ManualRollTimelineEntry): string {
  // 说明与公式同时展示：公式是核对投掷的权威信息，不能只留一个数字结果。
  return [roll.label || '', roll.formula || ''].filter(Boolean).join(' · ')
}
function manualRollResultText(result: ManualRollTimelineEntry['results'][string]): string {
  const total = String(result.total ?? '')
  const modifier = Number(result.modifier || 0)
  const modifierText = modifier
    ? ` ${modifier > 0 ? '+' : '-'} ${Math.abs(modifier)}`
    : ''
  const detail = result.natural != null
    ? (isEnglish.value
        ? `total ${total} (natural ${result.natural}${modifierText})`
        : `总值 ${total}（自然 ${result.natural}${modifierText}）`)
    : (isEnglish.value
        ? `total ${total}${modifier ? ` (modifier ${modifier > 0 ? '+' : ''}${modifier})` : ''}`
        : `总值 ${total}${modifier ? `（修正 ${modifier > 0 ? '+' : ''}${modifier}）` : ''}`)
  const parts = [detail]
  if (result.target != null) parts.push(isEnglish.value ? `target ${result.target}` : `目标 ${result.target}`)
  const verdict = result.verdict === 'success' ? (isEnglish.value ? 'success' : '成功')
    : result.verdict === 'failure' ? (isEnglish.value ? 'failure' : '失败')
      : result.verdict === 'winner' ? (isEnglish.value ? 'winner' : '胜者')
        : result.verdict === 'loss' ? (isEnglish.value ? 'loss' : '落败') : ''
  if (verdict) parts.push(verdict)
  return parts.join(' · ')
}
const rounds = computed(() => visibleLog.value.map((entry, index) => {
  const sw = entry.swipes || []
  const cur = Number(entry.current_swipe) || 0
  return { entry, round: Number(entry.round || props.log.length - visibleLog.value.length + index), gm: gmOf(entry), story: isStorySequence(entry.story) ? entry.story : null, swipes: sw, swipeCur: cur, swipeCount: sw.length }
}))
const standaloneManualRolls = computed(() => {
  const roundsInLog = new Set(rounds.value.map(item => item.round))
  return (props.manualRolls || []).filter(item => !roundsInLog.has(Number(item.round_number || 0)))
})
const liveParagraphs = computed(() => splitNarrationParagraphs(props.liveNarration || ''))
const recapSignature = computed(() => props.log.flatMap(entry => recaps(entry).map(recap => recap.id || recap.text)).join('|'))

// --- 到场动效（arrival motion）---
// SSE/轮询刷新按整体替换更新时间线，新内容会“啪”地凭空出现，多人时尤其突兀。
// 这里只对真实新增的内容做一次入场动效：首轮渲染静默播种（整条历史不级联），
// “再看前 N 轮”展开的是旧内容，切换 gameKey 也不算新增；动效本体在下方 scoped 样式。
const arrivalKeys = ref(new Set<string>())
const knownKeys = new Set<string>()
let arrivalSeeded = false
let suppressArrival = false
const contentKeys = computed<string[]>(() => {
  const keys: string[] = []
  for (const item of rounds.value) {
    keys.push(`round:${item.round}`, `gm:${item.round}`, `sys:${item.round}`)
    actions(item.entry).forEach((a, ai) => keys.push(`act:${item.round}:${ai}:${a.uid}`))
    checks(item.entry).forEach(check => keys.push(`check:${check.check_id || `${check.actor_uid}-${check.roll}`}`))
    manualRollsForRound(item.round).forEach(roll => keys.push(`mr:${roll.id}`))
    recaps(item.entry).forEach(recap => keys.push(`recap:${recap.id || recap.text}`))
  }
  for (const roll of standaloneManualRolls.value) keys.push(`smr:${roll.id}`)
  for (const a of props.live) keys.push(`live:${a.user_id}:${String(a.text || '')}`)
  for (const check of activeChecks.value) keys.push(`pending:${check.check_id}`)
  return keys
})
watch(contentKeys, (keys) => {
  if (!arrivalSeeded) {
    if (!keys.length) return
    arrivalSeeded = true
    for (const key of keys) knownKeys.add(key)
    arrivalKeys.value = new Set()
    return
  }
  const fresh = keys.filter(key => !knownKeys.has(key))
  for (const key of keys) knownKeys.add(key)
  arrivalKeys.value = suppressArrival ? new Set() : new Set(fresh)
  suppressArrival = false
}, { immediate: true })
function isArriving(key: string): boolean { return arrivalKeys.value.has(key) }

async function showEarlier() {
  const el = box.value
  const previousHeight = el?.scrollHeight || 0
  const previousTop = el?.scrollTop || 0
  // 展开的是更早的历史，不触发到场动效。
  suppressArrival = true
  visibleRoundCount.value = Math.min(props.log.length, visibleRoundCount.value + ROUND_BATCH_SIZE)
  await nextTick()
  if (el) el.scrollTop = previousTop + el.scrollHeight - previousHeight
}

function errorMessage(error: unknown): string { return error instanceof Error ? error.message : String(error || t('branchOperationFailed')) }
async function swipeTo(round: number, idx: number) {
  if (!props.gameKey || swipeBusyRound.value !== null) return
  swipeBusyRound.value = round
  try {
    swipeError.value = null
    await api<unknown>(`/games/${encodeURIComponent(props.gameKey)}/swipe/${round}`, { method: 'POST', body: JSON.stringify({ swipe_index: idx }) })
    emit('refresh')
  } catch (error: unknown) {
    swipeError.value = { round, message: errorMessage(error) }
  } finally {
    swipeBusyRound.value = null
  }
}
async function reroll(round: number) {
  if (!props.gameKey || swipeBusyRound.value !== null) return
  swipeBusyRound.value = round
  try {
    swipeError.value = null
    await api<unknown>(`/games/${encodeURIComponent(props.gameKey)}/swipe/${round}`, { method: 'PUT', body: '{}' })
    emit('refresh')
  } catch (error: unknown) {
    swipeError.value = { round, message: errorMessage(error) }
  } finally {
    swipeBusyRound.value = null
  }
}
const initialized = ref(false)
function isNearBottom() {
  const el = box.value
  if (!el) return true
  return el.scrollHeight - el.scrollTop - el.clientHeight <= 72
}
function updateScrollState() {
  const near = isNearBottom()
  awayFromBottom.value = !near
  if (near) hasNew.value = false
}
function latest(behavior: ScrollBehavior = 'smooth') {
  const el = box.value
  if (!el) return
  if (behavior === 'auto') el.scrollTop = el.scrollHeight
  else el.scrollTo({ top: el.scrollHeight, behavior })
  hasNew.value = false
  awayFromBottom.value = false
}
function onScroll() { updateScrollState() }
const lastAutoSpoken = ref('')
const speakerVoiceCache = new Map<string, string>()
watch(() => props.gameKey, (next, previous) => {
  visibleRoundCount.value = INITIAL_VISIBLE_ROUNDS
  initialized.value = false
  hasNew.value = false
  awayFromBottom.value = false
  speakerVoiceCache.clear()
  lastAutoSpoken.value = ''
  // 只有真正切换 gameKey 才重置到场动效状态；immediate 的首次运行不吞掉首轮播种。
  if (previous !== undefined && next !== previous) {
    arrivalSeeded = false
    knownKeys.clear()
    arrivalKeys.value = new Set()
  }
  void initializeTts()
}, { immediate: true })
watch(() => [props.gameKey, props.log.length, liveSignature.value, props.processing, props.liveNarration, recapSignature.value], async (_next, prev) => {
  const wasNearBottom = isNearBottom()
  const streamingDelta = Boolean(props.liveNarration && prev && props.liveNarration !== prev[4])
  await nextTick()
  if (!initialized.value) {
    latest('auto')
    initialized.value = true
  } else if (wasNearBottom) {
    latest(streamingDelta ? 'auto' : 'smooth')
  } else {
    hasNew.value = true
    updateScrollState()
  }
}, { immediate: true })

// --- 本地朗读（文字转语音） ---
const { t, isEnglish } = useLocale()
const ttsVoiceLang = computed(() => (isEnglish.value ? 'en-US' : 'zh-CN'))
const autoSpeakKey = 'trpg_auto_speak_gm'
function autoSpeakEnabled(): boolean {
  try { return localStorage.getItem(autoSpeakKey) === '1' } catch { return false }
}
// 新 GM 叙事到达时若开启自动朗读，则朗读该段。仅在有新内容且用户开启时触发。
const latestGmSignature = computed(() => {
  const newest = rounds.value[rounds.value.length - 1]
  if (!newest) return ''
  if (newest.story?.segments.length) return `${newest.round}:story:${newest.story.segments.map(s => s.text).join('|')}`
  return newest.gm ? `${newest.round}:${newest.gm.paragraphs.join(' ')}` : ''
})
watch(latestGmSignature, async (sig) => {
  await initializeTts()
  if (!autoSpeakEnabled() || !ttsSupported() || !sig) return
  if (sig === lastAutoSpoken.value) return
  lastAutoSpoken.value = sig
  const newest = rounds.value[rounds.value.length - 1]
  if (!newest || (!newest.gm && !newest.story?.segments.length)) return
  toggleRoundSpeech(newest)
})

function playerVoice(uid: string): string | undefined {
  const sheet = props.players.find(p => p.user_id === uid)?.character_sheet as Record<string, unknown> | undefined
  const voice = String(sheet?.voice_profile || '').trim()
  return voice || undefined
}

function resolveSegmentVoice(segment: StorySequence['segments'][number]): string | undefined {
  if (segment.kind === 'narration') return undefined
  const speakerId = String(segment.speaker_id || '').trim()
  const speakerName = String(segment.speaker_name || '').trim()
  // 1) Check player characters first.
  const matchedPlayer = props.players.find(p => (
    (speakerId && (p.user_id === speakerId || `player:${p.user_id}` === speakerId))
    || (speakerName && p.character_name === speakerName)
  ))
  if (matchedPlayer) {
    const pv = playerVoice(matchedPlayer.user_id)
    if (pv) return pv
  }
  // 2) Check NPC explicit voice bindings.
  const npcs = props.npcs || []
  const npcIdBare = speakerId.startsWith('npc:') ? speakerId.slice(4) : speakerId
  const matchedNpc = npcs.find(npc => {
    const id = String(npc.id || npc.npc_id || '').trim()
    const npcName = String(npc.character_name || npc.name || '').trim()
    return (npcIdBare && id === npcIdBare) || (speakerName && npcName === speakerName)
  })
  const explicitNpcVoice = String(matchedNpc?.voice_profile || '').trim()
  if (explicitNpcVoice) return explicitNpcVoice
  // 3) Deterministic auto-casting for uncast dialogue NPCs with scene collision avoidance.
  const cacheKey = (speakerId || speakerName).toLowerCase()
  if (!cacheKey) return undefined
  const existing = speakerVoiceCache.get(cacheKey)
  if (existing) return existing
  const desc = [
    matchedNpc?.description, matchedNpc?.gender, matchedNpc?.title, matchedNpc?.role,
  ].filter(Boolean).join(' ')
  const cast = autoCastSpeakerVoice(speakerName || speakerId, desc, speakerVoiceCache.values())
  speakerVoiceCache.set(cacheKey, cast)
  return cast
}

function toggleRoundSpeech(item: { round: number; story?: StorySequence | null; gm?: { paragraphs: string[] } | null }) {
  const key = `gm:${item.round}`
  if (item.story && item.story.segments.length) {
    const sequence: SpeakSequenceItem[] = item.story.segments
      .filter(seg => String(seg.text || '').trim())
      .map(seg => ({
        text: seg.text,
        role: 'gm',
        voice: resolveSegmentVoice(seg),
      }))
    ttsToggleSequence(sequence, key, { lang: ttsVoiceLang.value, gameKey: props.gameKey, role: 'gm' })
    return
  }
  ttsToggle(item.gm?.paragraphs.join(' ') || '', key, { lang: ttsVoiceLang.value, gameKey: props.gameKey, role: 'gm' })
}

onBeforeUnmount(() => { ttsStop() })
</script>

<template>
  <div class="timeline-wrap">
    <div ref="box" class="timeline" data-testid="timeline" @scroll.passive="onScroll">
      <div v-if="hiddenRoundCount" class="timeline-history-gate">
        <button type="button" class="ghost" @click="showEarlier">{{ t('showEarlierRounds', { count: Math.min(ROUND_BATCH_SIZE, hiddenRoundCount) }) }}</button>
        <span>{{ t('earlierRoundsHidden', { count: hiddenRoundCount }) }}</span>
      </div>
      <template v-for="item in rounds" :key="item.round">
        <div class="round-divider" :class="{ 'timeline-arriving': isArriving(`round:${item.round}`) }" v-if="item.round">{{ t('roundDivider', { round: item.round }) }}</div>
        <div v-for="(a, ai) in actions(item.entry)" :key="`${item.round}-${ai}-${a.uid}`" class="message player message-with-avatar" :class="{ 'timeline-arriving': isArriving(`act:${item.round}:${ai}:${a.uid}`) }" :style="{ '--speaker-color': playerColor(a.uid) }">
          <PortraitImage :portrait="portrait(a.uid)" :rule-id="ruleId" :seed="a.uid" :name="name(a.uid)" :size="48" />
          <div class="message-copy">
            <strong class="message-speaker"><span class="message-speaker-name">{{ name(a.uid) }}</span><HonorBadgePin v-if="honorPinFor(a.uid)" :size="16" :instance-id="`msg-${item.round}`" /><button
              v-if="ttsSupported()"
              type="button"
              class="tts-button"
              :class="{ active: speakingKey === 'act:' + a.uid + a.text }"
              :title="speakingKey === 'act:' + a.uid + a.text ? t('ttsStop') : t('ttsSpeak')"
              @click="ttsToggle(a.text, 'act:' + a.uid + a.text, { lang: ttsVoiceLang, gameKey, role: 'player', voice: playerVoice(a.uid) })"
            >{{ speakingKey === 'act:' + a.uid + a.text ? '⏸' : '🔊' }}</button></strong>
            <p>{{ a.text }}</p>
            <span v-if="a.dice" class="dice-tag">🎲 {{ a.dice.system }}={{ a.dice.value }}</span>
          </div>
        </div>
        <CheckRevealCard
          v-for="check in checks(item.entry)"
          :key="check.check_id || `${check.actor_uid}-${check.roll}`"
          :class="{ 'timeline-arriving': isArriving(`check:${check.check_id || `${check.actor_uid}-${check.roll}`}`) }"
          :check="check"
          :busy="revealBusyIds?.includes(String(check.check_id || ''))"
          :click-mode="clickRevealOn"
          :reveal="revealOf(check)"
          :can-reveal="canReveal(check)"
          :revealer-name="revealOf(check) ? name(revealOf(check)!.by) : ''"
          @reveal="check => emit('reveal', check)"
        />
        <div v-if="item.gm || item.story" class="message gm message-with-avatar" :class="{ 'timeline-arriving': isArriving(`gm:${item.round}`) }">
          <span class="narrator-avatar" aria-hidden="true">GM</span>
          <div class="message-copy">
          <strong>{{ t('gmRound', { round: item.round }) }}<button
            v-if="ttsSupported()"
            type="button"
            class="tts-button"
            :class="{ active: speakingKey === 'gm:' + item.round }"
            :title="speakingKey === 'gm:' + item.round ? t('ttsStop') : t('ttsSpeakGm')"
            @click="toggleRoundSpeech(item)"
          >{{ speakingKey === 'gm:' + item.round ? '⏸' : '🔊' }}</button></strong>
          <StorySequenceView v-if="item.story" :story="item.story" :lore="lore" :rule-id="ruleId" :game-key="gameKey" :round="item.round" :tts-language="ttsVoiceLang" :resolve-voice="resolveSegmentVoice" />
          <template v-else-if="item.gm">
            <p v-for="(p, i) in item.gm?.paragraphs" :key="'p' + i" class="chat-gm" v-html="p"></p>
          </template>
          <SceneImageBlock
            v-if="sceneImageAsset(item.entry)"
            :asset-id="sceneImageAsset(item.entry)"
            :game-key="gameKey"
            :alt="item.entry.scene_image?.prompt || ''"
          />
          <div v-if="item.gm?.states.length" class="state-card-list">
            <div v-for="(s, i) in item.gm?.states" :key="'s' + i" class="state-card" :class="s.cls">
              <span class="state-card-title">
                <NIcon v-if="s.cls === 'good'" :component="CheckmarkCircleOutline" size="14" />
                <NIcon v-else-if="s.cls === 'warn'" :component="WarningOutline" size="14" />
                <NIcon v-else :component="InformationCircleOutline" size="14" />
                {{ s.title }}
              </span>
              <div class="state-card-body" v-html="s.body"></div>
            </div>
          </div>
          <div v-if="item.gm?.tags.length" class="tag-line">
            <span v-for="(t, i) in item.gm?.tags" :key="'t' + i" class="tag-badge" :class="t.cls">{{ t.text }}</span>
          </div>
          <div v-if="item.swipeCount > 1 && isGm" class="swipe-bar">
            <div class="swipe-group">
            <button @click="swipeTo(item.round, item.swipeCur - 1)" :disabled="swipeBusyRound !== null || item.swipeCur <= 0">←</button>
            <span>{{ item.swipeCur + 1 }}/{{ item.swipeCount }}</span>
            <button @click="swipeTo(item.round, item.swipeCur + 1)" :disabled="swipeBusyRound !== null || item.swipeCur >= item.swipeCount - 1">→</button>
            </div>
            <button v-if="item.swipeCount < 5" class="ghost" :disabled="swipeBusyRound !== null" @click="reroll(item.round)">{{ swipeBusyRound === item.round ? t('generatingEllipsis') : t('regenerate') }}</button>
          </div>
          <p v-if="swipeError && swipeError.round === item.round && isGm" class="muted">{{ swipeError.message }}</p>
          </div>
        </div>
        <div v-if="systemChanges(item.entry).length" class="state-card-list system-change-list" :class="{ 'timeline-arriving': isArriving(`sys:${item.round}`) }">
          <div v-for="(change, i) in systemChanges(item.entry)" :key="'change' + i" class="state-card" :class="systemChangeClass(change)">
            <span class="state-card-title">
              <NIcon :component="InformationCircleOutline" size="14" />
              {{ t('systemRecords') }}
            </span>
            <div class="state-card-body">{{ change }}</div>
          </div>
        </div>
        <div v-for="roll in manualRollsForRound(item.round)" :key="`manual-roll-${roll.id}`" class="state-card-list manual-roll-timeline-list" :class="{ 'timeline-arriving': isArriving(`mr:${roll.id}`) }">
          <div class="state-card good manual-roll-timeline-card">
            <span class="state-card-title"><NIcon :component="CheckmarkCircleOutline" size="14" />{{ t('manualRollTimeline') }} · {{ manualRollTitle(roll) }}</span>
            <div class="state-card-body manual-roll-totals">
              <span v-if="!Object.keys(roll.results || {}).length" class="manual-roll-result">{{ isEnglish ? 'Awaiting rolls' : '待投掷' }}</span>
              <span v-for="(result, uid) in roll.results" :key="uid" class="manual-roll-result">{{ roll.target_names[uid] || uid }}：{{ manualRollResultText(result) }}</span>
            </div>
          </div>
        </div>
        <div v-for="recap in recaps(item.entry)" :key="recap.id || recap.text" class="message story-recap message-with-avatar" :class="{ 'timeline-arriving': isArriving(`recap:${recap.id || recap.text}`) }" data-testid="story-recap-card">
          <span class="recap-avatar" aria-hidden="true"><NIcon :component="ReaderOutline" size="19" /></span>
          <div class="message-copy">
            <strong>{{ t('storyRecapTitle') }} <small>{{ recapRange(recap) }}</small></strong>
            <p class="story-recap-text">{{ recap.text }}</p>
          </div>
        </div>
      </template>
      <div v-for="roll in standaloneManualRolls" :key="`manual-roll-standalone-${roll.id}`" class="state-card-list manual-roll-timeline-list" :class="{ 'timeline-arriving': isArriving(`smr:${roll.id}`) }">
        <div class="state-card good manual-roll-timeline-card">
          <span class="state-card-title"><NIcon :component="CheckmarkCircleOutline" size="14" />{{ t('manualRollTimeline') }} · {{ manualRollTitle(roll) }}</span>
          <div class="state-card-body manual-roll-totals">
            <span v-if="!Object.keys(roll.results || {}).length" class="manual-roll-result">{{ isEnglish ? 'Awaiting rolls' : '待投掷' }}</span>
            <span v-for="(result, uid) in roll.results" :key="uid" class="manual-roll-result">{{ roll.target_names[uid] || uid }}：{{ manualRollResultText(result) }}</span>
          </div>
        </div>
      </div>
      <div v-for="a in live" :key="a.user_id" class="message player live message-with-avatar" :class="{ 'timeline-arriving': isArriving(`live:${a.user_id}:${String(a.text || '')}`) }" :style="{ '--speaker-color': playerColor(a.user_id) }">
        <PortraitImage :portrait="portrait(a.user_id)" :rule-id="ruleId" :seed="a.user_id" :name="name(a.user_id, a.character_name)" :size="48" />
        <div class="message-copy">
          <strong class="message-speaker"><span class="message-speaker-name">{{ name(a.user_id, a.character_name) }}</span><HonorBadgePin v-if="honorPinFor(a.user_id)" :size="16" instance-id="live" /><span class="message-speaker-meta">{{ ` · ${t('published')} · ${a.revision_count || 1}/3` }}</span></strong>
          <p>{{ liveAct(a).text }}</p>
          <span v-if="liveAct(a).dice" class="dice-tag">🎲 {{ liveAct(a).dice?.system }}={{ liveAct(a).dice?.value }}</span>
        </div>
      </div>
      <CheckRevealCard
        v-for="check in activeChecks"
        :key="`pending-${check.check_id}`"
        :class="{ 'timeline-arriving': isArriving(`pending:${check.check_id}`) }"
        :game-key="gameKey"
        :actor-id="currentUserId"
        :is-gm="isGm"
        :readonly="decisionReadonly"
        @refresh="emit('refresh')"
        :check="check"
        animate
        :can-decide-luck="check.luck_decision === 'pending' && canDecideLuck(check)"
        :busy="!!luckBusyId || revealBusyIds?.includes(String(check.check_id || ''))"
        :click-mode="clickRevealOn"
        :reveal="revealOf(check)"
        :can-reveal="canReveal(check)"
        :revealer-name="revealOf(check) ? name(revealOf(check)!.by) : ''"
        @luck="emitLuck"
        @reveal="check => emit('reveal', check)"
      />
      <div v-if="processing" class="message gm thinking-message message-with-avatar" aria-live="polite">
        <span class="narrator-avatar" aria-hidden="true">GM</span>
        <div class="message-copy">
          <strong>{{ t('thinkingMessage') }}<span v-if="!liveNarration" class="thinking-dots"><i></i><i></i><i></i></span></strong>
          <StorySequenceView v-if="liveStory" :story="liveStory" :lore="lore" :rule-id="ruleId" :game-key="gameKey" :round="round" :tts-language="ttsVoiceLang" />
          <p v-else v-for="(paragraph, index) in liveParagraphs" :key="index" class="chat-gm live-narration" :class="{ 'live-narration-active': index === liveParagraphs.length - 1 }">{{ paragraph }}</p>
        </div>
      </div>
      <div v-if="!log.length && !live.length && !processing" class="timeline-empty"><strong>{{ t('adventureNotStarted') }}</strong><span>{{ t('firstActionHint') }}</span></div>
    </div>
    <button
      v-if="awayFromBottom || hasNew"
      class="new-message"
      :class="{ unread: hasNew }"
      type="button"
      :aria-label="t('scrollLatest')"
      @click="latest()"
    >{{ hasNew ? t('newMessages') : t('backToBottom') }} ↓</button>
  </div>
</template>

<style scoped>
/* 新到内容的一次性入场：升起 + 淡入。只作用于“到场”那一刻（元素挂载），
   历史渲染与 reduced-motion 用户保持静默。 */
.timeline-arriving{animation:timeline-arrive .26s cubic-bezier(.2,.75,.25,1) both}
@keyframes timeline-arrive{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:translateY(0)}}
@media(prefers-reduced-motion:reduce){.timeline-arriving{animation:none}}
</style>
