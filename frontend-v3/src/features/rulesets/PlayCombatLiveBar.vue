<script setup lang="ts">
import { computed } from 'vue'
import { Flame, Maximize2, Shield, SplitSquareHorizontal, Square, Swords } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetCombatTranscriptEntry } from '@/api/modules/rulesetGameplay'
import type { JsonRecord } from './api'

const props = withDefaults(defineProps<{
  gameplay: JsonRecord | null
  activeUserId: string
  splitActive?: boolean
  isGm?: boolean
  busy?: boolean
}>(), {
  splitActive: false,
  isGm: false,
  busy: false,
})

const emit = defineEmits<{ openCombat: []; toggleSplit: []; openFullscreen: []; endCombat: [] }>()
const { t } = useAppLocale()

const combat = computed<JsonRecord | null>(() => {
  const c = props.gameplay?.combat
  return c && typeof c === 'object' ? (c as JsonRecord) : null
})

const encounterRequest = computed<JsonRecord | null>(() => {
  const r = props.gameplay?.encounter_request
  return r && typeof r === 'object' ? (r as JsonRecord) : null
})

const status = computed(() => String(combat.value?.status || ''))
const isPending = computed(() => String(encounterRequest.value?.status || '') === 'pending')
const visible = computed(() => status.value === 'active' || isPending.value)

const actors = computed<JsonRecord[]>(() => {
  const list = combat.value?.actors
  return Array.isArray(list) ? (list as JsonRecord[]) : []
})

const currentActorId = computed(() => String(combat.value?.current_actor_id || ''))
const currentActor = computed(() => actors.value.find(a => String(a.actor_id || '') === currentActorId.value) || null)
const isOwnTurn = computed(() => Boolean(props.activeUserId) && currentActorId.value === `player:${props.activeUserId}`)

const headline = computed(() => {
  if (isPending.value && status.value !== 'active') return t('combatPendingReady')
  const round = Number(combat.value?.round || 1)
  if (isOwnTurn.value) return `${t('roundLabel', { round })} · ${t('combatYourTurn')}`
  const name = String(currentActor.value?.name || currentActorId.value || '—')
  return `${t('roundLabel', { round })} · ${t('combatActingNow', { name })}`
})

const transcriptLines = computed<RulesetCombatTranscriptEntry[]>(() => {
  const raw = props.gameplay?.combat_transcript
  if (!Array.isArray(raw)) return []
  return (raw as RulesetCombatTranscriptEntry[])
    .filter(row => row && typeof row === 'object' && row.kind !== 'speech' && typeof row.text === 'string' && row.text.trim())
    .slice()
    .sort((a, b) => Number(a.seq || 0) - Number(b.seq || 0))
    .slice(-12)
})

const latestDefenseBadge = computed<string>(() => {
  const raw = props.gameplay?.recent_combat_events
  if (!Array.isArray(raw)) return ''
  for (let i = raw.length - 1; i >= 0; i -= 1) {
    const ev = raw[i] as JsonRecord | undefined
    if (!ev || typeof ev !== 'object') continue
    const resistance = String(ev.resistance || '')
    if (!resistance) continue
    if (resistance.startsWith('statblock:immune') || resistance.startsWith('item_immunity:')) return t('defenseImmune')
    if (resistance.startsWith('statblock:vulnerable')) return t('defenseVulnerable')
    return t('defenseResisted')
  }
  return ''
})
</script>

<template>
  <div v-if="visible" class="shrink-0 px-4 md:px-6 pt-2">
    <div
      class="mx-auto w-full max-w-[840px] rounded-xl border px-3.5 py-2 flex flex-wrap items-center justify-between gap-2.5 shadow-sm"
      :class="isOwnTurn
        ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]'
        : 'border-[var(--border-default)] bg-[var(--bg-surface-2)]/90'"
    >
      <div class="flex items-center gap-2.5 min-w-0 flex-1">
        <span class="h-7 w-7 rounded-lg bg-[var(--accent-soft)] border border-[var(--accent-border)] grid place-items-center shrink-0">
          <Swords v-if="status === 'active'" class="h-4 w-4 text-[var(--accent-strong)]" />
          <Flame v-else class="h-4 w-4 text-[var(--warning)]" />
        </span>
        <div class="min-w-0">
          <div class="flex flex-wrap items-center gap-1.5 text-xs font-bold text-[var(--text-primary)]">
            <span class="truncate">{{ headline }}</span>
            <span
              v-if="latestDefenseBadge"
              class="px-1.5 py-0.5 rounded-full bg-[var(--accent-soft)] border border-[var(--accent-border)] text-[10px] font-semibold text-[var(--accent-strong)] shrink-0"
              data-testid="combat-defense-badge"
            >
              {{ latestDefenseBadge }}
            </span>
          </div>
          <div v-if="actors.length" class="flex flex-wrap items-center gap-2 mt-0.5 text-[11px] font-mono text-[var(--text-secondary)]">
            <span
              v-for="a in actors.slice(0, 6)"
              :key="String(a.actor_id)"
              class="inline-flex items-center gap-1"
              :class="String(a.actor_id) === currentActorId ? 'text-[var(--accent-strong)] font-semibold' : ''"
            >
              <Shield v-if="a.kind === 'player'" class="h-3 w-3 opacity-75" />
              <span class="truncate max-w-[140px]">{{ a.name || a.actor_id }}</span>
              <span v-if="a.hp !== undefined">{{ a.hp }}/{{ a.max_hp ?? '?' }}</span>
            </span>
          </div>
          <div
            v-if="transcriptLines.length"
            class="hidden sm:block mt-1.5 space-y-0.5 max-h-20 overflow-y-auto pr-1"
            role="log"
            data-testid="combat-live-transcript"
          >
            <div
              v-for="row in transcriptLines"
              :key="row.seq"
              class="text-[11px] leading-snug truncate"
              :class="row.kind === 'gm_narration' ? 'italic text-[var(--accent-strong)]' : 'text-[var(--text-secondary)]'"
            >
              {{ t('combatTranscriptLine', { speaker: row.speaker_name, text: row.text }) }}
            </div>
          </div>
        </div>
      </div>

      <div class="flex items-center gap-1.5 shrink-0">
        <DfButton
          v-if="status === 'active'"
          size="xs"
          variant="outline"
          data-testid="combat-live-fullscreen"
          @click="emit('openFullscreen')"
        >
          <Maximize2 class="h-3.5 w-3.5" />
          <span class="hidden sm:inline">{{ t('combatEnterFullscreen') }}</span>
        </DfButton>
        <DfButton
          v-if="status === 'active'"
          size="xs"
          :variant="splitActive ? 'accent-soft' : 'outline'"
          class="hidden lg:inline-flex"
          data-testid="combat-split-toggle"
          @click="emit('toggleSplit')"
        >
          <SplitSquareHorizontal class="h-3.5 w-3.5" />
          <span>{{ splitActive ? t('combatExitSplit') : t('combatSplitView') }}</span>
        </DfButton>
        <DfButton
          v-if="status === 'active' && isGm"
          size="xs"
          variant="danger"
          :loading="busy"
          data-testid="combat-live-end-btn"
          @click="emit('endCombat')"
        >
          <Square class="h-3 w-3 fill-current" />
          <span class="hidden sm:inline">{{ t('combatEndBattle') }}</span>
        </DfButton>
        <DfButton size="xs" variant="primary" @click="emit('openCombat')">
          <Swords class="h-3.5 w-3.5" />
          <span>{{ t('combatOpenPanel') }}</span>
        </DfButton>
      </div>
    </div>
  </div>
</template>
