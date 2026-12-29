<script setup lang="ts">
import { computed, ref } from 'vue'
import { ImagePlus, Sparkles } from 'lucide-vue-next'
import DfInput from '@/components/ui/DfInput.vue'
import PortraitImage from '@/components/PortraitImage.vue'
import PortraitPickerModal from '@/pages/characters/PortraitPickerModal.vue'
import VoicePicker from '@/components/common/VoicePicker.vue'
import type { CharacterPortrait } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import BuilderFightingStylePicker from './BuilderFightingStylePicker.vue'
import type { BuilderChoicesCatalog, BuilderMode, BuilderQuickPreset } from './builderTypes'

const props = defineProps<{
  ruleId: string
  language: string
  mode: BuilderMode
  catalog: BuilderChoicesCatalog
  name: string
  alignment: string
  classRef: string
  speciesRef: string
  backgroundRef: string
  fightingStyleRef?: string
  selectedPresetId: string
  portrait: CharacterPortrait | null
  voiceProfile: string
  targetLevel: number
  showTargetLevel?: boolean
  loading?: boolean
}>()

const emit = defineEmits<{
  'update:name': [val: string]
  'update:alignment': [val: string]
  'update:portrait': [val: CharacterPortrait | null]
  'update:voiceProfile': [val: string]
  'update:targetLevel': [val: number]
  'select-class': [ref: string]
  'select-species': [ref: string]
  'select-background': [ref: string]
  'select-fighting-style': [ref: string | undefined]
  'apply-preset': [preset: BuilderQuickPreset]
}>()

const { t } = useAppLocale()
const portraitPickerOpen = ref(false)
const levelOptions = Array.from({ length: 20 }, (_, i) => i + 1)

const alignmentOptions = computed(() => {
  const base = [
    { value: 'lawful_good', code: 'LG', label: t('dossierTerm_lawful_good') },
    { value: 'neutral_good', code: 'NG', label: t('dossierTerm_neutral_good') },
    { value: 'chaotic_good', code: 'CG', label: t('dossierTerm_chaotic_good') },
    { value: 'lawful_neutral', code: 'LN', label: t('dossierTerm_lawful_neutral') },
    { value: 'neutral', code: 'N', label: t('dossierTerm_neutral') },
    { value: 'chaotic_neutral', code: 'CN', label: t('dossierTerm_chaotic_neutral') },
  ]
  if (props.mode === 'expert') {
    base.push(
      { value: 'lawful_evil', code: 'LE', label: t('dossierTerm_lawful_evil') },
      { value: 'neutral_evil', code: 'NE', label: t('dossierTerm_neutral_evil') },
      { value: 'chaotic_evil', code: 'CE', label: t('dossierTerm_chaotic_evil') },
    )
  }
  return base
})
</script>

