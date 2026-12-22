<script setup lang="ts">
import { Pencil, Volume2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'
import type { FullDossierProfile } from '../fullDossierModel'

defineProps<{
  profile: FullDossierProfile
  canEdit?: boolean
}>()

const emit = defineEmits<{ edit: [] }>()

const { t } = useAppLocale()

const SPEECH_STYLE_KEYS: Record<string, string> = {
  calm_terse: 'roleplayStyleCalmTerse',
  sharp_witted: 'roleplayStyleSharpWitted',
  warm_polite: 'roleplayStyleWarmPolite',
  lively_talkative: 'roleplayStyleLivelyTalkative',
  archaic_poetic: 'roleplayStyleArchaicPoetic',
  analytical_cool: 'roleplayStyleAnalyticalCool',
  blunt_impulsive: 'roleplayStyleBluntImpulsive',
  cryptic_mysterious: 'roleplayStyleCrypticMysterious',
}

function speechStyleLabel(style: string): string {
  const key = SPEECH_STYLE_KEYS[style]
  if (!key) return style
  const label = t(key)
  return label && label !== key ? label : style
}
</script>

<template>
  <div class="space-y-4">
    <div v-if="canEdit" class="flex items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 px-3.5 py-2.5">
      <p class="text-xs text-[var(--text-secondary)]">{{ t('dossierProfileEditHint') }}</p>
      <DfButton size="sm" variant="accent-soft" @click="emit('edit')">
        <Pencil class="h-3.5 w-3.5" />{{ t('editCharacterSheet') }}
      </DfButton>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
      <div v-if="profile.pronouns" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3">
        <div class="text-[11px] text-[var(--text-muted)]">{{ t('dossierPronouns') }}</div>
        <div class="mt-1 text-xs text-[var(--text-primary)]">{{ profile.pronouns }}</div>
      </div>
      <div v-if="profile.voiceProfile" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3">
        <div class="text-[11px] text-[var(--text-muted)] inline-flex items-center gap-1"><Volume2 class="h-3 w-3" />{{ t('dossierVoice') }}</div>
        <div class="mt-1 font-mono text-xs text-[var(--text-primary)]">{{ profile.voiceProfile }}</div>
      </div>
    </div>

    <div v-if="profile.backstory" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3.5 space-y-1">
      <h4 class="text-xs font-semibold text-[var(--text-muted)]">{{ t('background') }}</h4>
      <p class="text-xs text-[var(--text-primary)] whitespace-pre-wrap leading-relaxed">{{ profile.backstory }}</p>
    </div>

    <div v-if="profile.appearance" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3.5 space-y-1">
      <h4 class="text-xs font-semibold text-[var(--text-muted)]">{{ t('dossierAppearance') }}</h4>
      <p class="text-xs text-[var(--text-primary)] whitespace-pre-wrap leading-relaxed">{{ profile.appearance }}</p>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
      <div v-if="profile.personality" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3 space-y-1">
        <h4 class="text-xs font-semibold text-[var(--text-muted)]">{{ t('dossierPersonality') }}</h4>
        <p class="text-xs text-[var(--text-primary)] whitespace-pre-wrap leading-relaxed">{{ profile.personality }}</p>
      </div>
      <div v-if="profile.ideals" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3 space-y-1">
        <h4 class="text-xs font-semibold text-[var(--text-muted)]">{{ t('dossierIdeals') }}</h4>
        <p class="text-xs text-[var(--text-primary)] whitespace-pre-wrap leading-relaxed">{{ profile.ideals }}</p>
      </div>
      <div v-if="profile.bonds" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3 space-y-1">
        <h4 class="text-xs font-semibold text-[var(--text-muted)]">{{ t('dossierBonds') }}</h4>
        <p class="text-xs text-[var(--text-primary)] whitespace-pre-wrap leading-relaxed">{{ profile.bonds }}</p>
      </div>
      <div v-if="profile.flaws" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3 space-y-1">
        <h4 class="text-xs font-semibold text-[var(--text-muted)]">{{ t('dossierFlaws') }}</h4>
        <p class="text-xs text-[var(--text-primary)] whitespace-pre-wrap leading-relaxed">{{ profile.flaws }}</p>
      </div>
    </div>

    <div
      v-if="profile.roleplaySpeechStyles.length || profile.roleplayCatchphrase || profile.roleplaySocialTendency || profile.roleplaySampleLines"
      data-testid="dossier-roleplay-profile"
      class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3.5 space-y-2"
    >
      <h4 class="text-xs font-semibold text-[var(--text-muted)]">{{ t('dossierRoleplayProfile') }}</h4>
      <dl class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
        <div v-if="profile.roleplaySpeechStyles.length" data-testid="dossier-rp-speech-styles" class="sm:col-span-2">
          <dt class="text-[11px] text-[var(--text-muted)]">{{ t('dossierRpSpeechStyles') }}</dt>
          <dd class="mt-1 flex flex-wrap gap-1.5">
            <span
              v-for="style in profile.roleplaySpeechStyles"
              :key="style"
              class="rounded-md border border-[var(--border-subtle)] px-2 py-0.5 text-[11px] text-[var(--text-primary)]"
            >{{ speechStyleLabel(style) }}</span>
          </dd>
        </div>
        <div v-if="profile.roleplayCatchphrase" data-testid="dossier-rp-catchphrase">
          <dt class="text-[11px] text-[var(--text-muted)]">{{ t('dossierRpCatchphrase') }}</dt>
          <dd class="text-[var(--text-primary)]">{{ profile.roleplayCatchphrase }}</dd>
        </div>
        <div v-if="profile.roleplaySocialTendency" data-testid="dossier-rp-social-tendency">
          <dt class="text-[11px] text-[var(--text-muted)]">{{ t('dossierRpSocialTendency') }}</dt>
          <dd class="text-[var(--text-primary)]">{{ profile.roleplaySocialTendency }}</dd>
        </div>
        <div v-if="profile.roleplaySampleLines" data-testid="dossier-rp-sample-lines" class="sm:col-span-2">
          <dt class="text-[11px] text-[var(--text-muted)]">{{ t('dossierRpSampleLines') }}</dt>
          <dd class="text-[var(--text-primary)] whitespace-pre-wrap leading-relaxed">{{ profile.roleplaySampleLines }}</dd>
        </div>
      </dl>
    </div>

    <div v-if="profile.notes" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3.5 space-y-1">
      <h4 class="text-xs font-semibold text-[var(--text-muted)]">{{ t('dossierNotes') }}</h4>
      <p class="text-xs text-[var(--text-primary)] whitespace-pre-wrap leading-relaxed">{{ profile.notes }}</p>
    </div>

    <p
      v-if="!profile.backstory && !profile.appearance && !profile.personality && !profile.ideals && !profile.bonds && !profile.flaws && !profile.notes && !profile.roleplaySpeechStyles.length && !profile.roleplayCatchphrase && !profile.roleplaySocialTendency && !profile.roleplaySampleLines"
      class="text-xs text-[var(--text-muted)] py-6 text-center"
    >
      {{ t('dossierProfileEmpty') }}
    </p>
  </div>
</template>
