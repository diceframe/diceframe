<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Plus, Swords, Trash2 } from 'lucide-vue-next'
import type { PlayerSeat } from '@/api/types'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { useAppLocale } from '@/lib/i18n'

interface CombatDraftRow {
  uid: string
  actor_id: string
  name: string
  side: 'player' | 'enemy'
  included: boolean
  dex: number
  hp: number
  max_hp: number
  firearm_ready: boolean
  ammo: number
}

const open = defineModel<boolean>('open', { required: true })

const props = defineProps<{
  players: PlayerSeat[]
  submitting: boolean
}>()

const emit = defineEmits<{
  close: []
  submit: [participants: Array<Record<string, unknown>>]
}>()

const { t } = useAppLocale()
const rows = ref<CombatDraftRow[]>([])
let enemyCounter = 1

function readSheetNumber(seat: PlayerSeat, keys: string[], fallback: number): number {
  const sheet = (seat.character_sheet || {}) as Record<string, unknown>
  const attrs = (sheet.attributes || {}) as Record<string, unknown>
  for (const key of keys) {
    const direct = sheet[key]
    if (typeof direct === 'number' && Number.isFinite(direct)) return Math.round(direct)
    const fromAttr = attrs[key]
    if (typeof fromAttr === 'number' && Number.isFinite(fromAttr)) return Math.round(fromAttr)
  }
  return fallback
}

function initRows() {
  enemyCounter = 1
  const playerRows: CombatDraftRow[] = props.players.map((seat) => {
    const maxHp = Math.max(1, readSheetNumber(seat, ['max_hp', 'hp'], 11))
    const hp = Math.max(0, Math.min(maxHp, readSheetNumber(seat, ['hp'], maxHp)))
    return {
      uid: `p-${seat.user_id}`,
      actor_id: seat.user_id,
      name: seat.character_name || seat.user_id,
      side: 'player',
      included: hp > 0,
      dex: Math.max(1, Math.min(99, readSheetNumber(seat, ['DEX', 'dex'], 50))),
      hp,
      max_hp: maxHp,
      firearm_ready: false,
      ammo: 6,
    }
  })
  const defaultEnemy: CombatDraftRow = {
    uid: `e-${enemyCounter}`,
    actor_id: `enemy_${enemyCounter}`,
    name: `${t('coc7DefaultEnemyName')} 1`,
    side: 'enemy',
    included: true,
    dex: 55,
    hp: 10,
    max_hp: 10,
    firearm_ready: false,
    ammo: 6,
  }
  enemyCounter += 1
  rows.value = [...playerRows, defaultEnemy]
}

watch(open, (isOpen) => {
  if (isOpen) initRows()
}, { immediate: true })

function addEnemy() {
  const idx = enemyCounter++
  rows.value.push({
    uid: `e-${idx}`,
    actor_id: `enemy_${idx}`,
    name: `${t('coc7DefaultEnemyName')} ${idx}`,
    side: 'enemy',
    included: true,
    dex: 50,
    hp: 10,
    max_hp: 10,
    firearm_ready: false,
    ammo: 6,
  })
}

function removeRow(uid: string) {
  rows.value = rows.value.filter(r => r.uid !== uid)
}

const activeParticipants = computed(() => rows.value.filter(r => r.included && r.actor_id.trim()))
const previewOrder = computed(() =>
  activeParticipants.value
    .map(r => ({
      actorId: r.actor_id.trim(),
      name: r.name.trim() || r.actor_id,
      effDex: Number(r.dex || 50) + (r.firearm_ready ? 50 : 0),
      side: r.side,
    }))
    .sort((a, b) => (b.effDex - a.effDex) || (a.actorId < b.actorId ? -1 : a.actorId > b.actorId ? 1 : 0)),
)
const canSubmit = computed(() => activeParticipants.value.length >= 2 && !props.submitting)