<template>
  <div class="space-y-4">
    <!-- Quick Presets Strip (highlighted in Quick mode, always accessible) -->
    <section v-if="catalog.quick_presets.length" class="rounded-xl border border-[var(--accent-border)]/65 bg-[var(--accent-soft)]/25 p-3.5 space-y-2.5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
          <Sparkles class="h-3.5 w-3.5" />{{ t('builderQuickPresetsTitle') }}
        </span>
        <span class="text-[11px] text-[var(--text-muted)]">{{ t('builderQuickPresetsHint') }}</span>
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
        <button
          v-for="preset in catalog.quick_presets"
          :key="preset.id"
          type="button"
          :data-testid="`quick-preset-${preset.id}`"
          class="rounded-xl border px-3 py-2 text-left transition-colors cursor-pointer space-y-0.5"
          :class="selectedPresetId === preset.id
            ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)]/70 text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/85 text-[var(--text-primary)] hover:border-[var(--accent-border)]'"
          @click="emit('apply-preset', preset)"
        >
          <div class="text-xs font-bold truncate">{{ preset.name }}</div>
          <p v-if="preset.summary" class="text-[11px] text-[var(--text-muted)] line-clamp-2">{{ preset.summary }}</p>
        </button>
      </div>
    </section>

    <!-- Core Identity: Portrait, Name, Alignment, Starting Level, Voice -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-3">
      <div class="flex flex-wrap items-start gap-3">
        <button
          type="button"
          class="group relative h-14 w-14 rounded-xl overflow-hidden border border-[var(--accent-border)]/65 shrink-0 cursor-pointer"
          :title="t('changeAvatar')"
          @click="portraitPickerOpen = true"
        >
          <PortraitImage :portrait="portrait" :rule-id="ruleId" :seed="name || classRef || 'hero'" :name="name || t('characterName')" :size="56" />
          <span class="absolute bottom-0.5 right-0.5 sm:inset-0 sm:bottom-auto sm:right-auto h-5 w-5 sm:h-auto sm:w-auto rounded-md sm:rounded-none bg-black/70 sm:bg-black/45 opacity-100 sm:opacity-0 sm:group-hover:opacity-100 transition-opacity grid place-items-center">
            <ImagePlus class="h-3 w-3 sm:h-4 sm:w-4 text-white" />
          </span>
        </button>

        <div class="flex-1 min-w-[200px] grid grid-cols-1 gap-2.5" :class="showTargetLevel ? 'sm:grid-cols-3' : 'sm:grid-cols-2'">
          <label class="space-y-1">
            <span class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('characterName') }} *</span>
            <DfInput
              :model-value="name"
              :placeholder="t('characterNamePlaceholder')"
              @update:model-value="emit('update:name', String($event))"
            />
          </label>

          <label class="space-y-1">
            <span class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('dossierAlignment') }}</span>
            <select
              :value="alignment"
              class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
              @change="emit('update:alignment', ($event.target as HTMLSelectElement).value)"
            >
              <option v-for="opt in alignmentOptions" :key="opt.value" :value="opt.value">{{ opt.code }} · {{ opt.label }}</option>
            </select>
          </label>

          <label v-if="showTargetLevel" class="space-y-1">
            <span class="text-[11px] font-medium text-[var(--text-secondary)]">{{ t('builderTargetLevelLabel') }}</span>
            <select
              :value="targetLevel"
              class="h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
              @change="emit('update:targetLevel', Number(($event.target as HTMLSelectElement).value) || 1)"
            >
              <option v-for="lvl in levelOptions" :key="lvl" :value="lvl">Lv.{{ lvl }}</option>
            </select>
          </label>
        </div>
      </div>

      <VoicePicker
        :model-value="voiceProfile"
        :language="language"
        compact
        class="w-full"
        @update:model-value="emit('update:voiceProfile', $event)"
      />
    </section>

    <!-- Class Picker -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2.5" data-testid="builder-class-picker">
      <div class="flex items-center justify-between gap-2">
        <h4 class="text-xs font-semibold text-[var(--text-primary)]">{{ t('characterClass') }} *</h4>
        <span class="text-[11px] text-[var(--text-muted)]">{{ catalog.classes.length }}</span>
      </div>
      <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2">
        <button
          v-for="item in catalog.classes"
          :key="item.ref"
          type="button"
          :data-testid="`builder-class-${item.ref}`"
          class="rounded-xl border px-3 py-2 text-left transition-colors cursor-pointer space-y-0.5"
          :class="classRef === item.ref
            ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-primary)] hover:border-[var(--accent-border)]'"
          @click="emit('select-class', item.ref)"
        >
          <div class="text-xs font-semibold truncate">{{ item.name }}</div>
          <p v-if="item.description || item.summary" class="text-[10.5px] text-[var(--text-muted)] line-clamp-2">
            {{ item.description || item.summary }}
          </p>
        </button>
      </div>
    </section>

    <BuilderFightingStylePicker
      v-if="catalog.fighting_styles.length"
      :options="catalog.fighting_styles"
      :selected-ref="fightingStyleRef || ''"
      @select="emit('select-fighting-style', $event)"
    />

    <!-- Species Picker -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2.5" data-testid="builder-species-picker">
      <div class="flex items-center justify-between gap-2">
        <h4 class="text-xs font-semibold text-[var(--text-primary)]">{{ t('race') }} *</h4>
        <span class="text-[11px] text-[var(--text-muted)]">{{ catalog.species.length }}</span>
      </div>
      <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2">
        <button
          v-for="item in catalog.species"
          :key="item.ref"
          type="button"
          class="rounded-xl border px-3 py-2 text-left transition-colors cursor-pointer space-y-0.5"
          :class="speciesRef === item.ref
            ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-primary)] hover:border-[var(--accent-border)]'"
          @click="emit('select-species', item.ref)"
        >
          <div class="text-xs font-semibold truncate">{{ item.name }}</div>
          <p v-if="item.description || item.summary" class="text-[10.5px] text-[var(--text-muted)] line-clamp-2">
            {{ item.description || item.summary }}
          </p>
        </button>
      </div>
    </section>

    <!-- Background Picker -->
    <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2.5" data-testid="builder-background-picker">
      <div class="flex items-center justify-between gap-2">
        <h4 class="text-xs font-semibold text-[var(--text-primary)]">{{ t('background') }} *</h4>
        <span class="text-[11px] text-[var(--text-muted)]">{{ catalog.backgrounds.length }}</span>
      </div>
      <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2">
        <button
          v-for="item in catalog.backgrounds"
          :key="item.ref"
          type="button"
          class="rounded-xl border px-3 py-2 text-left transition-colors cursor-pointer space-y-0.5"
          :class="backgroundRef === item.ref
            ? 'border-[var(--accent-strong)] bg-[var(--accent-soft)] text-[var(--accent-strong)]'
            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-primary)] hover:border-[var(--accent-border)]'"
          @click="emit('select-background', item.ref)"
        >
          <div class="text-xs font-semibold truncate">{{ item.name }}</div>
          <p v-if="item.description || item.summary" class="text-[10.5px] text-[var(--text-muted)] line-clamp-2">
            {{ item.description || item.summary }}
          </p>
        </button>
      </div>
    </section>

    <PortraitPickerModal
      :open="portraitPickerOpen"
      :current="portrait"
      :rule-id="ruleId"
      :seed="name || classRef || 'hero'"
      @close="portraitPickerOpen = false"
      @select="(p) => { emit('update:portrait', p); portraitPickerOpen = false }"
    />
  </div>
</template>
