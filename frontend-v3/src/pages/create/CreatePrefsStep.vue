<script setup lang="ts">
import { ref } from 'vue'
import { ImagePlus, Map as MapIcon, X } from 'lucide-vue-next'
import PlayerRollPreference from '@/features/play/dice/PlayerRollPreference.vue'
import AdventureLanguageHint from '@/features/create/AdventureLanguageHint.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { BUILTIN_MAP_BACKGROUNDS, MAP_BACKGROUND_ACCEPT } from '@/api/mapBackgrounds'
import { LOCALE_OPTIONS, useAppLocale } from '@/lib/i18n'
import { usePageGuide } from '@/components/guide/useGuidedTour'
import { CREATE_SECTION_PANEL_CLASS } from './createSectionPanel'

const playerRollMode = defineModel<string | number>('playerRollMode', { default: 'self' })
defineProps<{
  showPlayerRoll?: boolean
  hasAi?: boolean
  adventureContentLocale?: string
  adventureSupportedLocales?: string[]
  gameLanguage: string
  difficulty: 'easy' | 'standard' | 'hard'
  narrativePerspective: 'auto' | 'immersive' | 'third_person'
  storyMode: 'prose' | 'dialogue'
  supportsAdvancement: boolean
  advancementMode: 'milestone' | 'xp'
  advancementAuthority: 'ai_gm' | 'gm'
  gmStyleFollowWorld: boolean
  gmTone: string
  gmVerbosity: string
  gmPace: string
  gmCustomInstructions: string
  coverFileName: string
  coverPreview: string
  mapBackgroundChoice: string
  mapBackgroundFileName: string
  isSeedMode?: boolean
  isGalRule?: boolean
  bindQqGroup?: boolean
  botAdapterInstalled?: boolean
  botAdapterReady?: boolean
  botAdapterName?: string
}>()

const emit = defineEmits<{
  'update:gameLanguage': [val: string]
  'update:difficulty': [val: 'easy' | 'standard' | 'hard']
  'update:narrativePerspective': [val: 'auto' | 'immersive' | 'third_person']
  'update:storyMode': [val: 'prose' | 'dialogue']
  'update:advancementMode': [val: 'milestone' | 'xp']
  'update:advancementAuthority': [val: 'ai_gm' | 'gm']
  'update:gmStyleFollowWorld': [val: boolean]
  'update:gmTone': [val: string]
  'update:gmVerbosity': [val: string]
  'update:gmPace': [val: string]
  'update:gmCustomInstructions': [val: string]
  'update:mapBackgroundChoice': [val: string]
  'pick-cover': [file: File]
  'pick-map-background': [file: File]
  'clear-map-background': []
  'update:bindQqGroup': [val: boolean]
}>()

const { t } = useAppLocale()

usePageGuide('create-prefs', [
  { id: 'map-background', titleKey: 'createGuideMapTitle', bodyKey: 'mapBackgroundHint', target: '[data-guide-target="create-map-background"]', placement: 'top' },
  { id: 'agent', titleKey: 'guideAgentTitle', bodyKey: 'guideAgentBody', target: '[data-guide-target="df-agent-launcher"]' },
  { id: 'help', titleKey: 'createGuideHelpTitle', bodyKey: 'createGuideHelpBody', target: '[data-guide-target="help-button"]', placement: 'bottom' },
], { delayMs: 500 })
const coverInput = ref<HTMLInputElement | null>(null)
const mapBgInput = ref<HTMLInputElement | null>(null)

function onPickCover(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (file) emit('pick-cover', file)
}

function onPickMapBg(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (file) emit('pick-map-background', file)
}
</script>

