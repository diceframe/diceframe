<script setup lang="ts">
import { computed } from 'vue'
import { Clock, Compass, Flag, MapPin } from 'lucide-vue-next'
import { useAppLocale } from '@/lib/i18n'
import type { JsonRecord } from './api'

const props = defineProps<{
  campaign: JsonRecord
}>()

const { t } = useAppLocale()

const title = computed(() => String(props.campaign.title || props.campaign.name || t('rulesetTabCampaign')))
const summary = computed(() => String(props.campaign.summary || props.campaign.description || ''))
const location = computed(() => String(props.campaign.location || props.campaign.current_location || ''))
const clock = computed(() => {
  const c = props.campaign.clock || props.campaign.world_clock
  if (typeof c === 'string') return c
  if (c && typeof c === 'object') {
    const rec = c as JsonRecord
    return [rec.day ? `Day ${rec.day}` : '', rec.time || rec.hour !== undefined ? `${rec.hour ?? 0}:00` : ''].filter(Boolean).join(' · ')
  }
  return ''
})

const metrics = computed<Array<{ key: string; val: string }>>(() => {
  const skip = new Set(['title', 'name', 'summary', 'description', 'location', 'current_location', 'clock', 'world_clock', 'objectives', 'quests'])
  return Object.entries(props.campaign)
    .filter(([k, v]) => !skip.has(k) && (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean'))
    .slice(0, 8)
    .map(([k, v]) => ({ key: k, val: String(v) }))
})

const objectives = computed<string[]>(() => {
  const raw = props.campaign.objectives || props.campaign.quests
  if (!Array.isArray(raw)) return []
  return raw.map(item => typeof item === 'string' ? item : String((item as JsonRecord).title || (item as JsonRecord).name || (item as JsonRecord).label || '')).filter(Boolean)
})
</script>

<template>
  <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2 text-sm font-bold text-[var(--text-primary)]">
        <Compass class="h-4 w-4 text-[var(--accent-strong)]" />
        <span>{{ title }}</span>
      </div>
      <div class="flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-secondary)]">
        <span v-if="location" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)]">
          <MapPin class="h-3 w-3 text-[var(--accent-strong)]" />
          <span>{{ location }}</span>
        </span>
        <span v-if="clock" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono">
          <Clock class="h-3 w-3 text-[var(--accent-strong)]" />
          <span>{{ clock }}</span>
        </span>
      </div>
    </div>

    <p v-if="summary" class="text-xs text-[var(--text-secondary)] leading-relaxed">{{ summary }}</p>

    <div v-if="objectives.length" class="space-y-1.5">
      <div class="text-[11px] font-semibold text-[var(--text-muted)] inline-flex items-center gap-1">
        <Flag class="h-3 w-3 text-[var(--accent-strong)]" />
        <span>{{ t('activeQuests') }}</span>
      </div>
      <ul class="space-y-1">
        <li v-for="(obj, i) in objectives" :key="i" class="text-xs text-[var(--text-primary)] px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)]">
          {{ obj }}
        </li>
      </ul>
    </div>

    <div v-if="metrics.length" class="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-2 border-t border-[var(--border-subtle)]">
      <div v-for="m in metrics" :key="m.key" class="rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] px-2.5 py-2">
        <div class="text-[10px] uppercase tracking-wider text-[var(--text-muted)] truncate">{{ m.key }}</div>
        <div class="text-xs font-semibold text-[var(--text-primary)] truncate mt-0.5">{{ m.val }}</div>
      </div>
    </div>
  </div>
</template>
