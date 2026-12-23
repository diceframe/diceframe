<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ArrowUpCircle, Check, Flame, Heart, Minus, Plus, Shield, Sparkles, Wand2, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { errorMessage } from '@/api/client'
import { rulesetGameplayApi, type JsonRecord, type RestSubmissionOptions } from '@/api/modules/rulesetGameplay'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import AdvancementWorkbenchHost from './workbench/components/AdvancementWorkbenchHost.vue'
import BookOfShadowsField, { type BookOfShadowsSpec } from './BookOfShadowsField.vue'

const props = defineProps<{
  gameKey: string
  players: PlayerSeat[]
  activeUserId: string
  ruleId?: string
}>()

const emit = defineEmits<{ refresh: [] }>()

const { t } = useAppLocale()
const toast = useToastStore()

const targetUid = ref('')
const busy = ref(false)
const loading = ref(false)
const restType = ref<'short' | 'long'>('short')
const advModalOpen = ref(false)

const restOptionsRes = ref<JsonRecord | null>(null)
const ritualOptionsRes = ref<JsonRecord | null>(null)
const spellOptionsRes = ref<JsonRecord | null>(null)

// Multi-die Hit Dice spending map (short rest)
const hitDiceSpend = reactive<Record<string, number>>({})
// Short-rest recovery state
const recoverySlots = ref<Record<string, Record<number, number>>>({})
const recoveryPoints = ref<Record<string, number>>({})
// Long-rest spell prep, terrain, free-cast, Book of Shadows
const preparedDraft = ref<string[]>([])
const cantripDraft = ref<string[]>([])
const landTerrain = ref('')
const studySlotId = ref('')
const studySpellRef = ref('')
const bookCantrips = ref<string[]>([])
const bookRituals = ref<string[]>([])

const playerOptions = computed(() => (
  props.players.map(p => ({ value: p.user_id, label: String(p.character_name || p.name || p.user_id) }))
))
const activePlayer = computed(() => (
  props.players.find(p => p.user_id === targetUid.value) || props.players[0] || null
))
const sheet = computed<JsonRecord>(() => (activePlayer.value?.character_sheet || {}) as JsonRecord)
const canonical = computed<JsonRecord>(() => {
  const rc = sheet.value.ruleset_character
  return rc && typeof rc === 'object' ? (rc as JsonRecord) : {}
})
const canAdvance = computed(() => Boolean(sheet.value.ruleset_character))
const resources = computed<JsonRecord>(() => {
  const r = canonical.value.resources
  return r && typeof r === 'object' ? (r as JsonRecord) : {}
})

const hpVal = computed(() => Number(resources.value.hp ?? sheet.value.hp ?? 0))
const maxHpVal = computed(() => Number(resources.value.max_hp ?? sheet.value.max_hp ?? 0))
const acVal = computed(() => resources.value.armor_class ?? sheet.value.ac ?? sheet.value.armor_class)
const levelVal = computed(() => Number(canonical.value.level ?? sheet.value.level ?? 1))
const sheetRevision = computed(() => Number(sheet.value.ruleset_revision ?? restOptionsRes.value?.revision ?? 0))

const hitDiceRows = computed(() => {
  const raw = (resources.value.hit_dice as Record<string, unknown> | undefined) || {}
  return Object.entries(raw)
    .map(([die, val]) => ({ die, available: Math.max(0, Number(val || 0)) }))
    .filter(row => row.available > 0)
})

const restOpts = computed<JsonRecord>(() => {
  const inner = restOptionsRes.value?.rest_options
  return inner && typeof inner === 'object' ? (inner as JsonRecord) : (restOptionsRes.value || {})
})

const spellInfo = computed<JsonRecord | null>(() => {
  const inner = spellOptionsRes.value?.spells
  return inner && typeof inner === 'object' ? (inner as JsonRecord) : null
})

const spellSlotPills = computed(() => {
  const raw = (spellOptionsRes.value?.slots || resources.value.spell_slots || sheet.value.spell_slots) as Record<string, unknown> | undefined
  if (!raw || typeof raw !== 'object') return []
  return Object.entries(raw)
    .map(([lvl, val]) => {
      if (val && typeof val === 'object') {
        const rec = val as JsonRecord
        return { level: lvl, current: Number(rec.current ?? rec.remaining ?? 0), max: Number(rec.max ?? rec.total ?? 0) }
      }
      const n = Number(val)
      return Number.isFinite(n) ? { level: lvl, current: n, max: n } : null
    })
    .filter((x): x is { level: string; current: number; max: number } => Boolean(x && x.max > 0))
})

