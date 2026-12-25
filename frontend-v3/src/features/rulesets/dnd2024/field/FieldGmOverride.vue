<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { useAppLocale } from '@/lib/i18n'
import type { RulesetGmOverrideAction } from './gmFieldContract'

const props = withDefaults(defineProps<{
  action?: RulesetGmOverrideAction | null
  busy?: boolean
}>(), {
  action: null,
  busy: false,
})

const emit = defineEmits<{ submit: [payload: JsonRecord] }>()
const { t } = useAppLocale()

const actorId = ref('')
const spellRef = ref('')
const slotLevel = ref<number | string>(0)
const ritual = ref(false)
const reason = ref('')

const actors = computed(() => props.action?.actors || [])
const spells = computed(() => props.action?.spells || [])
const selectedSpell = computed(() => (
  spells.value.find(row => row.spell_ref === spellRef.value) || null
))
const actorOptions = computed(() => actors.value.map(row => ({
  value: row.actor_id,
  label: row.name || row.actor_id,
})))
const spellOptions = computed(() => spells.value.map(row => ({
  value: row.spell_ref,
  label: `${row.name} (${t('fieldSpellLevelTag', { level: row.level })} · ${row.casting_time})`,
})))
const canSubmit = computed(() => (
  !props.busy
  && Boolean(actorId.value)
  && Boolean(selectedSpell.value)
  && Boolean(reason.value.trim())
))

watch([() => props.action, actors, spells], () => {
  if (!actors.value.some(row => row.actor_id === actorId.value)) {
    actorId.value = actors.value[0]?.actor_id || ''
  }
  if (!spells.value.some(row => row.spell_ref === spellRef.value)) {
    spellRef.value = spells.value[0]?.spell_ref || ''
  }
}, { immediate: true })

watch(selectedSpell, spell => {
  if (!spell) return
  ritual.value = false
  slotLevel.value = spell.level
}, { immediate: true })

function slotValue(raw: number | string | null | undefined, fallback: number): number {
  if (raw === null || raw === undefined) return fallback
  if (typeof raw === 'string' && raw.trim() === '') return fallback
  const parsed = Number(raw)
  return Number.isInteger(parsed) ? parsed : fallback
}

function submit(): void {
  const spell = selectedSpell.value
  if (!canSubmit.value || !spell) return
  const asRitual = ritual.value && Boolean(spell.ritual)
  const level = asRitual ? 0 : slotValue(slotLevel.value, spell.level)
  emit('submit', {
    type: 'cast_spell',
    actor_id: actorId.value,
    spell_ref: spell.spell_ref,
    slot_level: level,
    gm_override: true,
    reason: reason.value.trim(),
    ...(asRitual ? { ritual: true } : {}),
  })
}
</script>

<template>
  <section
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3"
    data-testid="field-gm-override"
  >
    <div class="space-y-0.5">
      <h3 class="text-sm font-bold text-[var(--text-primary)]">{{ t('fieldGmOverrideTitle') }}</h3>
      <p class="text-xs text-[var(--text-muted)]">{{ t('fieldGmOverrideHint') }}</p>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <DfField :label="t('fieldGmOverrideActor')" class="space-y-1">
        <template #default="{ id }">
          <DfSelect
            :id="id"
            v-model="actorId"
            size="xs"
            class="rounded-lg"
            :options="actorOptions"
            data-testid="gm-override-actor"
          />
        </template>
      </DfField>
      <DfField :label="t('fieldGmOverrideSpell')" class="space-y-1">
        <template #default="{ id }">
          <DfSelect
            :id="id"
            v-model="spellRef"
            size="xs"
            class="rounded-lg"
            :options="spellOptions"
            data-testid="gm-override-spell"
          />
        </template>
      </DfField>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <DfField :label="t('fieldGmOverrideSlot')" class="space-y-1">
        <template #default="{ id }">
          <DfInput
            :id="id"
            v-model.number="slotLevel"
            type="number"
            :disabled="ritual && Boolean(selectedSpell?.ritual)"
            class="h-8 text-xs"
            data-testid="gm-override-slot"
          />
        </template>
      </DfField>
      <DfField :label="t('fieldGmOverrideReason')" class="space-y-1">
        <template #default="{ id }">
          <DfInput
            :id="id"
            v-model="reason"
            :placeholder="t('fieldGmOverrideReasonPlaceholder')"
            class="h-8 text-xs"
            data-testid="gm-override-reason"
          />
        </template>
      </DfField>
    </div>

    <label
      v-if="selectedSpell?.ritual"
      class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)] cursor-pointer"
    >
      <DfSwitch
        v-model="ritual"
        :label="t('fieldGmOverrideRitual')"
        data-testid="gm-override-ritual"
      />
      <span>{{ t('fieldGmOverrideRitual') }}</span>
    </label>

    <DfButton
      size="xs"
      variant="primary"
      :disabled="!canSubmit"
      :loading="busy"
      data-testid="gm-override-submit"
      @click="submit"
    >
      {{ t('fieldGmOverrideSubmit') }}
    </DfButton>
  </section>
</template>
