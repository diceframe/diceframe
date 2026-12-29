<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Flag, Plus, Trash2 } from 'lucide-vue-next'
import type { PlayerSeat } from '@/api/types'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { useAppLocale } from '@/lib/i18n'

interface ChaseDraftRow {
  uid: string
  actor_id: string
  name: string
  isPlayer: boolean
  included: boolean
  role: 'pursuer' | 'quarry'
  mov: number
  dex: number
  position: number
}

interface HazardDraftRow {
  uid: string
  slot: number
  label: string
  skill_key: string
  difficulty: 'regular' | 'hard' | 'extreme'
}

const props = defineProps<{
  open: boolean
  players: PlayerSeat[]
  submitting: boolean
}>()

const emit = defineEmits<{
  close: []
  'update:open': [value: boolean]
  submit: [payload: Record<string, unknown>]
}>()

const { t } = useAppLocale()
const mode = ref<'on_foot' | 'vehicle'>('on_foot')
const trackLength = ref(6)
const rows = ref<ChaseDraftRow[]>([])
const hazards = ref<HazardDraftRow[]>([])
let extraCounter = 1

function readAttr(seat: PlayerSeat, key: string, fallback: number): number {
  const sheet = (seat.character_sheet || {}) as Record<string, unknown>
  const attrs = (sheet.attributes || {}) as Record<string, unknown>
  const derived = (sheet.derived || {}) as Record<string, unknown>
  const cand = attrs[key] ?? derived[key] ?? sheet[key]
  return typeof cand === 'number' && Number.isFinite(cand) ? Math.round(cand) : fallback
}

function initDraft() {
  mode.value = 'on_foot'
  trackLength.value = 6
  extraCounter = 1
  const playerRows: ChaseDraftRow[] = props.players.map(seat => ({
    uid: `p-${seat.user_id}`,
    actor_id: seat.user_id,
    name: seat.character_name || seat.user_id,
    isPlayer: true,
    included: true,
    role: 'quarry',
    mov: Math.max(1, readAttr(seat, 'mov', 8)),
    dex: Math.max(1, Math.min(99, readAttr(seat, 'DEX', 55))),
    position: 2,
  }))
  const defaultPursuer: ChaseDraftRow = {
    uid: `n-${extraCounter}`,
    actor_id: `pursuer_${extraCounter}`,
    name: `${t('coc7ChaseRolePursuer')} 1`,
    isPlayer: false,
    included: true,
    role: 'pursuer',
    mov: 9,
    dex: 50,
    position: 0,
  }
  extraCounter += 1
  rows.value = [...playerRows, defaultPursuer]
  hazards.value = []
}

watch(() => props.open, (isOpen) => {
  if (isOpen) initDraft()
})

function addRunner() {
  const idx = extraCounter++
  rows.value.push({
    uid: `n-${idx}`,
    actor_id: `runner_${idx}`,
    name: `${t('coc7ChaseRolePursuer')} ${idx}`,
    isPlayer: false,
    included: true,
    role: 'pursuer',
    mov: 8,
    dex: 50,
    position: 0,
  })
}

function removeRunner(uid: string) {
  rows.value = rows.value.filter(r => r.uid !== uid)
}

function addHazard() {
  const idx = hazards.value.length + 1
  hazards.value.push({
    uid: `hz-${Date.now()}-${idx}`,
    slot: Math.min(trackLength.value, Math.max(1, 3 + hazards.value.length)),
    label: t('coc7DefaultHazardLabel'),
    skill_key: mode.value === 'vehicle' ? 'drive_auto' : 'climb',
    difficulty: 'regular',
  })
}

function removeHazard(uid: string) {
  hazards.value = hazards.value.filter(h => h.uid !== uid)
}

const activeRows = computed(() => rows.value.filter(r => r.included && r.actor_id.trim()))
const hasBothSides = computed(() =>
  activeRows.value.some(r => r.role === 'pursuer') && activeRows.value.some(r => r.role === 'quarry'),
)
const canSubmit = computed(() => activeRows.value.length >= 2 && hasBothSides.value && !props.submitting)

function onSubmit() {
  if (!canSubmit.value) return
  const tLen = Math.max(3, Math.min(15, Number(trackLength.value) || 6))
  const hazardMap: Record<string, Record<string, unknown>> = {}
  for (const h of hazards.value) {
    const slot = Math.max(1, Math.min(tLen, Number(h.slot) || 1))
    hazardMap[String(slot)] = {
      label: h.label.trim() || t('coc7DefaultHazardLabel'),
      skill_key: h.skill_key.trim() || (mode.value === 'vehicle' ? 'drive_auto' : 'climb'),
      difficulty: h.difficulty,
    }
  }
  emit('submit', {
    mode: mode.value,
    track_length: tLen,
    participants: activeRows.value.map(r => ({
      actor_id: r.actor_id.trim(),
      name: r.name.trim() || r.actor_id.trim(),
      role: r.role,
      mov: Math.max(1, Number(r.mov) || 8),
      dex: Math.max(1, Math.min(99, Number(r.dex) || 50)),
      position: Math.max(0, Math.min(tLen, Number(r.position) || 0)),
    })),
    hazards: hazardMap,
  })
}
</script>