const ritualList = computed<JsonRecord[]>(() => {
  const raw = ritualOptionsRes.value?.rituals || ritualOptionsRes.value?.options || ritualOptionsRes.value?.items
  return Array.isArray(raw) ? (raw as JsonRecord[]) : []
})
const restBlockers = computed<string[]>(() => {
  const raw = restOptionsRes.value?.blockers || restOptionsRes.value?.reasons
  return Array.isArray(raw) ? raw.map(String) : []
})
const restPendingApproval = computed(() => Boolean(
  restOptionsRes.value?.awaiting_approval
  || (restOptionsRes.value?.session as JsonRecord | undefined)?.awaiting_approval,
))

// Long-rest spell prep validation
const preparedCapacity = computed(() => Number(spellInfo.value?.prepared_capacity || 0))
const preparedCandidates = computed<Array<{ ref: string; name: string; level?: number }>>(() => (
  Array.isArray(spellInfo.value?.leveled_candidates)
    ? (spellInfo.value.leveled_candidates as Array<{ ref: string; name: string; level?: number }>)
    : []
))
const originalPrepared = computed(() => new Set<string>(
  Array.isArray(spellInfo.value?.prepared_spell_refs) ? (spellInfo.value.prepared_spell_refs as string[]) : [],
))
const swapLimit = computed(() => spellInfo.value?.prepared_swap_limit)
const removedOldCount = computed(() => [...originalPrepared.value].filter(r => !preparedDraft.value.includes(r)).length)
const swapLeft = computed(() => {
  if (swapLimit.value === 'any' || swapLimit.value === undefined) return Infinity
  return Math.max(0, Number(swapLimit.value) - removedOldCount.value)
})
const preparedChanged = computed(() => {
  const orig = [...originalPrepared.value].sort().join(',')
  const cur = [...preparedDraft.value].sort().join(',')
  return orig !== cur
})
const preparedValid = computed(() => (
  !preparedChanged.value
  || (preparedCapacity.value === 0 || preparedDraft.value.length === preparedCapacity.value)
))

// Book of Shadows (#1162) & Land terrain
const bookField = computed<BookOfShadowsSpec | null>(() => (
  restOpts.value.book_of_shadows && typeof restOpts.value.book_of_shadows === 'object'
    ? (restOpts.value.book_of_shadows as BookOfShadowsSpec)
    : null
))
const bookComplete = computed(() => Boolean(
  bookField.value
  && bookCantrips.value.length === bookField.value.cantrip_count
  && bookRituals.value.length === bookField.value.ritual_count,
))
const bookPartial = computed(() => Boolean(
  bookField.value && !bookComplete.value && (bookCantrips.value.length > 0 || bookRituals.value.length > 0),
))
const terrainSpec = computed<JsonRecord | null>(() => (
  restOpts.value.land_terrain && typeof restOpts.value.land_terrain === 'object'
    ? (restOpts.value.land_terrain as JsonRecord)
    : null
))
const shortRecoveryRows = computed<JsonRecord[]>(() => (
  Array.isArray(restOpts.value.short_recovery) ? (restOpts.value.short_recovery as JsonRecord[]) : []
))

const canSubmitRest = computed(() => {
  if (busy.value || loading.value) return false
  if (restType.value === 'long') {
    if (terrainSpec.value?.required && !landTerrain.value) return false
    if (bookPartial.value) return false
    if (!preparedValid.value) return false
  }
  return true
})

function stepHitDie(die: string, max: number, delta: number): void {
  const cur = Math.max(0, Math.floor(Number(hitDiceSpend[die] || 0)))
  hitDiceSpend[die] = Math.max(0, Math.min(max, cur + delta))
}

function togglePrepared(refId: string): void {
  const idx = preparedDraft.value.indexOf(refId)
  if (idx >= 0) {
    if (originalPrepared.value.has(refId) && swapLeft.value < 1) return
    preparedDraft.value = preparedDraft.value.filter(r => r !== refId)
    return
  }
  if (preparedCapacity.value > 0 && preparedDraft.value.length >= preparedCapacity.value) return
  preparedDraft.value = [...preparedDraft.value, refId]
}

