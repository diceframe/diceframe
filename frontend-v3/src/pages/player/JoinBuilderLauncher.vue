<script setup lang="ts">
import { Sparkles } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfModal from '@/components/ui/DfModal.vue'
import AuthoritativeCharacterBuilder from '@/features/rulesets/AuthoritativeCharacterBuilder.vue'
import type { CharacterPortrait } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

const open = defineModel<boolean>('open', { required: true })

defineProps<{
  ruleId: string
  language: string
  hasAuthoritativeBuilder: boolean
  hasBuiltChar: boolean
  quickPresets: Array<{ id: string; name: string }>
  selectedPresetId: string
  initialName: string
  initialBackground: string
  initialPortrait: CharacterPortrait | null
}>()

const emit = defineEmits<{
  'toggle-preset': [id: string]
  submit: [character: Record<string, unknown>, options?: { targetLevel?: number }]
}>()

const { t } = useAppLocale()
</script>

<template>
  <div class="rounded-xl border border-[var(--accent-border)]/70 bg-[var(--accent-soft)]/30 p-3.5 space-y-2.5">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <span class="text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ hasBuiltChar ? t('createSeatAuthoritativeReady') : t('joinQuickBuildMode') }}</span>
      </span>
      <DfButton v-if="hasAuthoritativeBuilder" size="xs" variant="accent-soft" data-testid="join-open-auth-builder" @click="open = true">
        <Sparkles class="h-3.5 w-3.5" />
        <span>{{ hasBuiltChar ? t('createSeatRebuildWithRule') : t('createSeatRuleBuilder') }}</span>
      </DfButton>
    </div>
    <p v-if="hasAuthoritativeBuilder && !hasBuiltChar" class="text-[11px] text-[var(--text-secondary)] leading-relaxed">
      {{ selectedPresetId ? t('partySeatPresetReady') : t('partySeatAuthMissingHint') }}
    </p>
    <div v-if="quickPresets.length && !hasBuiltChar" class="flex flex-wrap gap-1.5">
      <button
        v-for="preset in quickPresets"
        :key="preset.id"
        type="button"
        class="h-7 px-2.5 rounded-lg border text-xs cursor-pointer transition-colors"
        :class="selectedPresetId === preset.id ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
        @click="emit('toggle-preset', preset.id)"
      >
        {{ preset.name }}
      </button>
    </div>
  </div>

  <DfModal
    :open="open && hasAuthoritativeBuilder"
    :title="t('createSeatRuleBuilder')"
    width="max-w-5xl"
    @close="open = false"
  >
    <AuthoritativeCharacterBuilder
      v-if="open && ruleId"
      :key="`${ruleId}:${language}`"
      :rule-id="ruleId"
      :language="language"
      :initial-name="initialName"
      :initial-background="initialBackground"
      :initial-portrait="initialPortrait"
      @submit="(character, options) => emit('submit', character, options)"
      @cancel="open = false"
    />
  </DfModal>
</template>
