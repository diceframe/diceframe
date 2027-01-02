<script setup lang="ts">
import { computed } from 'vue'
import { Sparkles, User } from 'lucide-vue-next'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import type { CharacterCard, RuleSummary } from '@/api/types'
import { CREATE_SECTION_PANEL_CLASS } from '@/pages/create/createSectionPanel'
import type { PartyDraft } from '@/pages/create/CreatePartyStep.vue'
import { useAppLocale } from '@/lib/i18n'
import InitialCastEditor from './InitialCastEditor.vue'
import { countAdventurePresetNpcs, type InitialCastDraft } from './initialCast'

interface RuleClassPreset {
  id?: string
  name?: string
  description?: string
}

const initialCast = defineModel<InitialCastDraft[]>('initialCast', { default: () => [] })

const props = withDefaults(defineProps<{
  party: PartyDraft[]
  cards: CharacterCard[]
  selectedRule?: RuleSummary | null
  selectedAdventure?: Record<string, unknown> | null
  gameLanguage: string
  importEmbeddedLore: boolean
}>(), {
  selectedRule: null,
  selectedAdventure: null,
})

const emit = defineEmits<{
  'update:importEmbeddedLore': [val: boolean]
  'update-seat': [index: number, patch: Partial<PartyDraft>]
  'refresh-cards': []
}>()

const { t } = useAppLocale()

const protagonist = computed<PartyDraft>(() => props.party[0] || {
  id: 'seat-1',
  character_name: '',
  race: '',
  class: '',
  background: '',
  control: 'human',
})

const identityPresets = computed<RuleClassPreset[]>(() => {
  const raw = (props.selectedRule as Record<string, unknown> | null | undefined)?.classes
  if (!Array.isArray(raw)) return []
  return raw
    .filter((item): item is RuleClassPreset => Boolean(item && typeof item === 'object'))
    .map(item => ({
      id: String(item.id || item.name || ''),
      name: String(item.name || '').trim(),
      description: String(item.description || '').trim(),
    }))
    .filter(item => Boolean(item.name))
})

const presetNpcCount = computed(() => countAdventurePresetNpcs(props.selectedAdventure))

function updateProtagonist(patch: Partial<PartyDraft>) {
  emit('update-seat', 0, patch)
}

function selectIdentityPreset(preset: RuleClassPreset) {
  const nextName = preset.name || ''
  updateProtagonist({ class: protagonist.value.class === nextName ? '' : nextName })
}
</script>

<template>
  <div class="space-y-4" data-testid="create-gal-cast-step">
    <!-- Upper Section: Protagonist -->
    <section :class="[CREATE_SECTION_PANEL_CLASS, 'space-y-4']">
      <div class="flex flex-wrap items-start justify-between gap-2">
        <div class="space-y-0.5">
          <h3 class="text-sm font-semibold text-[var(--text-primary)] inline-flex items-center gap-1.5">
            <User class="h-4 w-4 text-[var(--accent-strong)]" aria-hidden="true" />
            <span>{{ t('galProtagonistSectionTitle') }}</span>
          </h3>
          <p class="text-xs text-[var(--text-muted)]">{{ t('galProtagonistSectionHint') }}</p>
        </div>
        <DfBadge variant="accent" size="sm">
          <Sparkles class="h-3 w-3" aria-hidden="true" />
          <span>{{ t('galSoloModeBadge') }}</span>
        </DfBadge>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <DfField :label="t('galProtagonistNameLabel')">
          <DfInput
            :model-value="protagonist.character_name"
            :placeholder="t('galProtagonistNamePlaceholder')"
            data-testid="gal-protagonist-name"
            @update:model-value="updateProtagonist({ character_name: String($event) })"
          />
        </DfField>
        <DfField :label="t('galProtagonistIdentityLabel')">
          <DfInput
            :model-value="protagonist.class"
            :placeholder="t('galProtagonistIdentityPlaceholder')"
            data-testid="gal-protagonist-identity"
            @update:model-value="updateProtagonist({ class: String($event) })"
          />
        </DfField>
      </div>

      <div v-if="identityPresets.length" class="flex flex-wrap items-center gap-1.5">
        <span class="text-xs text-[var(--text-muted)] mr-1">{{ t('galProtagonistPresetLabel') }}</span>
        <DfButton
          v-for="preset in identityPresets"
          :key="preset.id || preset.name"
          size="xs"
          :variant="protagonist.class === preset.name ? 'accent-soft' : 'outline'"
          :title="preset.description || preset.name"
          :aria-pressed="protagonist.class === preset.name"
          @click="selectIdentityPreset(preset)"
        >
          {{ preset.name }}
        </DfButton>
      </div>

      <DfField :label="t('galProtagonistBioLabel')">
        <DfTextarea
          :model-value="protagonist.background"
          :rows="2"
          :placeholder="t('galProtagonistBioPlaceholder')"
          class="text-xs"
          data-testid="gal-protagonist-bio"
          @update:model-value="updateProtagonist({ background: String($event) })"
        />
      </DfField>
    </section>

    <!-- Lower Section: Cast / Heroines / NPCs (initial_cast) -->
    <section :class="[CREATE_SECTION_PANEL_CLASS, 'space-y-3']">
      <div class="flex flex-wrap items-center justify-end gap-2 pb-1 border-b border-[var(--border-subtle)]">
        <label class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)] cursor-pointer">
          <DfSwitch
            :model-value="importEmbeddedLore"
            :label="t('galCastImportLoreLabel')"
            @update:model-value="emit('update:importEmbeddedLore', $event)"
          />
          <span>{{ t('galCastImportLoreLabel') }}</span>
        </label>
      </div>

      <InitialCastEditor
        v-model="initialCast"
        :cards="cards"
        :language="gameLanguage"
        :import-embedded-lore="importEmbeddedLore"
        :preset-npc-count="presetNpcCount"
        @refresh-cards="emit('refresh-cards')"
      />
    </section>
  </div>
</template>
