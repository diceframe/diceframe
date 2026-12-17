<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowUpCircle, Check, Flame, Heart, Shield, Sparkles, Wand2, X } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { errorMessage } from '@/api/client'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { rulesetsApi, type JsonRecord } from './api'

const props = defineProps<{
  gameKey: string
  players: PlayerSeat[]
  activeUserId: string
}>()

const emit = defineEmits<{ refresh: [] }>()

const { t } = useAppLocale()
const toast = useToastStore()

const targetUid = ref('')
const busy = ref(false)
const loading = ref(false)
const hitDiceCount = ref(1)
const restOptions = ref<JsonRecord | null>(null)
const ritualOptions = ref<JsonRecord | null>(null)
const spellOptions = ref<JsonRecord | null>(null)
const advPreview = ref<JsonRecord | null>(null)

const playerOptions = computed(() =>
  props.players.map(p => ({ value: p.user_id, label: String(p.character_name || p.name || p.user_id) })),
)

const activePlayer = computed(() =>
  props.players.find(p => p.user_id === targetUid.value) || props.players[0] || null,
)

const sheet = computed<JsonRecord>(() => (activePlayer.value?.character_sheet || {}) as JsonRecord)
const canonical = computed<JsonRecord>(() => {
  const rc = sheet.value.ruleset_character
  return rc && typeof rc === 'object' ? (rc as JsonRecord) : {}
})
const resources = computed<JsonRecord>(() => {
  const r = canonical.value.resources
  return r && typeof r === 'object' ? (r as JsonRecord) : {}
})

const hpVal = computed(() => Number(resources.value.hp ?? sheet.value.hp ?? 0))
const maxHpVal = computed(() => Number(resources.value.max_hp ?? sheet.value.max_hp ?? 0))
const acVal = computed(() => resources.value.armor_class ?? sheet.value.ac ?? sheet.value.armor_class)
const levelVal = computed(() => Number(canonical.value.level ?? sheet.value.level ?? 1))

const spellSlotPills = computed<Array<{ level: string; current: number; max: number }>>(() => {
  const raw = (spellOptions.value?.slots || resources.value.spell_slots || sheet.value.spell_slots) as Record<string, unknown> | undefined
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
  const raw = ritualOptions.value?.rituals || ritualOptions.value?.options || ritualOptions.value?.items
  return Array.isArray(raw) ? (raw as JsonRecord[]) : []
})

const restBlockers = computed<string[]>(() => {
  const raw = restOptions.value?.blockers || restOptions.value?.reasons
  return Array.isArray(raw) ? raw.map(String) : []
})

const restPendingApproval = computed(() => Boolean(restOptions.value?.awaiting_approval || (restOptions.value?.session as JsonRecord | undefined)?.awaiting_approval))

const advSummary = computed(() => {
  const p = advPreview.value
  if (!p) return null
  const preview = (p.preview && typeof p.preview === 'object' ? p.preview : p) as JsonRecord
  const changes = Array.isArray(preview.changes) ? (preview.changes as JsonRecord[]) : []
  const gainedFeatures = Array.isArray(preview.gained_features) ? preview.gained_features.map(x => typeof x === 'string' ? x : String((x as JsonRecord).name || (x as JsonRecord).id || '')) : []
  const errors = Array.isArray(preview.errors || p.errors) ? ((preview.errors || p.errors) as unknown[]).map(String) : []
  return {
    targetLevel: preview.target_level ?? preview.next_level ?? levelVal.value + 1,
    hpGain: preview.hp_gain ?? preview.hp_delta,
    gainedFeatures,
    changes,
    errors,
    ready: Boolean(p.ok !== false && errors.length === 0),
  }
})

async function loadData() {
  if (!props.gameKey) return
  if (!targetUid.value) targetUid.value = props.activeUserId || props.players[0]?.user_id || ''
  if (!targetUid.value) return
  loading.value = true
  try {
    const [ro, rit, sp] = await Promise.all([
      rulesetsApi.restOptions(props.gameKey, targetUid.value).catch(() => null),
      rulesetsApi.ritualOptions(props.gameKey, targetUid.value).catch(() => null),
      rulesetsApi.spellOptions(props.gameKey, targetUid.value).catch(() => null),
    ])
    restOptions.value = ro
    ritualOptions.value = rit
    spellOptions.value = sp
  } finally {
    loading.value = false
  }
}

