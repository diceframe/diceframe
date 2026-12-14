<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ChevronDown,
  ChevronUp,
  Compass,
  Dices,
  Eye,
  Map,
  MessageCircleQuestion,
  MessageSquare,
  Mic,
  MicOff,
  MoreHorizontal,
  ScrollText,
  Send,
  Shield,
  Swords,
  Wrench,
  X,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import type { TableSurfaceProjection } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useVoiceInput } from '@/lib/voice'

const props = defineProps<{
  gameKey: string
  quickActions: Array<string | { label: string; text?: string; action?: string }>
  actionDeck?: NonNullable<TableSurfaceProjection['action_deck']>
  skills?: Array<{ name: string; value?: number }>
  directorArmed?: boolean
  directorText?: string
  gmTitle: string
  paused?: boolean
  submitting?: boolean
  boardOpen?: boolean
  showCombatBtn?: boolean
  combatActive?: boolean
}>()

const emit = defineEmits<{
  submit: [text: string, selectedSkill?: string]
  'clear-director': []
  'free-roll': []
  'ask-gm': []
  'open-director': []
  'open-recap': []
  'open-hub': [tab: 'combat' | 'rest' | 'talk' | 'prefs']
  'open-ruleset': []
  'open-workbench': []
  'toggle-board': []
  'toggle-pause': []
}>()

const { t } = useAppLocale()
const draft = ref('')
const selectedSkill = ref('')
const showSuggestions = ref(true)
const toolsOpen = ref(false)
const toolsRef = ref<HTMLElement | null>(null)

function onDocClick(e: MouseEvent) {
  if (toolsOpen.value && toolsRef.value && !toolsRef.value.contains(e.target as Node)) {
    toolsOpen.value = false
  }
}
function onDocKey(e: KeyboardEvent) {
  if (e.key === 'Escape' && toolsOpen.value) toolsOpen.value = false
}
onMounted(() => {
  document.addEventListener('mousedown', onDocClick)
  document.addEventListener('keydown', onDocKey)
})
onBeforeUnmount(() => {
  document.removeEventListener('mousedown', onDocClick)
  document.removeEventListener('keydown', onDocKey)
})

const voice = useVoiceInput((transcript) => {
  draft.value = draft.value.trim() ? `${draft.value.trim()} ${transcript}` : transcript
})

function draftStorageKey(key: string): string {
  return `df_v3_action_draft_${key}`
}

watch(
  () => props.gameKey,
  (key) => {
    if (!key) {
      draft.value = ''
      return
    }
    try {
      draft.value = localStorage.getItem(draftStorageKey(key)) || ''
    } catch {
      draft.value = ''
    }
  },
  { immediate: true },
)

watch(draft, (val) => {
  if (!props.gameKey) return
  try {
    if (val) localStorage.setItem(draftStorageKey(props.gameKey), val)
    else localStorage.removeItem(draftStorageKey(props.gameKey))
  } catch { /* ignore */ }
})

interface HandCardItem {
  id: string
  label: string
  text: string
  skillKey: string
  meta: string
  tone: string
  icon?: unknown
}

const handCards = computed<HandCardItem[]>(() => {
  if (props.actionDeck?.length) {
    return props.actionDeck.map(card => ({
      id: card.id,
      label: card.title,
      text: card.composer_prefill?.text || card.title,
      skillKey: card.composer_prefill?.skill_key || '',
      meta: [card.formula_hint, card.cost_label].filter(Boolean).join(' · '),
      tone: card.tone || 'default',
    }))
  }
  const quick = (props.quickActions || [])
    .map((item, idx) =>
      typeof item === 'string'
        ? { id: `q-${idx}`, label: item, text: item, skillKey: '', meta: '', tone: 'default' }
        : { id: `q-${idx}`, label: item.label, text: item.text || item.action || item.label, skillKey: '', meta: '', tone: 'default' },
    )
    .filter(item => item.label)
  if (quick.length) return quick

  return [
    { id: 'def-1', label: t('quickActObserve'), text: t('defaultActObserve'), skillKey: '', meta: '', tone: 'default', icon: Eye },
    { id: 'def-2', label: t('quickActExplore'), text: t('defaultActInspect'), skillKey: '', meta: '', tone: 'default', icon: Compass },
    { id: 'def-3', label: t('quickActTalk'), text: t('defaultActTalk'), skillKey: '', meta: '', tone: 'default', icon: MessageSquare },
    { id: 'def-4', label: t('quickActPrepare'), text: t('defaultActRest'), skillKey: '', meta: '', tone: 'default', icon: Shield },
  ]
})

