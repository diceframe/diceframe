<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect, { type DfSelectOption } from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'

type AdjudicationCommand = 'combat.set_cover' | 'combat.set_obscurement' | 'combat.set_door' | 'combat.set_surface'

const props = withDefaults(defineProps<{
  actors?: Array<{ actor_id: string; name?: string }>
  doorWalls?: Array<{ id: string }>
  stateVersion?: number
  busy?: boolean
}>(), {
  actors: () => [],
  doorWalls: () => [],
  stateVersion: 0,
  busy: false,
})

const emit = defineEmits<{
  submit: [payload: Record<string, unknown>]
}>()

const { t } = useAppLocale()
const command = ref<AdjudicationCommand>('combat.set_cover')
const targetId = ref('')
const wallId = ref('')
const coverLevel = ref('half')
const obscurementLevel = ref('lightly')
const doorState = ref('closed')
const surface = ref('stone')

const commandOptions: DfSelectOption[] = [
  { value: 'combat.set_cover', label: t('combatAdjudicationCover') },
  { value: 'combat.set_obscurement', label: t('combatAdjudicationObscurement') },
  { value: 'combat.set_door', label: t('combatAdjudicationDoor') },
  { value: 'combat.set_surface', label: t('combatAdjudicationSurface') },
]
const targetOptions = computed<DfSelectOption[]>(() => props.actors.map(actor => ({
  value: actor.actor_id, label: actor.name || actor.actor_id,
})))
const doorOptions = computed<DfSelectOption[]>(() => props.doorWalls.map(wall => ({
  value: wall.id, label: wall.id,
})))
const levelOptions = computed<DfSelectOption[]>(() => {
  const values = command.value === 'combat.set_cover'
    ? ['none', 'half', 'three_quarters', 'total']
    : ['none', 'lightly', 'heavily']
  return values.map(value => ({ value, label: t(`combatAdjudicationLevel_${value}`) }))
})
const doorStateOptions: DfSelectOption[] = ['closed', 'open', 'locked']
  .map(value => ({ value, label: t(`combatAdjudicationDoorState_${value}`) }))
const surfaceOptions: DfSelectOption[] = ['stone', 'air', 'other', 'none']
  .map(value => ({ value, label: t(`combatAdjudicationSurface_${value}`) }))

watch(() => props.actors, (list) => {
  if (!list.some(item => item.actor_id === targetId.value)) targetId.value = list[0]?.actor_id || ''
}, { immediate: true })
watch(() => props.doorWalls, (list) => {
  if (!list.some(item => item.id === wallId.value)) wallId.value = list[0]?.id || ''
}, { immediate: true })

const canSubmit = computed(() => {
  if (props.busy) return false
  if (command.value === 'combat.set_door') return Boolean(wallId.value && doorState.value)
  return Boolean(targetId.value)
})

function submit() {
  if (!canSubmit.value) return
  const payload: Record<string, unknown> = {
    type: command.value,
    expected_version: props.stateVersion,
  }
  if (command.value === 'combat.set_door') {
    payload.wall_id = wallId.value
    payload.state = doorState.value
  } else if (command.value === 'combat.set_cover') {
    payload.target_id = targetId.value
    payload.level = coverLevel.value
  } else if (command.value === 'combat.set_obscurement') {
    payload.target_id = targetId.value
    payload.level = obscurementLevel.value
  } else {
    payload.target_id = targetId.value
    payload.surface = surface.value
  }
  emit('submit', payload)
}
</script>

<template>
  <div class="pointer-events-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 space-y-2 text-xs" data-testid="combat-adjudication-controls">
    <p class="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
      {{ t('combatAdjudicationControlsTitle') }}
    </p>
    <DfSelect v-model="command" size="xs" :options="commandOptions" :aria-label="t('combatAdjudicationControlsTitle')" />
    <template v-if="command === 'combat.set_door'">
      <DfSelect v-model="wallId" size="xs" :options="doorOptions" :aria-label="t('combatAdjudicationDoor')" />
      <DfSelect v-model="doorState" size="xs" :options="doorStateOptions" :aria-label="t('combatAdjudicationDoorState')" />
    </template>
    <template v-else>
      <DfSelect v-model="targetId" size="xs" :options="targetOptions" :aria-label="t('combatAdjudicationTarget')" />
      <DfSelect v-if="command === 'combat.set_cover'" v-model="coverLevel" size="xs" :options="levelOptions" :aria-label="t('combatAdjudicationCover')" />
      <DfSelect v-else-if="command === 'combat.set_obscurement'" v-model="obscurementLevel" size="xs" :options="levelOptions" :aria-label="t('combatAdjudicationObscurement')" />
      <DfSelect v-else v-model="surface" size="xs" :options="surfaceOptions" :aria-label="t('combatAdjudicationSurface')" />
    </template>
    <DfButton size="xs" variant="outline" :disabled="!canSubmit" @click="submit">
      {{ t('combatAdjudicationApply') }}
    </DfButton>
  </div>
</template>