async function submitRest(kind: 'short' | 'long') {
  if (!props.gameKey || !targetUid.value || busy.value) return
  busy.value = true
  try {
    const rev = Number(restOptions.value?.revision ?? restOptions.value?.expected_revision ?? 0)
    const rawHd = resources.value.hit_dice
    const dieKey: string = (rawHd && typeof rawHd === 'object' ? Object.keys(rawHd as Record<string, unknown>)[0] : '') || 'd8'
    await rulesetsApi.submitRest(props.gameKey, targetUid.value, {
      rest: kind,
      hit_dice: kind === 'short' && hitDiceCount.value > 0 ? { [dieKey]: hitDiceCount.value } : {},
      expected_revision: rev,
      operation_id: `rest-${Date.now()}`,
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

async function decideRest(approve: boolean) {
  if (!props.gameKey || busy.value) return
  busy.value = true
  try {
    await rulesetsApi.decideRest(props.gameKey, approve, `rest-dec-${Date.now()}`)
    toast.success(t('saved'))
    await loadData()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function performRitual(rit: JsonRecord) {
  if (!props.gameKey || !targetUid.value || busy.value) return
  busy.value = true
  try {
    await rulesetsApi.performRitual(props.gameKey, targetUid.value, {
      resource_id: String(rit.resource_id || rit.id || ''),
      expected_revision: Number(ritualOptions.value?.revision ?? 0),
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

async function previewAdvancement() {
  if (!props.gameKey || !targetUid.value || busy.value) return
  busy.value = true
  try {
    advPreview.value = await rulesetsApi.advancementPreview(props.gameKey, targetUid.value, {})
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function applyAdvancement() {
  if (!props.gameKey || !targetUid.value || busy.value) return
  busy.value = true
  try {
    await rulesetsApi.advancementApply(props.gameKey, targetUid.value, {
      choices: {},
      expected_revision: Number(advPreview.value?.revision ?? advPreview.value?.expected_revision ?? 0),
      operation_id: `adv-${Date.now()}`,
    })
    toast.success(t('saved'))
    advPreview.value = null
    await loadData()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

watch(() => [props.gameKey, props.activeUserId, props.players.length], () => { void loadData() }, { immediate: true })
watch(targetUid, () => { advPreview.value = null; void loadData() })
</script>

<template>
  <div class="space-y-4">
    <!-- Character Selector & Live Status Banner -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="w-56">
          <DfSelect v-model="targetUid" :options="playerOptions" />
        </div>
        <div v-if="activePlayer" class="flex flex-wrap items-center gap-2 text-xs">
          <span class="px-2.5 py-1 rounded-full bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold">
            Lv.{{ levelVal }}
          </span>
          <span v-if="sheet.race || sheet.class" class="text-[var(--text-secondary)]">
            {{ [sheet.race, sheet.class].filter(Boolean).join(' · ') }}
          </span>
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

      <!-- Spell Slots & Resource Strip -->
      <div v-if="spellSlotPills.length" class="flex flex-wrap items-center gap-1.5 pt-2 border-t border-[var(--border-subtle)]">
        <span class="inline-flex items-center gap-1 text-[11px] text-[var(--text-muted)] mr-1">
          <Wand2 class="h-3 w-3 text-[var(--accent-strong)]" />
        </span>
        <span
          v-for="slot in spellSlotPills"
          :key="slot.level"
          class="px-2 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[11px] font-mono text-[var(--text-secondary)]"
        >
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

    <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
      <!-- Short / Long Rest & Rituals -->
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
        <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
          <Flame class="h-4 w-4 text-[var(--accent-strong)]" />
          <span>{{ t('rulesetRestShort') }} / {{ t('rulesetRestLong') }}</span>
        </div>

        <div v-if="restBlockers.length" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-[11.5px] text-[var(--danger)] space-y-0.5">
          <p v-for="(b, idx) in restBlockers" :key="idx">{{ b }}</p>
        </div>

        <div class="flex items-center gap-2 text-xs">
          <span class="text-[var(--text-muted)]">{{ t('rulesetHitDiceLabel') }}:</span>
          <input
            v-model.number="hitDiceCount"
            type="number"
            min="0"
            max="20"
            class="w-20 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 text-xs font-mono"
          >
        </div>
        <div class="flex flex-wrap gap-2">
          <DfButton size="xs" variant="outline" :loading="busy || loading" @click="submitRest('short')">{{ t('rulesetRestShort') }}</DfButton>
          <DfButton size="xs" variant="primary" :loading="busy || loading" @click="submitRest('long')">{{ t('rulesetRestLong') }}</DfButton>
          <DfButton v-if="!restPendingApproval" size="xs" variant="ghost" :loading="busy" @click="decideRest(true)">{{ t('rulesetRestApprove') }}</DfButton>
        </div>

        <div v-if="ritualList.length" class="pt-3 border-t border-[var(--border-subtle)] space-y-2">
          <div class="text-[11px] font-semibold text-[var(--text-muted)]">{{ t('rulesetRitualsTitle') }}</div>
          <div
            v-for="(rit, idx) in ritualList"
            :key="idx"
            class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-3 py-2 flex items-center justify-between gap-2 text-xs"
          >
            <div class="min-w-0">
              <div class="font-medium text-[var(--text-primary)] truncate">{{ rit.name || rit.label || rit.resource_id }}</div>
              <div v-if="rit.summary || rit.duration" class="text-[10.5px] text-[var(--text-muted)] truncate">{{ rit.summary || rit.duration }}</div>
            </div>
            <DfButton size="xs" variant="outline" :loading="busy" @click="performRitual(rit)">{{ t('rulesetPerformRitual') }}</DfButton>
          </div>
        </div>
      </div>

      <!-- Character Advancement -->
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 space-y-3">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-primary)]">
            <ArrowUpCircle class="h-4 w-4 text-[var(--accent-strong)]" />
            <span>{{ t('rulesetAdvApply') }}</span>
          </div>
          <span class="text-[11px] font-mono text-[var(--text-muted)]">Lv.{{ levelVal }} → {{ levelVal + 1 }}</span>
        </div>

        <div class="flex flex-wrap gap-2">
          <DfButton size="xs" variant="outline" :loading="busy" @click="previewAdvancement">
            <Sparkles class="h-3.5 w-3.5" />
            <span>{{ t('rulesetAdvPreview') }}</span>
          </DfButton>
          <DfButton size="xs" variant="primary" :loading="busy" :disabled="!advSummary?.ready" @click="applyAdvancement">
            {{ t('rulesetAdvApply') }}
          </DfButton>
        </div>

        <div v-if="advSummary" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/70 p-3 space-y-2 text-xs">
          <div class="flex items-center justify-between gap-2">
            <strong class="text-[var(--text-primary)]">Lv.{{ advSummary.targetLevel }}</strong>
            <span v-if="advSummary.hpGain" class="font-mono text-[var(--success)]">+{{ advSummary.hpGain }} HP</span>
          </div>
          <div v-if="advSummary.gainedFeatures.length" class="flex flex-wrap gap-1.5">
            <span
              v-for="(feat, i) in advSummary.gainedFeatures"
              :key="i"
              class="px-2 py-0.5 rounded-md bg-[var(--accent-soft)] text-[var(--accent-strong)] text-[11px]"
            >
              {{ feat }}
            </span>
          </div>
          <div v-if="advSummary.errors.length" class="text-[11px] text-[var(--danger)] space-y-0.5">
            <p v-for="(err, i) in advSummary.errors" :key="i">{{ err }}</p>
          </div>
        </div>
        <p v-else class="text-xs text-[var(--text-muted)]">{{ t('levelUpPreview') }}</p>
      </div>
    </div>
  </div>
</template>