<template>
  <DfModal
    :open="open"
    size="lg"
    :title="t('coc7StartChaseTitle')"
    :subtitle="t('coc7StartChaseSubtitle')"
    @update:open="emit('update:open', $event)"
    @close="emit('close')"
  >
    <div class="space-y-4">
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <DfField :label="t('coc7ChaseModeLabel')">
          <DfSelect v-model="mode" size="md" :aria-label="t('coc7ChaseModeLabel')">
            <option value="on_foot">{{ t('coc7ChaseModeOnFoot') }}</option>
            <option value="vehicle">{{ t('coc7ChaseModeVehicle') }}</option>
          </DfSelect>
        </DfField>
        <DfField :label="t('coc7ChaseTrackLengthLabel')">
          <DfInput v-model.number="trackLength" type="number" min="3" max="15" />
        </DfField>
      </div>

      <div class="space-y-2">
        <div
          v-for="row in rows"
          :key="row.uid"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3 space-y-2.5"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0 flex-1">
              <DfSwitch v-model="row.included" :label="row.name" />
              <DfBadge :variant="row.role === 'quarry' ? 'accent' : 'danger'">
                {{ row.role === 'quarry' ? t('coc7ChaseRoleQuarry') : t('coc7ChaseRolePursuer') }}
              </DfBadge>
              <div v-if="!row.isPlayer" class="flex-1 min-w-[140px]">
                <DfInput v-model="row.name" :placeholder="t('coc7ParticipantNamePlaceholder')" />
              </div>
              <span v-else class="text-sm font-medium text-[var(--text-primary)] truncate">{{ row.name }}</span>
            </div>
            <DfButton
              v-if="!row.isPlayer"
              size="xs"
              variant="ghost"
              :aria-label="t('delete')"
              @click="removeRunner(row.uid)"
            >
              <Trash2 class="h-3.5 w-3.5 text-[var(--danger)]" />
            </DfButton>
          </div>

          <div v-if="row.included" class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
            <label class="space-y-1">
              <span class="text-[var(--text-muted)]">{{ t('coc7ChaseRoleLabel') }}</span>
              <DfSelect v-model="row.role" size="md" :aria-label="t('coc7ChaseRoleLabel')">
                <option value="quarry">{{ t('coc7ChaseRoleQuarry') }}</option>
                <option value="pursuer">{{ t('coc7ChaseRolePursuer') }}</option>
              </DfSelect>
            </label>
            <label class="space-y-1">
              <span class="text-[var(--text-muted)]">MOV</span>
              <DfInput v-model.number="row.mov" type="number" min="1" max="20" />
            </label>
            <label class="space-y-1">
              <span class="text-[var(--text-muted)]">DEX</span>
              <DfInput v-model.number="row.dex" type="number" min="1" max="99" />
            </label>
            <label class="space-y-1">
              <span class="text-[var(--text-muted)]">{{ t('coc7ChaseStartSlotLabel') }}</span>
              <DfInput v-model.number="row.position" type="number" min="0" :max="trackLength" />
            </label>
          </div>
        </div>
      </div>

      <!-- Optional Hazards -->
      <div class="space-y-2">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('coc7ChaseHazardsTitle') }}</span>
          <div class="flex items-center gap-2">
            <DfButton size="xs" variant="outline" @click="addRunner">
              <Plus class="h-3.5 w-3.5" />
              <span>{{ t('coc7AddRunnerBtn') }}</span>
            </DfButton>
            <DfButton size="xs" variant="outline" @click="addHazard">
              <Plus class="h-3.5 w-3.5" />
              <span>{{ t('coc7AddHazardBtn') }}</span>
            </DfButton>
          </div>
        </div>

        <div
          v-for="hz in hazards"
          :key="hz.uid"
          class="grid grid-cols-1 sm:grid-cols-[80px_1fr_120px_auto] gap-2 items-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-2.5"
        >
          <DfInput v-model.number="hz.slot" type="number" min="1" :max="trackLength" :aria-label="t('coc7ChaseHazardSlot')" />
          <DfInput v-model="hz.label" :placeholder="t('coc7DefaultHazardLabel')" />
          <DfSelect v-model="hz.difficulty" size="md" :aria-label="t('coc7ChaseHazardDifficulty')">
            <option value="regular">{{ t('coc7DifficultyRegular') }}</option>
            <option value="hard">{{ t('coc7DifficultyHard') }}</option>
            <option value="extreme">{{ t('coc7DifficultyExtreme') }}</option>
          </DfSelect>
          <DfButton size="xs" variant="ghost" :aria-label="t('delete')" @click="removeHazard(hz.uid)">
            <Trash2 class="h-3.5 w-3.5 text-[var(--danger)]" />
          </DfButton>
        </div>
      </div>
    </div>

    <template #footer>
      <div class="flex items-center justify-end gap-2">
        <DfButton size="sm" variant="ghost" :disabled="submitting" @click="emit('close')">
          {{ t('cancel') }}
        </DfButton>
        <DfButton
          size="sm"
          variant="primary"
          :loading="submitting"
          :disabled="!canSubmit"
          data-testid="coc7-confirm-start-chase"
          @click="onSubmit"
        >
          <Flag class="h-3.5 w-3.5" />
          <span>{{ t('coc7StartChaseConfirm') }}</span>
        </DfButton>
      </div>
    </template>
  </DfModal>
</template>
