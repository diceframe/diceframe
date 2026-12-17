<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ArrowDown, BookmarkPlus, ChevronDown, ChevronLeft, ChevronRight, Copy, Dices, FastForward, Pencil, Pin, RotateCcw, Sparkles, Volume2, VolumeX } from 'lucide-vue-next'
import PortraitImage from '@/components/PortraitImage.vue'
import type { CharacterPortrait, CheckResult, LogEntry, PlayerSeat } from '@/api/types'
import { copyToClipboard } from '@/lib/browser'
import { renderMarkdown } from '@/lib/markdown'
import { stripNarrativeTags } from '@/lib/ruleDisplay'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  log: LogEntry[]
  players?: PlayerSeat[]
  ruleId?: string
  submittedActions?: Array<{ user_id: string; character_name?: string; text: string; revision_count?: number }>
  gmTitle: string
  compact?: boolean
  busy?: boolean
  speakingKey?: string
  diceRevealMode?: string
  checkReveals?: Record<string, unknown>
  liveNarration?: string
  roundImages?: Record<number, string[]>
}>()

const emit = defineEmits<{
  reroll: [round: number, guidance?: string, tempOffset?: number]
  'select-swipe': [round: number, swipeIndex: number]
  continue: [round: number]
  edit: [round: number, text: string]
  pin: [content: string, round: number]
  fact: [content: string, round: number]
  speak: [key: string, text: string]
  'reveal-check': [checkId: string]
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const scroller = ref<HTMLElement | null>(null)
const showBackToBottom = ref(false)
const visibleCount = ref(20)
const guidedRound = ref<number | null>(null)
const guidanceText = ref('')
const tempOffset = ref(0)
const editingRound = ref<number | null>(null)
const editingText = ref('')
const expandedCheck = ref<Record<string, boolean>>({})
let capturedSelection = ''

const guidedPresets = computed(() => [
  t('guidedPresetTense'),
  t('guidedPresetDialogue'),
  t('guidedPresetConcise'),
  t('guidedPresetSensory'),
])

function isCheckUnrevealed(chk: CheckResult): boolean {
  if (props.diceRevealMode !== 'click' || !chk.check_id) return false
  if ((chk as unknown as Record<string, unknown>).revealed === false) return true
  if (props.checkReveals && chk.check_id in props.checkReveals) return !props.checkReveals[chk.check_id]
  return !props.checkReveals?.[chk.check_id]
}

const hiddenCount = computed(() => Math.max(0, props.log.length - visibleCount.value))
const visibleLog = computed(() => (hiddenCount.value > 0 ? props.log.slice(-visibleCount.value) : props.log))

function roundNum(entry: LogEntry, idx: number): number {
  return Number(entry.round ?? (hiddenCount.value + idx + 1))
}

function isNoiseSystemAction(speaker: string, text: string): boolean {
  const sp = speaker.trim().toLowerCase()
  const tx = text.trim()
  return (sp === 'system' || sp === '__system__') && (tx === '游戏开始' || tx.toLowerCase() === 'game start' || tx === 'start')
}

function matchPlayer(rawKey: string): PlayerSeat | undefined {
  const k = rawKey.trim()
  if (!k) return undefined
  return (props.players || []).find(p => p.user_id === k || p.character_name === k || p.name === k)
}

function resolveSpeakerLabel(rawSpeaker: string): string {
  const trimmed = rawSpeaker.trim()
  if (!trimmed) return t('player')
  const matched = matchPlayer(trimmed)
  return String(matched?.character_name || matched?.name || trimmed)
}

function portraitOf(rawKey: string): CharacterPortrait | null {
  return matchPlayer(rawKey)?.character_sheet?.portrait || null
}

function normalizedActions(entry: LogEntry): Array<{ uid: string; speaker: string; text: string }> {
  const raw = entry.player_actions ?? entry.actions
  if (!raw) return []
  if (typeof raw === 'string') return raw.trim() ? [{ uid: '', speaker: t('player'), text: raw }] : []
  if (Array.isArray(raw)) {
    return raw
      .map((item) => {
        if (typeof item === 'string') return { uid: '', speaker: t('player'), text: item }
        const obj = item as Record<string, unknown>
        const uid = String(obj.user_id || obj.speaker || obj.character_name || '')
        return { uid, speaker: resolveSpeakerLabel(String(obj.character_name || obj.speaker || obj.user_id || t('player'))), text: String(obj.text || obj.action || obj.content || '') }
      })
      .filter(a => a.text.trim() && !isNoiseSystemAction(a.speaker, a.text))
  }
  if (typeof raw === 'object') {
    return Object.entries(raw as Record<string, unknown>)
      .map(([k, v]) => {
        if (typeof v === 'string') return { uid: k, speaker: resolveSpeakerLabel(k), text: v }
        const obj = (v || {}) as Record<string, unknown>
        return { uid: String(obj.user_id || k), speaker: resolveSpeakerLabel(String(obj.character_name || obj.speaker || k)), text: String(obj.text || obj.action || obj.content || '') }
      })
      .filter(a => a.text.trim() && !isNoiseSystemAction(a.speaker, a.text))
  }
  return []
}

function rawGmTextOf(entry: LogEntry): string {
  const swipes = entry.swipes || []
  const idx = Number(entry.current_swipe ?? 0)
  if (swipes.length && swipes[idx]) {
    const sw = swipes[idx]
    if (typeof sw === 'string') return sw
    if (sw && typeof sw === 'object') return String(sw.gm_response || sw.text || entry.gm_response || '')
  }
  return String(entry.gm_response || '')
}

function gmTextOf(entry: LogEntry): string {
  return stripNarrativeTags(rawGmTextOf(entry))
}

function swipeCount(entry: LogEntry): number {
  return Array.isArray(entry.swipes) ? entry.swipes.length : 0
}

function swipeIndex(entry: LogEntry): number {
  return Number(entry.current_swipe ?? 0)
}

function loadEarlier() {
  const el = scroller.value
  const prevHeight = el?.scrollHeight || 0
  const prevTop = el?.scrollTop || 0
  visibleCount.value += 20
  void nextTick(() => {
    if (el) el.scrollTop = prevTop + (el.scrollHeight - prevHeight)
  })
}

function onScroll() {
  const el = scroller.value
  if (!el) return
  showBackToBottom.value = el.scrollHeight - el.scrollTop - el.clientHeight > 140
}

function scrollToBottom(smooth = true) {
  const el = scroller.value
  if (!el) return
  el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
}

function scrollToRound(round: number) {
  const idx = props.log.findIndex((e, i) => Number(e.round ?? i + 1) === round)
  if (idx >= 0 && idx < hiddenCount.value) {
    visibleCount.value = props.log.length - idx + 2
  }
  void nextTick(() => {
    const node = scroller.value?.querySelector(`[data-round="${round}"]`)
    if (node) node.scrollIntoView({ behavior: 'smooth', block: 'center' })
  })
}

defineExpose({ scrollToRound, scrollToBottom })

function captureWindowSelection() {
  try {
    capturedSelection = String(window.getSelection()?.toString() || '').trim()
  } catch {
    capturedSelection = ''
  }
}

function pinPassage(fullText: string, round: number) {
  const chosen = capturedSelection ? capturedSelection.slice(0, 1200) : fullText.slice(0, 320)
  capturedSelection = ''
  emit('pin', chosen, round)
}

function factPassage(fullText: string, round: number) {
  const chosen = capturedSelection ? capturedSelection.slice(0, 400) : fullText.slice(0, 260)
  capturedSelection = ''
  emit('fact', chosen, round)
}

async function copyText(text: string) {
  if (await copyToClipboard(text)) toast.success(t('copied'))
}

function submitGuidedReroll(round: number) {
  emit('reroll', round, guidanceText.value.trim(), Number(tempOffset.value) || 0)
  guidedRound.value = null
  guidanceText.value = ''
  tempOffset.value = 0
}

function startEdit(round: number, text: string) {
  if (editingRound.value === round) {
    editingRound.value = null
    return
  }
  editingRound.value = round
  editingText.value = text
}

function saveEdit(round: number) {
  const next = editingText.value.trim()
  if (!next) return
  emit('edit', round, next)
  editingRound.value = null
}

function checkToneClass(c: CheckResult): string {
  const code = String(c.verdict_code || '').toLowerCase()
  if (c.is_critical || code.includes('critical_success')) return 'border-[var(--success)]/60 bg-[var(--success-soft)] text-[var(--success)]'
  if (c.is_fumble || code.includes('fumble') || code.includes('critical_failure')) return 'border-[var(--danger)]/60 bg-[var(--danger-soft)] text-[var(--danger)]'
  if (code.includes('success')) return 'border-[var(--success)]/35 bg-[var(--success-soft)] text-[var(--text-primary)]'
  if (code.includes('fail')) return 'border-[var(--warning)]/40 bg-[var(--warning-soft)] text-[var(--text-primary)]'
  return 'border-[var(--accent-border)]/60 bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'
}

watch(() => props.log.length, async () => {
  await nextTick()
  if (!showBackToBottom.value) scrollToBottom(false)
})
</script>

<template>
  <div class="relative flex-1 min-h-0 flex flex-col">
    <div
      ref="scroller"
      class="flex-1 min-h-0 overflow-y-auto px-4 md:px-7 py-6 space-y-6"
      @scroll="onScroll"
    >
      <!-- Load Earlier Rounds Pagination -->
      <div v-if="hiddenCount > 0" class="flex justify-center">
        <button
          type="button"
          class="h-8 px-4 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-xs font-medium text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] cursor-pointer"
          @click="loadEarlier"
        >
          + {{ hiddenCount }}
        </button>
      </div>

      <div
        v-if="!visibleLog.length && !(submittedActions?.length)"
        class="h-full min-h-[280px] flex flex-col items-center justify-center text-center gap-2.5 text-[var(--text-muted)]"
      >
        <p class="df-display text-lg font-bold text-[var(--text-primary)]">{{ t('storyBeginsHere') }}</p>
        <p class="text-xs max-w-sm">{{ t('actionInputPlaceholder') }}</p>
      </div>

      <!-- Round-by-Round Real Backend Log Projection -->
      <section
        v-for="(entry, idx) in visibleLog"
        :key="roundNum(entry, idx)"
        :data-round="roundNum(entry, idx)"
        class="mx-auto w-full space-y-3.5"
        :class="compact ? 'max-w-full' : 'max-w-[820px]'"
      >
        <!-- Subtle Round Divider -->
        <div class="flex items-center gap-3 text-[11px] font-mono text-[var(--text-muted)]">
          <div class="h-px flex-1 bg-[var(--border-subtle)]/70" />
          <span>{{ t('roundLabel', { round: roundNum(entry, idx) }) }}</span>
          <div class="h-px flex-1 bg-[var(--border-subtle)]/70" />
        </div>

        <!-- Player Actions in This Round -->
        <div v-for="(act, aIdx) in normalizedActions(entry)" :key="aIdx" class="rounded-2xl border border-[var(--accent-border)]/45 bg-[var(--bg-surface-2)]/80 backdrop-blur-md px-4 py-3.5 shadow-sm flex items-start gap-3">
          <PortraitImage :portrait="portraitOf(act.uid || act.speaker)" :rule-id="ruleId" :seed="act.uid || act.speaker" :name="act.speaker" :size="40" class="mt-0.5 ring-1 ring-[var(--accent-border)]/60" />
          <div class="min-w-0 flex-1 space-y-1">
            <div class="flex items-center justify-between gap-2 text-[11.5px] text-[var(--text-muted)]">
              <strong class="text-[var(--accent-strong)] font-semibold truncate">{{ act.speaker }}</strong>
              <span class="font-mono shrink-0">{{ t('roundLabel', { round: roundNum(entry, idx) }) }}</span>
            </div>
            <p class="text-[14px] text-[var(--text-primary)] whitespace-pre-wrap leading-relaxed">{{ act.text }}</p>
          </div>
        </div>

        <!-- Check Results with Expandable Math Breakdown -->
        <div v-if="entry.check_results?.length" class="space-y-2">
          <div
            v-for="(chk, cIdx) in entry.check_results"
            :key="chk.check_id || cIdx"
            class="rounded-xl border px-3.5 py-2.5 text-xs space-y-1.5"
            :class="checkToneClass(chk)"
          >
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="inline-flex items-center gap-2 min-w-0">
                <Dices class="h-3.5 w-3.5 text-[var(--accent-strong)] shrink-0" />
                <strong class="font-semibold truncate">{{ chk.actor_name ? `${chk.actor_name} · ` : '' }}{{ chk.label || chk.skill || chk.attribute || chk.dice || 'Check' }}</strong>
                <span v-if="chk.advantage_mode && chk.advantage_mode !== 'normal'" class="px-1.5 py-0.5 rounded bg-black/25 text-[10.5px] font-mono uppercase">{{ chk.advantage_mode }}</span>
              </div>
              <div class="inline-flex items-center gap-2 font-mono">
                <button
                  v-if="isCheckUnrevealed(chk)"
                  type="button"
                  class="h-6 px-2.5 rounded-full border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[11px] font-sans font-semibold text-[var(--accent-strong)] cursor-pointer hover:brightness-110"
                  @click="emit('reveal-check', String(chk.check_id))"
                >
                  {{ t('clickToRevealRoll') }}
                </button>
                <template v-else>
                  <span v-if="chk.total !== undefined" class="text-[14px] font-bold text-[var(--accent-strong)]">{{ chk.total }}</span>
                  <span v-else-if="chk.roll !== undefined" class="text-[14px] font-bold text-[var(--accent-strong)]">{{ chk.roll }}</span>
                  <span v-if="chk.dc !== undefined" class="text-[11px] opacity-80">/ DC {{ chk.dc }}</span>
                  <span v-else-if="chk.threshold !== undefined" class="text-[11px] opacity-80">/ {{ chk.threshold }}</span>
                  <span v-if="chk.verdict" class="px-2 py-0.5 rounded-full bg-black/20 font-sans font-semibold text-[11px]">{{ chk.verdict }}</span>
                </template>
                <button
                  type="button"
                  class="h-6 w-6 rounded grid place-items-center hover:bg-white/10 cursor-pointer"
                  @click="expandedCheck[`${roundNum(entry, idx)}-${cIdx}`] = !expandedCheck[`${roundNum(entry, idx)}-${cIdx}`]"
                >
                  <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="expandedCheck[`${roundNum(entry, idx)}-${cIdx}`] ? 'rotate-180' : ''" />
                </button>
              </div>
            </div>

            <div v-if="expandedCheck[`${roundNum(entry, idx)}-${cIdx}`]" class="pt-1.5 border-t border-[var(--border-subtle)] text-[11px] space-y-1 opacity-90 font-mono">
              <div v-if="chk.rolls?.length">Rolls: [{{ chk.rolls.join(', ') }}] <span v-if="chk.modifier"> {{ chk.modifier >= 0 ? `+${chk.modifier}` : chk.modifier }}</span></div>
              <div v-if="chk.percentile_dice">d100: [{{ chk.percentile_dice.candidates.join(', ') }}] → {{ chk.percentile_dice.candidates[chk.percentile_dice.taken_index] }}</div>
              <div v-if="chk.modifier_breakdown">{{ chk.modifier_breakdown }}</div>
              <div v-if="chk.dc_reason" class="font-sans">DC: {{ chk.dc_reason }}</div>
              <div v-if="chk.advantage_reason" class="font-sans">{{ chk.advantage_reason }}</div>
            </div>
          </div>
        </div>

        <!-- Ornate GM Narrative Passage -->
        <article
          v-if="gmTextOf(entry) || entry.story?.segments?.length"
          class="group relative rounded-2xl border border-[var(--border-subtle)] bg-[var(--glass-bg)] backdrop-blur-md px-5 md:px-6 py-4.5 transition-colors hover:border-[var(--accent-border)]/70 space-y-3 shadow-sm"
        >
          <span class="pointer-events-none absolute left-0 top-4 bottom-4 w-[2.5px] rounded-r-full bg-gradient-to-b from-transparent via-[var(--accent-strong)]/80 to-transparent" />

          <header class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[var(--border-subtle)]/70">
            <div class="flex items-center gap-2.5 shrink-0 whitespace-nowrap">
              <span class="df-medallion h-8 w-8 rounded-full grid place-items-center text-[11px] font-bold tracking-tight shrink-0">{{ gmTitle.slice(0, 2) }}</span>
              <div class="flex items-center gap-2">
                <span class="text-xs font-bold text-[var(--accent-strong)]">{{ gmTitle }}</span>
                <span class="text-[11.5px] text-[var(--text-muted)] font-mono whitespace-nowrap">{{ t('roundLabel', { round: roundNum(entry, idx) }) }}</span>
              </div>
            </div>

            <!-- Responsive Wrapping Action Strip (zero overflow on mobile or split board) -->
            <div class="flex flex-wrap items-center justify-end gap-0.5 opacity-85 group-hover:opacity-100 transition-opacity">
              <button
                type="button"
                class="h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--accent-strong)] hover:bg-[var(--bg-hover)] cursor-pointer"
                :title="speakingKey === `r-${roundNum(entry, idx)}` ? t('stopSpeaking') : t('speakPassage')"
                @click="emit('speak', `r-${roundNum(entry, idx)}`, gmTextOf(entry))"
              >
                <VolumeX v-if="speakingKey === `r-${roundNum(entry, idx)}`" class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                <Volume2 v-else class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                class="h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer"
                :title="t('copy')"
                @click="copyText(gmTextOf(entry))"
              >
                <Copy class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                :disabled="busy"
                class="h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer"
                :title="t('reroll')"
                @click="emit('reroll', roundNum(entry, idx))"
              >
                <RotateCcw class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                :disabled="busy"
                class="h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer"
                :title="t('guidedReroll')"
                @click="guidedRound = guidedRound === roundNum(entry, idx) ? null : roundNum(entry, idx)"
              >
                <Sparkles class="h-3.5 w-3.5" />
              </button>
              <button
                v-if="idx === visibleLog.length - 1"
                type="button"
                :disabled="busy"
                class="h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer"
                :title="t('continueStory')"
                @click="emit('continue', roundNum(entry, idx))"
              >
                <FastForward class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                :disabled="busy"
                class="h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)] cursor-pointer"
                :title="t('editNarration')"
                @click="startEdit(roundNum(entry, idx), gmTextOf(entry))"
              >
                <Pencil class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                class="h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--accent-strong)] hover:bg-[var(--bg-hover)] cursor-pointer"
                :title="t('pinToMemory')"
                @mousedown="captureWindowSelection"
                @click="pinPassage(gmTextOf(entry), roundNum(entry, idx))"
              >
                <Pin class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                class="h-7 w-7 rounded-md grid place-items-center text-[var(--text-muted)] hover:text-[var(--info)] hover:bg-[var(--bg-hover)] cursor-pointer"
                :title="t('recordFact')"
                @mousedown="captureWindowSelection"
                @click="factPassage(gmTextOf(entry), roundNum(entry, idx))"
              >
                <BookmarkPlus class="h-3.5 w-3.5" />
              </button>
            </div>
          </header>

          <!-- Guided Reroll with Quick Chips & Temp Slider -->
          <div
            v-if="guidedRound === roundNum(entry, idx)"
            class="rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)] p-3 space-y-2.5"
          >
            <div class="flex flex-wrap gap-1.5">
              <button
                v-for="preset in guidedPresets"
                :key="preset"
                type="button"
                class="px-2 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)] cursor-pointer"
                @click="guidanceText = guidanceText ? `${guidanceText}；${preset}` : preset"
              >
                {{ preset }}
              </button>
            </div>
            <div class="flex flex-wrap items-center gap-2">
              <input
                v-model="guidanceText"
                type="text"
                :placeholder="t('guidedRerollPlaceholder')"
                class="flex-1 min-w-[180px] h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs text-[var(--text-primary)] outline-none"
                @keydown.enter.prevent="submitGuidedReroll(roundNum(entry, idx))"
              />
              <label class="inline-flex items-center gap-1.5 text-[11px] font-mono text-[var(--text-muted)]">
                <span>ΔT {{ tempOffset.toFixed(1) }}</span>
                <input v-model.number="tempOffset" type="range" min="0" max="0.5" step="0.1" class="w-16 accent-[var(--accent)]" />
              </label>
              <button
                type="button"
                class="h-8 px-3 rounded-lg bg-[var(--accent)] text-[var(--accent-fg)] text-xs font-semibold cursor-pointer"
                @click="submitGuidedReroll(roundNum(entry, idx))"
              >
                {{ t('confirm') }}
              </button>
            </div>
          </div>

          <!-- Inline Narration Editor -->
          <div
            v-if="editingRound === roundNum(entry, idx)"
            class="space-y-2 rounded-xl border border-[var(--accent-border)] bg-[var(--bg-surface-2)] p-3"
          >
            <textarea
              v-model="editingText"
              rows="6"
              class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 text-[13.5px] text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)] leading-relaxed"
            />
            <div class="flex items-center justify-end gap-2">
              <button type="button" class="h-7 px-2.5 rounded-md text-xs text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer" @click="editingRound = null">
                {{ t('cancel') }}
              </button>
              <button type="button" class="h-7 px-3 rounded-md bg-[var(--accent)] text-[var(--accent-fg)] text-xs font-semibold cursor-pointer" @click="saveEdit(roundNum(entry, idx))">
                {{ t('saveAction') }}
              </button>
            </div>
          </div>

          <!-- Dialogue StorySequence Mode -->
          <div v-else-if="entry.story?.segments?.length" class="space-y-2.5">
            <div
              v-for="seg in entry.story.segments"
              :key="seg.id"
              :class="seg.kind === 'dialogue'
                ? 'rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 px-4 py-3 space-y-1'
                : 'df-prose'"
            >
              <div v-if="seg.kind === 'dialogue'" class="flex items-center justify-between gap-2">
                <strong class="text-xs font-bold text-[var(--accent-strong)]">{{ seg.speaker_name || gmTitle }}</strong>
                <button
                  type="button"
                  class="h-6 w-6 rounded grid place-items-center text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer"
                  @click="emit('speak', `seg-${seg.id}`, seg.text)"
                >
                  <VolumeX v-if="speakingKey === `seg-${seg.id}`" class="h-3 w-3 text-[var(--accent-strong)]" />
                  <Volume2 v-else class="h-3 w-3" />
                </button>
              </div>
              <div class="df-prose" v-html="renderMarkdown(seg.text)" />
            </div>
          </div>

          <!-- Prose Narrative Markdown Body -->
          <div v-else class="df-prose" v-html="renderMarkdown(gmTextOf(entry))" />

          <!-- Inline Round Generated Illustrations -->
          <div v-if="roundImages?.[roundNum(entry, idx)]?.length" class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-2">
            <img
              v-for="(imgUrl, iIdx) in roundImages[roundNum(entry, idx)]"
              :key="iIdx"
              :src="imgUrl"
              alt=""
              loading="lazy"
              class="w-full max-h-64 object-cover rounded-xl border border-[var(--border-subtle)]"
            >
          </div>

          <!-- State Changes Pills -->
          <div v-if="entry.state_changes?.length" class="flex flex-wrap gap-1.5 pt-2 border-t border-[var(--border-subtle)]/60">
            <span
              v-for="(sc, scIdx) in entry.state_changes"
              :key="scIdx"
              class="px-2.5 py-1 rounded-lg bg-[var(--bg-surface-2)] border border-[var(--border-subtle)] text-[11.5px] text-[var(--text-secondary)]"
            >
              {{ sc }}
            </span>
          </div>

          <!-- Swipe Multi-Branch Switcher (← 2/3 →) -->
          <div v-if="swipeCount(entry) > 1" class="flex items-center justify-between pt-2 border-t border-[var(--border-subtle)]/60 text-xs">
            <div class="inline-flex items-center gap-1.5">
              <button
                type="button"
                :disabled="busy || swipeIndex(entry) <= 0"
                class="h-7 w-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] grid place-items-center text-[var(--text-secondary)] hover:text-[var(--accent-strong)] disabled:opacity-35 cursor-pointer"
                @click="emit('select-swipe', roundNum(entry, idx), swipeIndex(entry) - 1)"
              >
                <ChevronLeft class="h-3.5 w-3.5" />
              </button>
              <span class="px-2 font-mono text-[11.5px] text-[var(--text-muted)] tabular-nums">
                {{ swipeIndex(entry) + 1 }} / {{ swipeCount(entry) }}
              </span>
              <button
                type="button"
                :disabled="busy || swipeIndex(entry) >= swipeCount(entry) - 1"
                class="h-7 w-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] grid place-items-center text-[var(--text-secondary)] hover:text-[var(--accent-strong)] disabled:opacity-35 cursor-pointer"
                @click="emit('select-swipe', roundNum(entry, idx), swipeIndex(entry) + 1)"
              >
                <ChevronRight class="h-3.5 w-3.5" />
              </button>
            </div>
            <button
              v-if="swipeCount(entry) < 5"
              type="button"
              :disabled="busy"
              class="text-[11.5px] text-[var(--text-muted)] hover:text-[var(--accent-strong)] cursor-pointer"
              @click="emit('reroll', roundNum(entry, idx))"
            >
              {{ t('reroll') }}
            </button>
          </div>
        </article>
      </section>

      <!-- Live Streaming Narration Card -->
      <article v-if="liveNarration" class="mx-auto w-full rounded-2xl border border-[var(--accent-border)] bg-[var(--glass-bg)] backdrop-blur-md px-5 md:px-6 py-4 space-y-2 shadow-sm" :class="compact ? 'max-w-full' : 'max-w-[820px]'">
        <div class="flex items-center gap-2.5 text-xs text-[var(--accent-strong)] font-semibold">
          <span class="df-medallion h-7 w-7 rounded-full grid place-items-center text-[10.5px] font-bold shrink-0">{{ gmTitle.slice(0, 2) }}</span>
          <Sparkles class="h-3.5 w-3.5 animate-pulse" />
          <span>{{ gmTitle }} · {{ t('sseLiveStreaming') }}</span>
        </div>
        <div class="df-prose" v-html="renderMarkdown(liveNarration)" />
      </article>

      <!-- Live Unresolved Multiplayer Submitted Actions -->
      <div v-if="submittedActions?.length" class="mx-auto w-full space-y-2" :class="compact ? 'max-w-full' : 'max-w-[820px]'">
        <div v-for="(sa, sIdx) in submittedActions" :key="`${sa.user_id}-${sIdx}`" class="rounded-2xl border border-dashed border-[var(--accent-border)] bg-[var(--accent-soft)]/35 px-4 py-3 flex items-start gap-3">
          <PortraitImage :portrait="portraitOf(sa.user_id || sa.character_name || '')" :rule-id="ruleId" :seed="sa.user_id || sa.character_name" :name="sa.character_name || sa.user_id" :size="36" class="mt-0.5 ring-1 ring-[var(--accent-border)]/60" />
          <div class="min-w-0 flex-1 space-y-1">
            <div class="flex items-center justify-between text-[11.5px] text-[var(--accent-strong)]">
              <strong class="truncate">{{ sa.character_name || sa.user_id }}</strong>
              <span v-if="sa.revision_count" class="font-mono shrink-0">{{ sa.revision_count }}/3</span>
            </div>
            <p class="text-[13.5px] text-[var(--text-primary)] whitespace-pre-wrap">{{ sa.text }}</p>
          </div>
        </div>
      </div>
    </div>

    <!-- Floating Liquid Glass Back-to-Bottom Pill -->
    <button
      v-if="showBackToBottom"
      type="button"
      class="df-liquid-pill absolute bottom-4 right-5 z-20 inline-flex items-center gap-1.5 h-9 px-4 rounded-full text-xs font-semibold text-[var(--accent-strong)] hover:brightness-115 cursor-pointer"
      @click="scrollToBottom(true)"
    >
      <ArrowDown class="h-3.5 w-3.5" />
      <span>{{ t('backToBottom') }}</span>
    </button>
  </div>
</template>
