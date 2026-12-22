<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Activity, Compass } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { JsonRecord } from '@/features/rulesets/api'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  rawGame: JsonRecord
  healthData: JsonRecord | null
  travelData: JsonRecord | null
  isGm: boolean
  busy: boolean
}>()

const emit = defineEmits<{
  'set-mode': [solo: boolean]
  'set-player-access': [open: boolean]
  'set-gm-style': [instructions: string]
  'set-reward-policy': [mode: string]
  'set-away-policy': [policy: string]
  'health-action': [eventId: string, action: 'resolve' | 'ignore']
  'travel-decide': [approve: boolean, requestId: string]
}>()

const { t } = useAppLocale()
const gmStyleDraft = ref('')
const rewardPolicyDraft = ref('auto_small_cash')
const awayPolicyDraft = ref('pause')

watch(
  () => props.rawGame,
  (rg) => {
    const gmOverride = rg.gm_style_override
    gmStyleDraft.value = typeof gmOverride === 'object' && gmOverride !== null
      ? String((gmOverride as JsonRecord).custom_instructions || '')
      : String(rg.gm_style || '')
    const rp = (rg.economy_reward_policy || rg.reward_policy) as JsonRecord | undefined
    if (rp?.mode === 'auto_small_cash' || rp?.mode === 'gm_confirm') rewardPolicyDraft.value = String(rp.mode)
    const ap = String(rg.away_control_policy || '')
    if (ap === 'pause' || ap === 'ai_takeover') awayPolicyDraft.value = ap
  },
  { immediate: true },
)

const healthEvents = computed<JsonRecord[]>(() => {
  const raw = props.healthData?.events || props.healthData?.issues || props.healthData?.items
  return Array.isArray(raw) ? (raw as JsonRecord[]) : []
})

const pendingTravel = computed<JsonRecord | null>(() => {
  const p = props.travelData?.request || props.travelData?.pending
  return p && typeof p === 'object' ? (p as JsonRecord) : null
})

const travelOptions = computed<JsonRecord[]>(() => {
  const raw = props.travelData?.options || props.travelData?.destinations
  return Array.isArray(raw) ? (raw as JsonRecord[]) : []
})
</script>