function send() {
  const val = draft.value.trim()
  if (!val || props.submitting) return
  emit('submit', val, selectedSkill.value || undefined)
  draft.value = ''
  selectedSkill.value = ''
}

function useCard(text: string, skillKey = '') {
  if (skillKey) selectedSkill.value = skillKey
  if (!draft.value.trim()) draft.value = text
  else if (!draft.value.includes(text)) draft.value = `${draft.value.trim()}；${text}`
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    send()
  }
}
</script>

<template>
  <div class="shrink-0 border-t border-[var(--border-subtle)] bg-[var(--glass-bg-strong)] backdrop-blur-xl px-4 md:px-6 py-3">
    <div class="mx-auto w-full max-w-[840px] space-y-2.5">
      <!-- Director Steer Armed Banner -->
      <div
        v-if="directorArmed"
        class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-3 py-1.5 flex items-center justify-between gap-2 text-xs text-[var(--accent-strong)]"
      >
        <span class="inline-flex items-center gap-1.5 min-w-0 truncate">
          <Compass class="h-3.5 w-3.5 shrink-0" />
          <strong class="shrink-0">{{ t('directorSteerActive') }}</strong>
          <span v-if="directorText" class="text-[var(--text-secondary)] truncate">· {{ directorText }}</span>
        </span>
        <button
          type="button"
          class="shrink-0 inline-flex items-center gap-1 text-[11px] hover:underline cursor-pointer"
          @click="emit('clear-director')"
        >
          <X class="h-3 w-3" />
          <span>{{ t('directorClear') }}</span>
        </button>
      </div>

      <!-- Top Action Controls Bar -->
      <div class="flex items-center justify-between gap-2 flex-wrap">
        <div class="flex items-center gap-2">
          <button
            v-if="!combatActive"
            type="button"
            class="h-8 px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] inline-flex items-center gap-1 cursor-pointer"
            @click="showSuggestions = !showSuggestions"
          >
            <span>{{ t('quickActions') }}</span>
            <ChevronUp v-if="showSuggestions" class="h-3.5 w-3.5" />
            <ChevronDown v-else class="h-3.5 w-3.5" />
          </button>
          <select
            v-if="skills?.length && !combatActive"
            v-model="selectedSkill"
            class="h-8 max-w-[160px] rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs text-[var(--text-secondary)] outline-none focus:border-[var(--accent-border)]"
          >
            <option value="">{{ t('selectedSkillAuto') }}</option>
            <option v-for="sk in skills" :key="sk.name" :value="sk.name">
              {{ sk.name }}{{ sk.value !== undefined ? ` (${sk.value})` : '' }}
            </option>
          </select>
          <span v-if="paused" class="text-xs text-[var(--warning)] font-medium">
            {{ t('gamePausedHint') }}
          </span>
        </div>

        <div class="flex items-center gap-1.5">
          <button
            v-if="showCombatBtn && !combatActive"
            type="button"
            class="h-8 px-3 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] text-xs font-semibold text-[var(--accent-strong)] hover:brightness-110 inline-flex items-center gap-1.5 cursor-pointer"
            @click="emit('open-ruleset')"
          >
            <Swords class="h-3.5 w-3.5" />
            <span>{{ t('combatToolsBtn') }}</span>
          </button>
          <button
            type="button"
            class="h-8 px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] inline-flex items-center gap-1.5 cursor-pointer"
            @click="emit('free-roll')"
          >
            <Dices class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('freeRoll') }}</span>
          </button>
          <button
            type="button"
            class="h-8 px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] inline-flex items-center gap-1.5 cursor-pointer"
            @click="emit('ask-gm')"
          >
            <MessageCircleQuestion class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('askGmWithTitle', { title: gmTitle }) }}</span>
          </button>
          <button
            type="button"
            class="hidden sm:inline-flex h-8 px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] items-center gap-1.5 cursor-pointer"
            @click="emit('open-director')"
          >
            <Compass class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('directorSteer') }}</span>
          </button>

          <div ref="toolsRef" class="relative">
            <button
              type="button"
              class="h-8 px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:border-[var(--accent-border)] inline-flex items-center gap-1 cursor-pointer"
              @click="toolsOpen = !toolsOpen"
            >
              <Wrench class="h-3.5 w-3.5" />
              <span>{{ t('tools') }}</span>
              <MoreHorizontal class="h-3 w-3" />
            </button>
            <div
              v-if="toolsOpen"
              class="absolute right-0 bottom-full mb-1.5 z-30 w-52 rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface-1)] p-1.5 shadow-2xl space-y-0.5"
            >
              <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="toolsOpen = false; emit('open-ruleset')">
                <Swords class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                <span>{{ t('playRulesetTools') }}</span>
              </button>
              <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="toolsOpen = false; emit('open-workbench')">
                <Wrench class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                <span>{{ t('playDeepWorkbench') }}</span>
              </button>
              <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="toolsOpen = false; emit('open-hub', 'talk')">
                <MessageSquare class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                <span>{{ t('tabTableTalk') }}</span>
              </button>
              <button type="button" class="sm:hidden w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="toolsOpen = false; emit('open-director')">
                <Compass class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                <span>{{ t('directorSteer') }}</span>
              </button>
              <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="toolsOpen = false; emit('open-recap')">
                <ScrollText class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
                <span>{{ t('storyRecap') }}</span>
              </button>
              <button type="button" class="w-full flex items-center gap-2 px-2.5 h-8 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] cursor-pointer" @click="toolsOpen = false; emit('toggle-pause')">
                <span>{{ paused ? t('resume') : t('pause') }}</span>
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- Single-Row Action Hand Deck / Quick Suggestions (auto-hidden during active combat) -->
      <div
        v-if="!combatActive && showSuggestions && handCards.length"
        class="flex items-center gap-1.5 overflow-x-auto pb-0.5"
      >
        <button
          v-for="item in handCards"
          :key="item.id"
          type="button"
          class="shrink-0 h-7 px-3 rounded-full border text-xs transition-colors inline-flex items-center gap-1.5 cursor-pointer"
          :class="item.tone === 'danger' || item.tone === 'combat'
            ? 'border-[color-mix(in_srgb,var(--danger)_40%,transparent)] bg-[var(--danger-soft)] text-[var(--danger)]'
            : item.tone === 'magic' || item.tone === 'accent'
              ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)]'"
          @click="useCard(item.text, item.skillKey)"
        >
          <component :is="item.icon" v-if="item.icon" class="h-3 w-3 text-[var(--accent-strong)] shrink-0" />
          <span>{{ item.label }}</span>
          <span v-if="item.meta" class="font-mono text-[10.5px] opacity-80">{{ item.meta }}</span>
        </button>
      </div>

      <!-- Voice Error Notice -->
      <p v-if="voice.error.value" class="text-[11px] text-[var(--danger)] px-1">{{ voice.error.value }}</p>

      <!-- Clean Textarea + Voice Mic + Send Button -->
      <div class="flex items-end gap-2 rounded-2xl border border-[var(--border-default)] bg-[var(--bg-surface-2)]/90 p-2 sm:p-2.5 focus-within:border-[var(--accent-strong)] focus-within:ring-2 focus-within:ring-[var(--accent-soft)] transition-all">
        <textarea
          v-model="draft"
          rows="2"
          :placeholder="t('actionInputPlaceholder')"
          class="flex-1 min-w-0 min-h-[44px] bg-transparent px-1.5 py-1 text-[13.5px] sm:text-[14px] leading-snug text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none resize-none max-h-36"
          @keydown="onKeydown"
        />
        <button
          type="button"
          :title="voice.recording.value ? t('voiceInputStop') : t('voiceInputStart')"
          class="h-10 px-2.5 rounded-xl border transition-colors inline-flex items-center gap-1 text-xs cursor-pointer shrink-0"
          :class="voice.recording.value
            ? 'border-[var(--danger)] bg-[var(--danger-soft)] text-[var(--danger)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-strong)]'"
          @click="voice.toggle()"
        >
          <MicOff v-if="voice.recording.value" class="h-4 w-4" />
          <Mic v-else class="h-4 w-4" />
          <span v-if="voice.recording.value" class="font-mono tabular-nums">{{ voice.seconds.value }}s</span>
          <span v-else-if="voice.transcribing.value">{{ t('voiceTranscribing') }}</span>
        </button>
        <DfButton variant="primary" size="md" :loading="submitting" :disabled="!draft.trim()" @click="send">
          <Send class="h-4 w-4" />
          <span>{{ t('actAction') }}</span>
        </DfButton>
      </div>
    </div>
  </div>
</template>