function onSubmit() {
  if (!canSubmit.value) return
  const payload = activeParticipants.value.map(r => ({
    actor_id: r.actor_id.trim(),
    name: r.name.trim() || r.actor_id.trim(),
    side: r.side,
    dex: Math.max(1, Math.min(99, Number(r.dex) || 50)),
    hp: Math.max(1, Number(r.hp) || 10),
    max_hp: r.side === 'enemy'
      ? Math.max(1, Number(r.hp) || 10)
      : Math.max(1, Number(r.max_hp) || Number(r.hp) || 10),
    firearm_ready: r.firearm_ready,
    ammo: Math.max(0, Number(r.ammo) || 0),
    max_ammo: Math.max(0, Number(r.ammo) || 0),
  }))
  emit('submit', payload)
}
</script>

<template>
  <DfModal
    v-model:open="open"
    size="lg"
    :title="t('coc7StartCombatTitle')"
    :subtitle="t('coc7StartCombatSubtitle')"
    @close="emit('close')"
  >
    <div class="space-y-4">
      <div class="space-y-2">
        <div
          v-for="row in rows"
          :key="row.uid"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3 space-y-2.5"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0 flex-1">
              <DfSwitch v-model="row.included" :label="row.name" />
              <DfBadge :variant="row.side === 'player' ? 'accent' : 'danger'">
                {{ row.side === 'player' ? t('coc7SidePlayer') : t('coc7SideEnemy') }}
              </DfBadge>
              <div v-if="row.side === 'enemy'" class="flex-1 min-w-[140px]">
                <DfInput v-model="row.name" :placeholder="t('coc7ParticipantNamePlaceholder')" />
              </div>
              <span v-else class="text-sm font-medium text-[var(--text-primary)] truncate">{{ row.name }}</span>
            </div>
            <DfButton
              v-if="row.side === 'enemy'"
              size="xs"
              variant="ghost"
              :aria-label="t('delete')"
              @click="removeRow(row.uid)"
            >
              <Trash2 class="h-3.5 w-3.5 text-[var(--danger)]" />
            </DfButton>
          </div>

          <div v-if="row.included" class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
            <label class="space-y-1">
              <span class="text-[var(--text-muted)]">DEX</span>
              <DfInput v-model.number="row.dex" type="number" min="1" max="99" />
            </label>
            <label class="space-y-1">
              <span class="text-[var(--text-muted)]">HP</span>
              <DfInput v-model.number="row.hp" type="number" min="1" max="99" :disabled="row.side === 'player'" />
            </label>
            <label class="space-y-1">
              <span class="text-[var(--text-muted)]">{{ t('coc7AmmoLabel') }}</span>
              <DfInput v-model.number="row.ammo" type="number" min="0" max="99" />
            </label>
            <div class="flex flex-col justify-end pb-1.5">
              <div class="flex items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 h-10">
                <span class="text-[11.5px] text-[var(--text-secondary)] truncate">{{ t('coc7FirearmReady') }}</span>
                <DfSwitch v-model="row.firearm_ready" :label="t('coc7FirearmReady')" />
              </div>
            </div>
          </div>
        </div>
      </div>

      <div class="flex items-center justify-between gap-2">
        <DfButton size="xs" variant="outline" @click="addEnemy">
          <Plus class="h-3.5 w-3.5" />
          <span>{{ t('coc7AddEnemyBtn') }}</span>
        </DfButton>
        <div v-if="previewOrder.length" class="flex flex-wrap items-center gap-1.5 text-xs text-[var(--text-muted)]">
          <span>{{ t('coc7InitiativePreview') }}:</span>
          <DfBadge v-for="(item, idx) in previewOrder" :key="`${item.name}-${idx}`" :variant="item.side === 'player' ? 'accent' : 'neutral'">
            {{ idx + 1 }}. {{ item.name }} ({{ item.effDex }})
          </DfBadge>
        </div>
      </div>
    </div>

    <template #footer>
      <div class="flex items-center justify-end gap-2">
        <DfButton size="sm" variant="ghost" :disabled="submitting" @click="open = false; emit('close')">
          {{ t('cancel') }}
        </DfButton>
        <DfButton
          size="sm"
          variant="primary"
          :loading="submitting"
          :disabled="!canSubmit"
          data-testid="coc7-confirm-start-combat"
          @click="onSubmit"
        >
          <Swords class="h-3.5 w-3.5" />
          <span>{{ t('coc7StartCombatConfirm') }}</span>
        </DfButton>
      </div>
    </template>
  </DfModal>
</template>
