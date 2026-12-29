<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Coins, Heart, HeartPulse, ShieldAlert, SlidersHorizontal, Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { errorMessage } from '@/api/client'
import { gamesApi } from '@/api/endpoints'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { localizeAttrKey } from '@/lib/ruleDisplay'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  gameKey: string
  player: PlayerSeat
}>()

const emit = defineEmits<{
  applied: []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const ABILITY_KEYS = ['str', 'dex', 'con', 'int', 'wis', 'cha'] as const

const busy = ref(false)
const hp = ref(10)
const maxHp = ref(10)
const tempHp = ref(0)
const gold = ref(0)
const abilities = ref<Record<string, number>>({ str: 10, dex: 10, con: 10, int: 10, wis: 10, cha: 10 })
const abilitiesDirty = ref(false)

const canonical = computed<Record<string, unknown>>(() => {
  const sheet = (props.player.character_sheet || {}) as Record<string, unknown>
  return (sheet.ruleset_character && typeof sheet.ruleset_character === 'object'
    ? (sheet.ruleset_character as Record<string, unknown>)
    : {})
})

function syncFromPlayer() {
  const sheet = (props.player.character_sheet || {}) as Record<string, unknown>
  const res = (canonical.value.resources || {}) as Record<string, unknown>
  const eq = (canonical.value.equipment || {}) as Record<string, unknown>
  const ab = (canonical.value.abilities || sheet.attributes || {}) as Record<string, unknown>
  hp.value = Number(res.hp ?? sheet.hp ?? 10)
  maxHp.value = Math.max(1, Number(res.max_hp ?? sheet.max_hp ?? 10))
  tempHp.value = Math.max(0, Number(res.temp_hp ?? sheet.temp_hp ?? 0))
  gold.value = Math.max(0, Number(eq.coins_gp ?? sheet.gold ?? 0))
  const nextAb: Record<string, number> = {}
  for (const key of ABILITY_KEYS) {
    nextAb[key] = Number(ab[key] ?? ab[key.toUpperCase()] ?? 10)
  }
  abilities.value = nextAb
  abilitiesDirty.value = false
}

watch(
  () => {
    const s = (props.player?.character_sheet || {}) as Record<string, unknown>
    const rc = (s.ruleset_character && typeof s.ruleset_character === 'object' ? s.ruleset_character : {}) as Record<string, unknown>
    const res = (rc.resources && typeof rc.resources === 'object' ? rc.resources : {}) as Record<string, unknown>
    const eq = (rc.equipment && typeof rc.equipment === 'object' ? rc.equipment : {}) as Record<string, unknown>
    const ab = (rc.abilities && typeof rc.abilities === 'object'
      ? rc.abilities
      : (s.attributes && typeof s.attributes === 'object' ? s.attributes : {})) as Record<string, unknown>
    return [
      props.player?.user_id,
      s.ruleset_revision,
      res.hp ?? s.hp,
      res.max_hp ?? s.max_hp,
      res.temp_hp ?? s.temp_hp,
      eq.coins_gp ?? s.gold,
      ...ABILITY_KEYS.map(key => ab[key] ?? ab[key.toUpperCase()]),
    ] as const
  },
  syncFromPlayer,
  { immediate: true },
)

function bumpHp(delta: number) {
  const cur = Number(hp.value)
  const max = Math.max(1, Number(maxHp.value) || 1)
  const base = Number.isFinite(cur) ? cur : 0
  hp.value = Math.max(0, Math.min(max, base + delta))
}

function parseNumeric(value: string | number, fallback = 0): number {
  if (typeof value === 'number') return Number.isFinite(value) ? value : fallback
  // Keep non-numeric drafts ('' / '1.') instead of coercing to the fallback so
  // controlled DfInput fields do not rewrite themselves while typing; payload
  // normalization happens in applyAdjustment.
  const parsed = parseFloat(value)
  return (Number.isNaN(parsed) ? value : parsed) as unknown as number
}

function setHp(value: string | number) {
  hp.value = parseNumeric(value)
}

function setMaxHp(value: string | number) {
  maxHp.value = parseNumeric(value, 1)
}

function setTempHp(value: string | number) {
  tempHp.value = parseNumeric(value)
}

function setGold(value: string | number) {
  gold.value = parseNumeric(value)
}

function setAbility(key: string, value: string | number) {
  abilities.value[key] = parseNumeric(value, 1)
  abilitiesDirty.value = true
}

function normalizeAbility(raw: number): number {
  // Empty drafts ('') fall back to 1 on save; a real 0 must be preserved.
  const text = String(raw).trim()
  if (text === '') return 1
  const parsed = Number(text)
  return Number.isFinite(parsed) ? Math.round(parsed) : 1
}

async function applyAdjustment(fullHeal = false) {
  if (busy.value) return
  busy.value = true
  try {
    const payload: Record<string, unknown> = fullHeal
      ? { full_heal: true }
      : {
          max_hp: Math.max(1, Math.round(Number(maxHp.value) || 1)),
          hp: Math.max(0, Math.min(Math.max(1, Math.round(Number(maxHp.value) || 1)), Math.round(Number(hp.value) || 0))),
          temp_hp: Math.max(0, Math.round(Number(tempHp.value) || 0)),
          gold: Math.max(0, Math.round(Number(gold.value) || 0)),
          ...(abilitiesDirty.value
            ? { abilities: Object.fromEntries(ABILITY_KEYS.map(key => [key, normalizeAbility(abilities.value[key])])) }
            : {}),
        }
    const res = await gamesApi.gmAdjustCharacter(props.gameKey, props.player.user_id, payload)
    if (res?.ok === false) throw new Error(res.error || t('requestFailed'))
    toast.success(t('gmAdjustSaved'))
    emit('applied')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section
    class="rounded-2xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/25 p-4 space-y-3.5"
    data-testid="gm-authoritative-adjust-panel"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="space-y-0.5">
        <strong class="text-xs font-bold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
          <ShieldAlert class="h-4 w-4" />
          <span>{{ t('gmAdjustTitle') }}</span>
        </strong>
        <p class="text-[11px] text-[var(--text-secondary)]">{{ t('gmAdjustSubtitle') }}</p>
      </div>
      <DfButton size="xs" variant="outline" :loading="busy" @click="applyAdjustment(true)">
        <HeartPulse class="h-3.5 w-3.5 text-[var(--success)]" />
        <span>{{ t('gmAdjustFullHeal') }}</span>
      </DfButton>
    </div>

    <!-- Vitals & Currency Grid -->
    <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
      <DfField for-id="gm-adjust-hp" class="space-y-1">
        <template #default="{ id }">
          <label :for="id" class="text-[11px] text-[var(--text-muted)] inline-flex items-center gap-1">
            <Heart class="h-3 w-3 text-[var(--danger)]" />HP
          </label>
          <DfInput
            :id="id"
            :model-value="hp"
            type="number"
            min="0"
            :max="maxHp"
            class="h-8 rounded-lg bg-[var(--bg-surface-1)] px-2 font-mono text-xs"
            @update:model-value="setHp"
          />
        </template>
      </DfField>
      <DfField for-id="gm-adjust-max-hp" class="space-y-1">
        <template #default="{ id }">
          <label :for="id" class="text-[11px] text-[var(--text-muted)]">{{ t('maxHpLabel') }}</label>
          <DfInput
            :id="id"
            :model-value="maxHp"
            type="number"
            min="1"
            max="9999"
            class="h-8 rounded-lg bg-[var(--bg-surface-1)] px-2 font-mono text-xs"
            @update:model-value="setMaxHp"
          />
        </template>
      </DfField>
      <DfField for-id="gm-adjust-temp-hp" class="space-y-1">
        <template #default="{ id }">
          <label :for="id" class="text-[11px] text-[var(--text-muted)]">{{ t('dossierTempHp') }}</label>
          <DfInput
            :id="id"
            :model-value="tempHp"
            type="number"
            min="0"
            max="9999"
            class="h-8 rounded-lg bg-[var(--bg-surface-1)] px-2 font-mono text-xs"
            @update:model-value="setTempHp"
          />
        </template>
      </DfField>
      <DfField for-id="gm-adjust-gold" class="space-y-1">
        <template #default="{ id }">
          <label :for="id" class="text-[11px] text-[var(--text-muted)] inline-flex items-center gap-1">
            <Coins class="h-3 w-3 text-[var(--accent-strong)]" />{{ t('gmAdjustGold') }}
          </label>
          <DfInput
            :id="id"
            :model-value="gold"
            type="number"
            min="0"
            class="h-8 rounded-lg bg-[var(--bg-surface-1)] px-2 font-mono text-xs"
            @update:model-value="setGold"
          />
        </template>
      </DfField>
    </div>

    <!-- Quick HP Delta Chips -->
    <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
      <span class="text-[var(--text-muted)]">{{ t('gmAdjustQuickHp') }}</span>
      <button
        v-for="delta in [-10, -5, -1, 1, 5, 10]"
        :key="delta"
        type="button"
        class="h-6 px-2 rounded-md border font-mono cursor-pointer transition-colors"
        :class="delta < 0
          ? 'border-[var(--danger)]/35 bg-[var(--danger-soft)]/50 text-[var(--danger)] hover:bg-[var(--danger-soft)]'
          : 'border-[var(--success)]/35 bg-[var(--success-soft)]/50 text-[var(--success)] hover:bg-[var(--success-soft)]'"
        @click="bumpHp(delta)"
      >
        {{ delta > 0 ? `+${delta}` : delta }}
      </button>
    </div>

    <!-- Core Abilities Override (Engine recalculates derived stats on save) -->
    <div class="space-y-1.5 pt-1 border-t border-[var(--border-subtle)]">
      <div class="flex items-center justify-between text-[11px]">
        <span class="font-semibold text-[var(--text-secondary)] inline-flex items-center gap-1">
          <SlidersHorizontal class="h-3 w-3 text-[var(--accent-strong)]" />
          {{ t('attributes') }}
        </span>
        <span class="text-[var(--text-muted)]">{{ t('gmAdjustDerivedHint') }}</span>
      </div>
      <div class="grid grid-cols-3 sm:grid-cols-6 gap-2">
        <DfField v-for="key in ABILITY_KEYS" :key="key" :for-id="`gm-adjust-ability-${key}`" class="space-y-1">
          <template #default="{ id }">
            <label :for="id" class="block text-[10.5px] font-medium text-[var(--text-muted)] text-center">
              {{ localizeAttrKey(key, t) }}
            </label>
            <DfInput
              :id="id"
              :model-value="abilities[key]"
              type="number"
              min="1"
              max="30"
              class="h-8 rounded-lg bg-[var(--bg-surface-1)] px-1 text-center font-mono text-xs"
              @update:model-value="setAbility(key, $event)"
            />
          </template>
        </DfField>
      </div>
    </div>

    <div class="flex justify-end">
      <DfButton size="xs" variant="primary" :loading="busy" data-testid="gm-adjust-apply-btn" @click="applyAdjustment(false)">
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ t('gmAdjustApplyBtn') }}</span>
      </DfButton>
    </div>
  </section>
</template>
