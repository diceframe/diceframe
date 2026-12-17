<script setup lang="ts">
import { ref } from 'vue'
import { ImagePlus } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { LOCALE_OPTIONS, useAppLocale } from '@/lib/i18n'

defineProps<{
  gameLanguage: string
  difficulty: 'easy' | 'standard' | 'hard'
  narrativePerspective: 'auto' | 'immersive' | 'third_person'
  storyMode: 'prose' | 'dialogue'
  supportsAdvancement: boolean
  advancementMode: 'milestone' | 'xp'
  advancementAuthority: 'ai_gm' | 'gm'
  gmTone: string
  gmVerbosity: string
  gmPace: string
  gmCustomInstructions: string
  coverFileName: string
  coverPreview: string
}>()

const emit = defineEmits<{
  'update:gameLanguage': [val: string]
  'update:difficulty': [val: 'easy' | 'standard' | 'hard']
  'update:narrativePerspective': [val: 'auto' | 'immersive' | 'third_person']
  'update:storyMode': [val: 'prose' | 'dialogue']
  'update:advancementMode': [val: 'milestone' | 'xp']
  'update:advancementAuthority': [val: 'ai_gm' | 'gm']
  'update:gmTone': [val: string]
  'update:gmVerbosity': [val: string]
  'update:gmPace': [val: string]
  'update:gmCustomInstructions': [val: string]
  'pick-cover': [file: File]
}>()

const { t } = useAppLocale()
const coverInput = ref<HTMLInputElement | null>(null)

function onPickCover(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (file) emit('pick-cover', file)
}
</script>

<template>
  <div class="space-y-5">
    <!-- Core Session Experience -->
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      <div class="space-y-1.5">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('language') }}</label>
        <DfSelect :model-value="gameLanguage" size="sm" @update:model-value="emit('update:gameLanguage', String($event))">
          <option v-for="opt in LOCALE_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
        </DfSelect>
      </div>
      <div class="space-y-1.5">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('difficultyLabel') }}</label>
        <DfSelect :model-value="difficulty" size="sm" @update:model-value="emit('update:difficulty', $event as 'easy' | 'standard' | 'hard')">
          <option value="easy">{{ t('difficultyEasy') }}</option>
          <option value="standard">{{ t('difficultyStandard') }}</option>
          <option value="hard">{{ t('difficultyHard') }}</option>
        </DfSelect>
      </div>
      <div class="space-y-1.5">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('narrativePerspectiveLabel') }}</label>
        <DfSelect :model-value="narrativePerspective" size="sm" @update:model-value="emit('update:narrativePerspective', $event as 'auto' | 'immersive' | 'third_person')">
          <option value="auto">{{ t('perspectiveAuto') }}</option>
          <option value="immersive">{{ t('perspectiveImmersive') }}</option>
          <option value="third_person">{{ t('perspectiveThird') }}</option>
        </DfSelect>
      </div>
      <div class="space-y-1.5">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('storyModeLabel') }}</label>
        <DfSelect :model-value="storyMode" size="sm" @update:model-value="emit('update:storyMode', $event as 'prose' | 'dialogue')">
          <option value="prose">{{ t('storyModeProse') }}</option>
          <option value="dialogue">{{ t('storyModeDialogue') }}</option>
        </DfSelect>
      </div>
    </div>

    <!-- Authoritative Advancement Policy (Shown only when ruleset supports advancement) -->
    <div v-if="supportsAdvancement" class="grid grid-cols-1 sm:grid-cols-2 gap-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-4">
      <div class="space-y-1.5">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('advancementModeLabel') }}</label>
        <DfSelect :model-value="advancementMode" size="sm" @update:model-value="emit('update:advancementMode', $event as 'milestone' | 'xp')">
          <option value="milestone">{{ t('advancementMilestone') }}</option>
          <option value="xp">{{ t('advancementXp') }}</option>
        </DfSelect>
      </div>
      <div class="space-y-1.5">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('advancementAuthorityLabel') }}</label>
        <DfSelect :model-value="advancementAuthority" size="sm" @update:model-value="emit('update:advancementAuthority', $event as 'ai_gm' | 'gm')">
          <option value="ai_gm">{{ t('advancementAuthAi') }}</option>
          <option value="gm">{{ t('advancementAuthGm') }}</option>
        </DfSelect>
      </div>
    </div>

    <!-- Host Narration Style Overrides -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-4 space-y-3">
      <h3 class="text-xs font-semibold text-[var(--accent-strong)]">{{ t('gmStyleOverrideTitle') }}</h3>
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <DfInput :model-value="gmTone" :placeholder="t('gmTonePlaceholder')" @update:model-value="emit('update:gmTone', String($event))" />
        <DfInput :model-value="gmVerbosity" :placeholder="t('gmVerbosityPlaceholder')" @update:model-value="emit('update:gmVerbosity', String($event))" />
        <DfInput :model-value="gmPace" :placeholder="t('gmPacePlaceholder')" @update:model-value="emit('update:gmPace', String($event))" />
      </div>
      <textarea
        :value="gmCustomInstructions"
        rows="2"
        :placeholder="t('gmCustomInstructionsPlaceholder')"
        class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
        @input="emit('update:gmCustomInstructions', ($event.target as HTMLTextAreaElement).value)"
      />
    </div>

    <!-- Custom Cover Upload -->
    <div class="space-y-2">
      <input ref="coverInput" type="file" accept="image/*" class="hidden" @change="onPickCover" />
      <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('changeCover') }} ({{ t('optional') }})</label>
      <div class="flex items-center gap-3">
        <DfButton size="sm" variant="outline" @click="coverInput?.click()">
          <ImagePlus class="h-4 w-4" /><span>{{ t('uploadImage') }}</span>
        </DfButton>
        <span v-if="coverFileName" class="text-xs text-[var(--accent-strong)] truncate">{{ coverFileName }}</span>
      </div>
      <img v-if="coverPreview" :src="coverPreview" alt="cover" class="h-28 w-48 object-cover rounded-xl border border-[var(--border-subtle)]" />
    </div>
  </div>
</template>
