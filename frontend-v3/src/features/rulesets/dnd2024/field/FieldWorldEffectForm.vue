<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetWorldEffectOption } from './worldEffectContract'

const props = withDefaults(defineProps<{
  options?: RulesetWorldEffectOption[]
  busy?: boolean
}>(), {
  options: () => [],
  busy: false,
})

const emit = defineEmits<{ submit: [payload: JsonRecord] }>()
const { t } = useAppLocale()

const effect = ref('')
const visibility = ref<'public' | 'gm'>('public')
const label = ref('')
const slotLevel = ref<number | string>('')
const durationMinutes = ref<number | string>('')

const effectOptions = computed(() => props.options.map(row => ({
  value: row.effect,
  label: row.name || row.effect,
})))
const selected = computed(() => (
  props.options.find(row => row.effect === effect.value) || null
))
const slotLevels = computed<number[]>(() => selected.value?.slot_levels || [])
const visibilityOptions = computed(() => [
  { value: 'public', label: t('fieldGmFactPublic') },
  { value: 'gm', label: t('fieldGmFactGm') },
])
const slotOptions = computed(() => slotLevels.value.map(level => ({
  value: String(level),
  label: t('fieldWorldEffectSlotOption', { level }),
})))
function validDuration(value: string | number): boolean {
  const raw = String(value ?? '').trim()
  if (!raw) return true
  const minutes = Number(raw)
  return Number.isInteger(minutes) && minutes >= 1 && minutes <= 527040
}
const canSubmit = computed(() => (
  !props.busy && Boolean(selected.value) && validDuration(durationMinutes.value)
))

watch(() => props.options, rows => {
  if (!rows.some(row => row.effect === effect.value)) {
    effect.value = rows[0]?.effect || ''
  }
}, { immediate: true })

watch(selected, row => {
  visibility.value = row?.visibility === 'gm' ? 'gm' : 'public'
  slotLevel.value = row?.slot_levels?.length ? String(row.slot_levels[0]) : ''
  durationMinutes.value = ''
}, { immediate: true })

function submit(): void {
  const row = selected.value
  if (!canSubmit.value || !row) return
  const worldEffect: JsonRecord = {
    effect: row.effect,
    visibility: visibility.value,
  }
  if (label.value.trim()) worldEffect.label = label.value.trim()
  if (slotLevels.value.length && slotLevel.value !== '') {
    worldEffect.slot_level = Number(slotLevel.value)
  }
  if (String(durationMinutes.value).trim() !== '') {
    if (!validDuration(durationMinutes.value)) return
    worldEffect.duration_minutes = Number(durationMinutes.value)
  }
  emit('submit', { type: 'world_effect.set', world_effect: worldEffect })
}
</script>

<template>
  <div
    class="space-y-2 border-t border-[var(--border-subtle)] pt-2"
    data-testid="field-world-effect-form"
  >
    <div class="text-xs font-semibold text-[var(--text-secondary)]">
      {{ t('fieldWorldEffectFormTitle') }}
    </div>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <DfField :label="t('fieldWorldEffectEffect')" class="space-y-1">
        <template #default="{ id }">
          <DfSelect :id="id" v-model="effect" size="xs" class="rounded-lg" :options="effectOptions" />
        </template>
      </DfField>
      <DfField :label="t('fieldWorldEffectVisibility')" class="space-y-1">
        <template #default="{ id }">
          <DfSelect :id="id" v-model="visibility" size="xs" class="rounded-lg" :options="visibilityOptions" />
        </template>
      </DfField>
      <DfField :label="t('fieldWorldEffectLabel')" class="space-y-1">
        <template #default="{ id }">
          <DfInput
            :id="id"
            v-model="label"
            :placeholder="t('fieldWorldEffectLabelPlaceholder')"
            class="h-8 text-xs"
          />
        </template>
      </DfField>
      <DfField v-if="slotLevels.length" :label="t('fieldWorldEffectSlot')" class="space-y-1">
        <template #default="{ id }">
          <DfSelect :id="id" v-model="slotLevel" size="xs" class="rounded-lg" :options="slotOptions" />
        </template>
      </DfField>
      <DfField :label="t('fieldWorldEffectDuration')" class="space-y-1">
        <template #default="{ id }">
          <DfInput
            :id="id"
            v-model="durationMinutes"
            type="number"
            min="1"
            max="527040"
            class="h-8 text-xs"
          />
        </template>
      </DfField>
    </div>
    <DfButton
      size="xs"
      variant="primary"
      :disabled="!canSubmit"
      :loading="busy"
      data-testid="field-world-effect-set"
      @click="submit"
    >
      {{ t('fieldWorldEffectSetSubmit') }}
    </DfButton>
  </div>
</template>