<template>
  <div class="space-y-4">
    <AdventureLanguageHint :content-locale="adventureContentLocale" :supported-locales="adventureSupportedLocales" :language="gameLanguage" />
    <div v-if="showPlayerRoll" :class="CREATE_SECTION_PANEL_CLASS">
      <PlayerRollPreference v-model="playerRollMode" :has-ai="Boolean(hasAi)" />
    </div>
    <!-- Core Session Experience -->
    <div :class="[CREATE_SECTION_PANEL_CLASS, 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4']">
      <div class="space-y-1.5">
        <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('language') }}</label>
        <DfSelect :model-value="gameLanguage" size="sm" @update:model-value="emit('update:gameLanguage', String($event))">
          <option v-for="opt in LOCALE_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
        </DfSelect>
      </div>
      <div v-if="!isSeedMode" class="space-y-1.5">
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

    <!-- Authoritative Advancement Policy -->
    <div v-if="supportsAdvancement && !isSeedMode" :class="[CREATE_SECTION_PANEL_CLASS, 'grid grid-cols-1 sm:grid-cols-2 gap-4']">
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

    <!-- Host Narration Style Overrides (Follow World Toggle + Controlled Enum Selects) -->
    <div v-if="!isSeedMode" :class="[CREATE_SECTION_PANEL_CLASS, 'space-y-3']">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="space-y-0.5">
          <h3 class="text-xs font-semibold text-[var(--accent-strong)]">{{ t('gmStyleTitle') }}</h3>
          <p class="text-[11px] text-[var(--text-muted)]">{{ t('gmStyleHint') }}</p>
        </div>
        <label class="inline-flex items-center gap-2 text-xs text-[var(--text-secondary)] cursor-pointer">
          <span>{{ gmStyleFollowWorld ? t('gmStyleFollowWorld') : t('gmStyleOverrideCurrent') }}</span>
          <DfSwitch
            :model-value="!gmStyleFollowWorld"
            :label="t('gmStyleOverrideCurrent')"
            @update:model-value="emit('update:gmStyleFollowWorld', !$event)"
          />
        </label>
      </div>

      <template v-if="!gmStyleFollowWorld">
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div class="space-y-1">
            <label class="text-[11.5px] font-medium text-[var(--text-secondary)]">{{ t('gmStyleTone') }}</label>
            <DfSelect :model-value="gmTone" size="sm" @update:model-value="emit('update:gmTone', String($event))">
              <option value="">{{ t('gmStyleToneDefault') }}</option>
              <option value="literary">{{ t('gmStyleToneLiterary') }}</option>
              <option value="direct">{{ t('gmStyleToneDirect') }}</option>
              <option value="humorous">{{ t('gmStyleToneHumorous') }}</option>
              <option value="dark">{{ t('gmStyleToneDark') }}</option>
            </DfSelect>
          </div>
          <div class="space-y-1">
            <label class="text-[11.5px] font-medium text-[var(--text-secondary)]">{{ t('gmStyleVerbosity') }}</label>
            <DfSelect :model-value="gmVerbosity" size="sm" @update:model-value="emit('update:gmVerbosity', String($event))">
              <option value="brief">{{ t('gmStyleVerbosityBrief') }}</option>
              <option value="normal">{{ t('gmStyleVerbosityNormal') }}</option>
              <option value="detailed">{{ t('gmStyleVerbosityDetailed') }}</option>
            </DfSelect>
          </div>
          <div class="space-y-1">
            <label class="text-[11.5px] font-medium text-[var(--text-secondary)]">{{ t('gmStylePace') }}</label>
            <DfSelect :model-value="gmPace" size="sm" @update:model-value="emit('update:gmPace', String($event))">
              <option value="slow">{{ t('gmStylePaceSlow') }}</option>
              <option value="normal">{{ t('gmStylePaceNormal') }}</option>
              <option value="fast">{{ t('gmStylePaceFast') }}</option>
            </DfSelect>
          </div>
        </div>
        <div class="space-y-1">
          <label for="create-gm-custom-instructions" class="text-[11.5px] font-medium text-[var(--text-secondary)]">{{ t('gmStyleCustom') }}</label>
          <DfTextarea
            id="create-gm-custom-instructions"
            :model-value="gmCustomInstructions"
            :rows="2"
            maxlength="2000"
            :placeholder="t('gmStyleCustomPlaceholder')"
            class="rounded-lg p-2.5 text-xs"
            @update:model-value="emit('update:gmCustomInstructions', String($event))"
          />
        </div>
      </template>
    </div>

    <!-- Optional QQ group binding after creation -->
    <div v-if="!isSeedMode && !isGalRule" :class="[CREATE_SECTION_PANEL_CLASS, 'space-y-2']">
      <div class="flex items-center justify-between gap-3">
        <div class="space-y-0.5">
          <span class="block text-xs font-semibold text-[var(--text-primary)]">{{ t('createBotBindTitle') }}</span>
          <span class="block text-[11px] text-[var(--text-muted)]">{{ t('createBotBindHint') }}</span>
        </div>
        <DfSwitch :model-value="Boolean(bindQqGroup)" :label="t('createBotBindTitle')" @update:model-value="emit('update:bindQqGroup', $event)" />
      </div>
      <p v-if="botAdapterReady" class="text-[11px] text-[var(--success)]">{{ t('createBotBindAdapterReady', { name: botAdapterName || 'QQ' }) }}</p>
      <p v-else class="text-[11px] text-[var(--warning)]">{{ botAdapterInstalled ? t('createBotBindAdapterStopped') : t('createBotBindAdapterMissing') }}</p>
    </div>

    <!-- Custom Cover Upload -->
    <div :class="[CREATE_SECTION_PANEL_CLASS, 'space-y-2']">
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

    <!-- Map Background Picker -->
    <div v-if="!isSeedMode && !isGalRule" data-guide-target="create-map-background" :class="[CREATE_SECTION_PANEL_CLASS, 'space-y-3']">
      <input ref="mapBgInput" type="file" :accept="MAP_BACKGROUND_ACCEPT" class="hidden" @change="onPickMapBg" />
      <div class="flex items-center gap-2 text-xs font-semibold text-[var(--text-secondary)]">
        <MapIcon class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
        <span>{{ t('mapBackgroundTitle') }}</span>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <DfSelect
          :model-value="mapBackgroundChoice"
          size="sm"
          class="w-full sm:min-w-[200px] sm:w-auto"
          :disabled="Boolean(mapBackgroundFileName)"
          @update:model-value="emit('update:mapBackgroundChoice', String($event))"
        >
          <option value="auto">{{ t('mapBackgroundAuto') }}</option>
          <option value="none">{{ t('mapBackgroundNone') }}</option>
          <option v-for="bg in BUILTIN_MAP_BACKGROUNDS" :key="bg.id" :value="`builtin:${bg.id}`">
            {{ t(`mapBackground_${bg.id}`) }}
          </option>
        </DfSelect>
        <DfButton size="sm" variant="outline" @click="mapBgInput?.click()">
          <ImagePlus class="h-3.5 w-3.5" /><span>{{ t('mapBackgroundUpload') }}</span>
        </DfButton>
        <span v-if="mapBackgroundFileName" class="inline-flex items-center gap-1.5 text-xs text-[var(--accent-strong)]">
          <span class="truncate max-w-[180px]">{{ mapBackgroundFileName }}</span>
          <button type="button" class="h-8 w-8 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="emit('clear-map-background')" :aria-label="t('clearMapBackground')">
            <X class="h-3.5 w-3.5" />
          </button>
        </span>
      </div>
    </div>
  </div>
</template>