<template>
  <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
    <!-- Room Controls (GM only) -->
    <div v-if="isGm" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3">
      <div class="flex items-center justify-between gap-2 text-xs">
        <span class="font-medium text-[var(--text-primary)]">{{ t('roomSoloToggle') }}</span>
        <DfButton size="xs" variant="outline" :loading="busy" @click="emit('set-mode', !Boolean(rawGame.solo_mode))">
          {{ rawGame.solo_mode ? t('soloMode') : t('party') }}
        </DfButton>
      </div>
      <div class="flex items-center justify-between gap-2 text-xs">
        <span class="font-medium text-[var(--text-primary)]">{{ t('roomPlayerAccess') }}</span>
        <div class="flex gap-1.5">
          <DfButton size="xs" :variant="rawGame.player_access_open !== false ? 'primary' : 'outline'" :loading="busy" @click="emit('set-player-access', true)">ON</DfButton>
          <DfButton size="xs" :variant="rawGame.player_access_open === false ? 'danger' : 'ghost'" :loading="busy" @click="emit('set-player-access', false)">OFF</DfButton>
        </div>
      </div>
      <div class="space-y-1.5">
        <label class="text-[11px] text-[var(--text-muted)]">{{ t('roomGmStyle') }}</label>
        <div class="flex gap-1.5">
          <input
            v-model="gmStyleDraft"
            type="text"
            class="flex-1 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs text-[var(--text-primary)] outline-none"
          >
          <DfButton size="xs" variant="primary" :loading="busy" @click="emit('set-gm-style', gmStyleDraft.trim())">
            {{ t('save') }}
          </DfButton>
        </div>
      </div>
      <div class="grid grid-cols-2 gap-2">
        <div class="space-y-1">
          <label class="text-[11px] text-[var(--text-muted)]">{{ t('roomRewardPolicy') }}</label>
          <DfSelect
            v-model="rewardPolicyDraft"
            :options="[{ value: 'auto_small_cash', label: t('rewardPolicyAutoSmall') }, { value: 'gm_confirm', label: t('rewardPolicyGmConfirm') }]"
            @update:model-value="(v) => emit('set-reward-policy', String(v))"
          />
        </div>
        <div class="space-y-1">
          <label class="text-[11px] text-[var(--text-muted)]">{{ t('roomAwayPolicy') }}</label>
          <DfSelect
            v-model="awayPolicyDraft"
            :options="[{ value: 'pause', label: t('awayPolicyPause') }, { value: 'ai_takeover', label: t('awayPolicyAiTakeover') }]"
            @update:model-value="(v) => emit('set-away-policy', String(v))"
          />
        </div>
      </div>
    </div>

    <!-- Health & Travel Structured Panel -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3" :class="isGm ? '' : 'md:col-span-2'">
      <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
        <Activity class="h-4 w-4 text-[var(--accent-strong)]" />
        <span>{{ t('roomHealthTitle') }}</span>
      </div>
      <div v-if="!healthEvents.length" class="text-xs text-[var(--text-muted)]">{{ t('noData') }}</div>
      <div
        v-for="(ev, idx) in healthEvents"
        :key="idx"
        class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 flex items-center justify-between gap-2 text-xs"
      >
        <span class="truncate text-[var(--text-primary)]">{{ ev.message || ev.code || ev.id }}</span>
        <div v-if="isGm" class="flex gap-1 shrink-0">
          <DfButton size="xs" variant="primary" :loading="busy" @click="emit('health-action', String(ev.id || ev.event_id), 'resolve')">{{ t('roomHealthResolve') }}</DfButton>
          <DfButton size="xs" variant="ghost" :loading="busy" @click="emit('health-action', String(ev.id || ev.event_id), 'ignore')">{{ t('roomHealthIgnore') }}</DfButton>
        </div>
      </div>

      <div class="pt-2 border-t border-[var(--border-subtle)] space-y-2">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-semibold text-[var(--text-primary)] inline-flex items-center gap-1.5">
            <Compass class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
            <span>{{ t('roomTravelTitle') }}</span>
          </span>
          <div v-if="isGm && pendingTravel" class="flex gap-1.5">
            <DfButton size="xs" variant="primary" :loading="busy" @click="emit('travel-decide', true, String(pendingTravel.request_id || travelData?.request_id || ''))">{{ t('approve') }}</DfButton>
            <DfButton size="xs" variant="danger" :loading="busy" @click="emit('travel-decide', false, String(pendingTravel.request_id || travelData?.request_id || ''))">{{ t('reject') }}</DfButton>
          </div>
        </div>
        <div v-if="pendingTravel" class="rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)]/30 p-2.5 text-xs space-y-0.5">
          <strong class="text-[var(--accent-strong)]">{{ pendingTravel.destination || pendingTravel.target || pendingTravel.request_id }}</strong>
          <p v-if="pendingTravel.summary || pendingTravel.reason" class="text-[var(--text-secondary)]">{{ pendingTravel.summary || pendingTravel.reason }}</p>
        </div>
        <div v-if="travelOptions.length" class="space-y-1.5 max-h-36 overflow-y-auto">
          <div
            v-for="(opt, i) in travelOptions"
            :key="i"
            class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-1.5 text-xs flex items-center justify-between gap-2"
          >
            <span class="font-medium text-[var(--text-primary)] truncate">{{ opt.name || opt.destination || opt.id }}</span>
            <span v-if="opt.miles || opt.distance" class="font-mono text-[10.5px] text-[var(--text-muted)] shrink-0">{{ opt.miles || opt.distance }}</span>
          </div>
        </div>
        <p v-else-if="!pendingTravel" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
      </div>
    </div>
  </div>
</template>
