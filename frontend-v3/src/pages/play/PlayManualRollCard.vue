<script setup lang="ts">
import { computed } from 'vue'
import { Dices } from 'lucide-vue-next'
import PortraitImage from '@/components/PortraitImage.vue'
import type { CharacterPortrait, PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { playerColorStyle } from '@/utils/playerColor'

export interface ManualRollResultItem {
  total?: number | string
  rolls?: number[]
  modifier?: number
  natural?: number | null
  faces?: unknown[]
  target?: number | null
  comparison?: string
  verdict?: string | null
}

export interface ManualRollTimelineRecord {
  id?: string
  round_number?: number
  label?: string
  formula?: string
  purpose?: string
  target?: number | null
  comparison?: string
  status?: string
  target_names?: Record<string, string>
  results?: Record<string, ManualRollResultItem>
  created_at?: string
}

const props = defineProps<{
  roll: ManualRollTimelineRecord
  players?: PlayerSeat[]
  ruleId?: string
}>()

const { t } = useAppLocale()

const entries = computed(() => {
  const resMap = props.roll.results || {}
  const nameMap = props.roll.target_names || {}
  return Object.entries(resMap).map(([uid, res]) => {
    const matched = (props.players || []).find(p => p.user_id === uid || p.character_name === nameMap[uid])
    const name = String(nameMap[uid] || matched?.character_name || matched?.name || uid)
    const portrait: CharacterPortrait | null = matched?.character_sheet?.portrait || null
    const mod = Number(res.modifier || 0)
    const modText = mod ? ` ${mod > 0 ? '+' : '-'} ${Math.abs(mod)}` : ''
    const diceList = Array.isArray(res.rolls) && res.rolls.length ? `[${res.rolls.join(', ')}]` : ''
    const naturalText = res.natural != null
      ? `${res.natural}${modText}`
      : (diceList ? `${diceList}${modText}` : (modText ? modText.trim() : ''))
    const rawVerdict = String(res.verdict || '').toLowerCase()
    const verdictLabel = resolveVerdictLabel(rawVerdict)
    const verdictTone = rawVerdict.includes('success') || rawVerdict === 'winner'
      ? 'success'
      : rawVerdict.includes('fail') || rawVerdict === 'loss'
        ? 'danger'
        : 'neutral'
    return {
      uid,
      name,
      portrait,
      total: res.total ?? '—',
      naturalText,
      target: res.target ?? props.roll.target ?? null,
      verdictLabel,
      verdictTone,
    }
  })
})

function resolveVerdictLabel(raw: string): string {
  if (!raw) return ''
  if (raw === 'winner') return t('manualRollWinner')
  if (raw === 'loss') return t('manualRollLoss')
  const key = `verdict.${raw}`
  const translated = t(key)
  return translated !== key ? translated : raw
}

const headerTag = computed(() => (
  props.roll.purpose === 'free' ? t('freeRoll') : t('manualRollTimeline')
))
</script>

<template>
  <div
    data-testid="manual-roll-timeline-card"
    class="df-chronicle-enter rounded-xl border border-[var(--accent-border)]/50 bg-[var(--bg-surface-2)]/80 backdrop-blur-md px-4 py-3 space-y-2 shadow-sm"
  >
    <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
      <div class="flex items-center gap-2 min-w-0">
        <span class="h-6 w-6 rounded-lg bg-[var(--accent-soft)] text-[var(--accent-strong)] grid place-items-center shrink-0">
          <Dices class="h-3.5 w-3.5" />
        </span>
        <span class="font-semibold text-[var(--accent-strong)] shrink-0">{{ headerTag }}</span>
        <span v-if="roll.label" class="text-[var(--text-primary)] font-medium truncate">{{ roll.label }}</span>
      </div>
      <div class="flex items-center gap-1.5 shrink-0 font-mono text-[11px]">
        <span v-if="roll.formula" class="px-2 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]">
          {{ roll.formula }}
        </span>
        <span v-if="roll.target != null" class="px-2 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-muted)]">
          {{ t('manualRollTarget', { target: roll.target }) }}
        </span>
      </div>
    </div>

    <div v-if="!entries.length" class="text-xs text-[var(--text-muted)]">
      {{ t('manualRollAwaiting') }}
    </div>

    <div v-else class="flex flex-wrap gap-2">
      <div
        v-for="item in entries"
        :key="item.uid"
        :style="playerColorStyle(item.uid || item.name, players)"
        class="df-roll-chip inline-flex items-center gap-2 rounded-lg border bg-[var(--bg-surface-1)]/90 px-2.5 py-1.5 text-xs"
      >
        <PortraitImage
          :portrait="item.portrait"
          :rule-id="ruleId"
          :seed="item.uid || item.name"
          :name="item.name"
          :size="22"
          class="shrink-0"
        />
        <span class="font-medium text-[var(--text-primary)]">{{ item.name }}</span>
        <span class="font-mono font-bold text-[13px] text-[var(--accent-strong)] tabular-nums">{{ item.total }}</span>
        <span v-if="item.naturalText" class="font-mono text-[11px] text-[var(--text-muted)]">({{ item.naturalText }})</span>
        <span
          v-if="item.verdictLabel"
          class="px-1.5 py-0.5 rounded text-[10.5px] font-semibold"
          :class="item.verdictTone === 'success'
            ? 'bg-[var(--success-soft)] text-[var(--success)]'
            : item.verdictTone === 'danger'
              ? 'bg-[var(--danger-soft)] text-[var(--danger)]'
              : 'bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
        >
          {{ item.verdictLabel }}
        </span>
      </div>
    </div>
  </div>
</template>