async function loadData(): Promise<void> {
  if (!props.gameKey) return
  if (!targetUid.value) targetUid.value = props.activeUserId || props.players[0]?.user_id || ''
  if (!targetUid.value) return
  loading.value = true
  try {
    const [ro, rit, sp] = await Promise.all([
      rulesetGameplayApi.restOptions(props.gameKey, targetUid.value).catch(() => null),
      rulesetGameplayApi.ritualOptions(props.gameKey, targetUid.value).catch(() => null),
      rulesetGameplayApi.spellOptions(props.gameKey, targetUid.value).catch(() => null),
    ])
    restOptionsRes.value = ro
    ritualOptionsRes.value = rit
    spellOptionsRes.value = sp
    preparedDraft.value = Array.isArray(spellInfo.value?.prepared_spell_refs)
      ? [...(spellInfo.value.prepared_spell_refs as string[])]
      : []
    cantripDraft.value = Array.isArray(spellInfo.value?.cantrip_refs)
      ? [...(spellInfo.value.cantrip_refs as string[])]
      : []
    landTerrain.value = String(terrainSpec.value?.current || '')
    for (const row of hitDiceRows.value) {
      if (hitDiceSpend[row.die] === undefined) hitDiceSpend[row.die] = 0
    }
  } finally {
    loading.value = false
  }
}

