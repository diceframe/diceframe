<script setup lang="ts">
import { ChevronDown } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import { grantTitle } from './grantModel'
import type { Resolution } from './grantModel'

const props = defineProps<{
  /** The grant currently being resolved (reactive object; specialty/skill
   *  mutate in place via v-model). */
  active: Resolution
  /** Draft skills in the active family, for the level-up picker. */
  familySkills: Array<{ name: string; value: number | string }>
}>()
const emit = defineEmits<{
  finishDescriptor: []
  finishLevelUp: []
  cancel: []
  updateSpecialty: [value: string]
  updateSkill: [value: string]
}>()
const { t } = useAppLocale()
</script>

<template>
  <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-2.5">
    <div class="flex items-start justify-between gap-2">
      <strong class="font-semibold text-[var(--text-primary)] text-sm">
        {{ grantTitle(props.active.grant) }}
      </strong>
      <DfButton
        variant="ghost"
        size="icon"
        class="h-6 w-6"
        @click="emit('cancel')"
        :aria-label="t('close') ?? 'Close'"
      >
        <ChevronDown class="h-3 w-3" />
      </DfButton>
    </div>
    <span v-if="props.active.grant.source" class="text-[10px] text-[var(--text-muted)] italic block mb-2">
      — {{ props.active.grant.source }}
    </span>

    <!-- descriptor: enter specialty. -->
    <div v-if="props.active.kind === 'descriptor'">
      <label class="text-xs font-semibold text-[var(--text-secondary)] block mb-1">
        {{ props.active.family }} — {{ t('skillName') }}
      </label>
      <DfInput
        :model-value="props.active.specialty"
        @update:model-value="(v: unknown) => emit('updateSpecialty', String(v ?? ''))"
        :placeholder="t('skillName')"
        class="flex-1"
      />
      <div class="flex items-center gap-2 mt-2">
        <DfButton
          size="xs"
          :disabled="!props.active.specialty?.trim()"
          @click="emit('finishDescriptor')"
        >
          {{ t('addSkill') }}
        </DfButton>
        <DfButton size="xs" variant="outline" @click="emit('cancel')">Cancel</DfButton>
      </div>
    </div>

    <!-- levelup: pick a skill. -->
    <div v-if="props.active.kind === 'levelup'">
      <label class="text-xs font-semibold text-[var(--text-secondary)] block mb-1">
        Increase which {{ props.active.family }} skill? (+{{ props.active.delta }})
      </label>
      <DfSelect
        :model-value="props.active.skill"
        @update:model-value="(v: unknown) => emit('updateSkill', String(v ?? ''))"
        size="xs"
      >
        <option value="">{{ t('chooseClass') }}</option>
        <option
          v-for="sk in props.familySkills"
          :key="sk.name"
          :value="sk.name"
        >{{ sk.name }} ({{ sk.value }})</option>
      </DfSelect>
      <div class="flex items-center gap-2 mt-2">
        <DfButton
          size="xs"
          :disabled="!props.active.skill"
          @click="emit('finishLevelUp')"
        >
          {{ t('addSkill') }}
        </DfButton>
        <DfButton size="xs" variant="outline" @click="emit('cancel')">Cancel</DfButton>
      </div>
    </div>

    <!-- points: rolled. -->
    <div v-if="props.active.kind === 'points'">
      <span class="text-[10px] text-[var(--text-muted)]">
        Rolled {{ String((props.active.grant.params as any).resource ?? '') }}
        {{ String((props.active.grant.params as any).amount ?? '') }}
      </span>
      <DfButton size="xs" variant="outline" @click="emit('cancel')">Done</DfButton>
    </div>
  </section>
</template>