async function submitRest(): Promise<void> {
  if (!props.gameKey || !targetUid.value || !canSubmitRest.value) return
  busy.value = true
  try {
    const spend = Object.fromEntries(
      hitDiceRows.value
        .map(row => [row.die, Math.max(0, Math.min(row.available, Math.floor(Number(hitDiceSpend[row.die] || 0))))])
        .filter(([, count]) => Number(count) > 0),
    ) as Record<string, number>

    const isLong = restType.value === 'long'
    const recovery: Record<string, { slots?: Record<string, number>; points?: number }> = {}
    if (!isLong) {
      for (const item of shortRecoveryRows.value) {
        const rid = String(item.resource_id || '')
        if (!rid) continue
        if (item.mode === 'points') {
          const pts = Math.max(0, Math.floor(Number(recoveryPoints.value[rid] || 0)))
          if (pts > 0) recovery[rid] = { points: pts }
        } else {
          const picked = recoverySlots.value[rid] || {}
          const slots: Record<string, number> = {}
          for (const [lvl, count] of Object.entries(picked)) {
            const n = Math.max(0, Math.floor(Number(count || 0)))
            if (n > 0) slots[lvl] = n
          }
          if (Object.keys(slots).length) recovery[rid] = { slots }
        }
      }
    }

    const freeCast: Record<string, string> = {}
    if (isLong && studySlotId.value && studySpellRef.value) {
      freeCast[studySlotId.value] = studySpellRef.value
    }

    const options: RestSubmissionOptions | null = (
      preparedChanged.value || isLong || Object.keys(recovery).length > 0 || bookComplete.value
    )
      ? {
          ...(isLong && preparedChanged.value ? { preparedSpells: { prepared_spell_refs: [...preparedDraft.value] } } : {}),
          ...(isLong && landTerrain.value ? { landTerrain: landTerrain.value } : {}),
          ...(isLong && Object.keys(freeCast).length ? { freeCast } : {}),
          ...(Object.keys(recovery).length ? { recovery } : {}),
          ...(bookComplete.value ? { bookOfShadows: { cantrips: [...bookCantrips.value], rituals: [...bookRituals.value] } } : {}),
        }
      : null

    await rulesetGameplayApi.submitRest(
      props.gameKey,
      targetUid.value,
      restType.value,
      spend,
      sheetRevision.value,
      `rest-${Date.now()}`,
      options,
    )
    toast.success(t('saved'))
    await loadData()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function decideRest(approve: boolean): Promise<void> {
  if (!props.gameKey || busy.value) return
  busy.value = true
  try {
    await rulesetGameplayApi.decideRest(props.gameKey, approve, `rest-dec-${Date.now()}`)
    toast.success(t('saved'))
    await loadData()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function performRitual(rit: JsonRecord): Promise<void> {
  if (!props.gameKey || !targetUid.value || busy.value) return
  busy.value = true
  try {
    await rulesetGameplayApi.performRitual(props.gameKey, targetUid.value, {
      resource_id: String(rit.resource_id || rit.id || ''),
      expected_revision: Number(ritualOptionsRes.value?.revision ?? 0),
      operation_id: `ritual-${Date.now()}`,
    })
    toast.success(t('saved'))
    await loadData()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

watch(() => [props.gameKey, props.activeUserId, props.players.length], () => { void loadData() }, { immediate: true })
watch(targetUid, () => { void loadData() })
</script>

<template>
  <div class="space-y-4">
    <!-- Character Selector & Live Status Banner -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="w-56"><DfSelect v-model="targetUid" :options="playerOptions" /></div>
        <div v-if="activePlayer" class="flex flex-wrap items-center gap-2 text-xs">
          <span class="px-2.5 py-1 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold">Lv.{{ levelVal }}</span>
          <span v-if="maxHpVal > 0" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono">
            <Heart class="h-3 w-3 text-[var(--danger)]" />
            <span>{{ hpVal }}/{{ maxHpVal }}</span>
          </span>
          <span v-if="acVal !== undefined" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono">
            <Shield class="h-3 w-3 text-[var(--accent-strong)]" />
            <span>AC {{ acVal }}</span>
          </span>
        </div>
      </div>

      <div v-if="spellSlotPills.length" class="flex flex-wrap items-center gap-1.5 pt-2 border-t border-[var(--border-subtle)]">
        <Wand2 class="h-3.5 w-3.5 text-[var(--accent-strong)] mr-1" />
        <span v-for="slot in spellSlotPills" :key="slot.level" class="px-2 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] font-mono text-[var(--text-secondary)]">
          L{{ slot.level }}: {{ slot.current }}/{{ slot.max }}
        </span>
      </div>
    </div>

    <!-- Pending Party Rest Approval Banner -->
    <div v-if="restPendingApproval" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)] px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-xs">
      <span class="font-semibold text-[var(--accent-strong)]">{{ t('rulesetTabRestAdv') }}</span>
      <div class="flex gap-1.5">
        <DfButton size="xs" variant="primary" :loading="busy" @click="decideRest(true)"><Check class="h-3.5 w-3.5" /><span>{{ t('rulesetRestApprove') }}</span></DfButton>
        <DfButton size="xs" variant="danger" :loading="busy" @click="decideRest(false)"><X class="h-3.5 w-3.5" /><span>{{ t('rulesetRestReject') }}</span></DfButton>
      </div>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <!-- Short / Long Rest Card -->
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <Flame class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('rulesetRestShort') }} / {{ t('rulesetRestLong') }}</span>
          </div>
          <div class="flex gap-1">
            <button type="button" class="px-2.5 h-7 rounded-md text-xs cursor-pointer" :class="restType === 'short' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="restType = 'short'">
              {{ t('rulesetRestShort') }}
            </button>
            <button type="button" class="px-2.5 h-7 rounded-md text-xs cursor-pointer" :class="restType === 'long' ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'text-[var(--text-muted)]'" @click="restType = 'long'">
              {{ t('rulesetRestLong') }}
            </button>
          </div>
        </div>

        <div v-if="restBlockers.length" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)] space-y-0.5">
          <p v-for="(b, idx) in restBlockers" :key="idx">{{ b }}</p>
        </div>

        <!-- Multi-Die Hit Dice Selector (Short Rest) -->
        <div v-if="restType === 'short' && hitDiceRows.length" class="space-y-2 text-xs">
          <div class="font-medium text-[var(--text-muted)]">{{ t('rulesetHitDiceLabel') }}</div>
          <div class="grid grid-cols-2 gap-2">
            <div v-for="row in hitDiceRows" :key="row.die" class="flex items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-2.5 py-1.5">
              <span class="font-mono font-semibold text-[var(--text-primary)]">{{ row.die }} ({{ row.available }})</span>
              <div class="flex items-center gap-1">
                <button type="button" :data-testid="`hit-die-dec-${row.die}`" class="h-6 w-6 inline-grid place-items-center rounded border border-[var(--border-subtle)] cursor-pointer" :aria-label="t('rulesetHitDieDecrease', { die: row.die })" @click="stepHitDie(row.die, row.available, -1)"><Minus class="h-3 w-3" /></button>
                <span class="w-6 text-center font-mono">{{ hitDiceSpend[row.die] || 0 }}</span>
                <button type="button" :data-testid="`hit-die-inc-${row.die}`" class="h-6 w-6 inline-grid place-items-center rounded border border-[var(--border-subtle)] cursor-pointer" :aria-label="t('rulesetHitDieIncrease', { die: row.die })" @click="stepHitDie(row.die, row.available, 1)"><Plus class="h-3 w-3" /></button>
              </div>
            </div>
          </div>
        </div>

        <!-- Long Rest: Land Terrain -->
        <label v-if="restType === 'long' && terrainSpec" class="block text-xs text-[var(--text-muted)] space-y-1">
          <span>{{ t('restLandTerrainLabel') }}</span>
          <select v-model="landTerrain" class="w-full h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs">
            <option value="">{{ t('advChoosePlaceholder') }}</option>
            <option v-for="opt in ((terrainSpec.options as JsonRecord[]) || [])" :key="String(opt.id || opt.value)" :value="String(opt.id || opt.value)">
              {{ opt.name || opt.id }}
            </option>
          </select>
        </label>

        <!-- Long Rest: Book of Shadows (#1162) -->
        <BookOfShadowsField
          v-if="restType === 'long' && bookField"
          v-model:cantrips="bookCantrips"
          v-model:rituals="bookRituals"
          :field="bookField"
        />

        <!-- Long Rest: Spell Preparation Editor -->
        <div v-if="restType === 'long' && preparedCandidates.length" class="space-y-2 text-xs pt-2 border-t border-[var(--border-subtle)]">
          <div class="flex items-center justify-between gap-2">
            <strong class="text-[var(--text-primary)]">{{ t('restSpellPrepTitle') }}</strong>
            <span class="font-mono text-[11px]" :class="preparedValid ? 'text-[var(--accent-strong)]' : 'text-[var(--danger)]'">
              {{ preparedDraft.length }} / {{ preparedCapacity }}
            </span>
          </div>
          <div class="flex flex-wrap gap-1.5 max-h-40 overflow-y-auto">
            <button
              v-for="sp in preparedCandidates"
              :key="sp.ref"
              type="button"
              class="px-2.5 py-1 rounded-full border text-xs cursor-pointer transition-colors"
              :class="preparedDraft.includes(sp.ref)
                ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)]'"
              @click="togglePrepared(sp.ref)"
            >
              {{ sp.name }}<template v-if="sp.level"> (L{{ sp.level }})</template>
            </button>
          </div>
        </div>

        <DfButton size="xs" variant="primary" :disabled="!canSubmitRest" :loading="busy || loading" @click="submitRest">
          <Flame class="h-3.5 w-3.5" />
          <span>{{ restType === 'short' ? t('rulesetRestShort') : t('rulesetRestLong') }}</span>
        </DfButton>

        <!-- Rituals -->
        <div v-if="ritualList.length" class="pt-3 border-t border-[var(--border-subtle)] space-y-2">
          <div class="text-[11px] font-semibold text-[var(--text-muted)]">{{ t('rulesetRitualsTitle') }}</div>
          <div v-for="(rit, idx) in ritualList" :key="idx" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-3 py-2 flex items-center justify-between gap-2 text-xs">
            <div class="min-w-0">
              <div class="font-medium text-[var(--text-primary)] truncate">{{ rit.name || rit.label || rit.resource_id }}</div>
              <div v-if="rit.summary || rit.duration" class="text-[10.5px] text-[var(--text-muted)] truncate">{{ rit.summary || rit.duration }}</div>
            </div>
            <DfButton size="xs" variant="outline" :loading="busy" @click="performRitual(rit)">{{ t('rulesetPerformRitual') }}</DfButton>
          </div>
        </div>
      </div>

      <!-- Interactive Requirements-Driven Character Advancement -->
      <div v-if="canAdvance" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <ArrowUpCircle class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('rulesetAdvApply') }}</span>
          </div>
          <span class="text-[11px] font-mono text-[var(--text-muted)]">Lv.{{ levelVal }} → {{ levelVal + 1 }}</span>
        </div>
        <p class="text-xs text-[var(--text-secondary)] leading-relaxed">{{ t('advLaunchHint') }}</p>
        <DfButton size="sm" variant="primary" :disabled="!targetUid || busy" data-testid="open-advancement-modal" @click="advModalOpen = true">
          <Sparkles class="h-3.5 w-3.5" />
          <span>{{ t('advOpenModalBtn') }}</span>
        </DfButton>
      </div>
    </div>

    <AdvancementWorkbenchHost
      v-model:open="advModalOpen"
      :character="sheet"
      :rule-id="ruleId || ''"
      :game-key="gameKey"
      :user-id="targetUid"
      @applied="loadData(); emit('refresh')"
    />
  </div>
</template>

<style scoped>
</style>
