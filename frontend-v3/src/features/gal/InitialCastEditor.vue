<script setup lang="ts">
import { computed, ref } from 'vue'
import { Heart, ImagePlus, Plus, Trash2, UserPlus } from 'lucide-vue-next'
import DfAlert from '@/components/ui/DfAlert.vue'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfField from '@/components/ui/DfField.vue'
import DfFilePicker from '@/components/ui/DfFilePicker.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import StandingPortraitDrawer from '@/features/portraits/StandingPortraitDrawer.vue'
import type { StandingPortraitDraftPayload } from '@/api/modules/standingPortraits'
import { charactersApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { CharacterCard } from '@/api/types'
import { fileToRawBase64 } from '@/lib/browser'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import {
  castMemberFromCard,
  clampAffection,
  createEmptyCastMember,
  type InitialCastDraft,
} from './initialCast'

const cast = defineModel<InitialCastDraft[]>({ default: () => [] })

const props = withDefaults(defineProps<{
  cards?: CharacterCard[]
  language?: string
  importEmbeddedLore?: boolean
  presetNpcCount?: number
  compact?: boolean
}>(), {
  cards: () => [],
  language: '',
  importEmbeddedLore: true,
  presetNpcCount: 0,
  compact: false,
})

const emit = defineEmits<{
  'refresh-cards': []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const selectedCardId = ref('')
const importing = ref(false)
const stImportFile = ref<File | null>(null)
const drawerOpen = ref(false)
const activeMemberId = ref('')

const activeMember = computed(() =>
  cast.value.find(item => item.id === activeMemberId.value) || null,
)

function addManualMember() {
  cast.value = [...cast.value, createEmptyCastMember()]
}

function addFromCard() {
  const id = selectedCardId.value
  if (!id) return
  const card = props.cards.find(c => String(c.card_id || c.id) === id)
  if (!card) return
  cast.value = [...cast.value, castMemberFromCard(card)]
  selectedCardId.value = ''
}

function removeMember(index: number) {
  if (index < 0 || index >= cast.value.length) return
  const next = [...cast.value]
  next.splice(index, 1)
  cast.value = next
}

function updateMember(index: number, patch: Partial<InitialCastDraft>) {
  const target = cast.value[index]
  if (!target) return
  const next = [...cast.value]
  next[index] = {
    ...target,
    ...patch,
    ...(patch.initial_affection !== undefined
      ? { initial_affection: clampAffection(patch.initial_affection) }
      : {}),
  }
  cast.value = next
}

function openPortraitDrawer(member: InitialCastDraft) {
  activeMemberId.value = member.id
  drawerOpen.value = true
}

function handleSavePortraitDraft(payload: StandingPortraitDraftPayload) {
  const idx = cast.value.findIndex(item => item.id === activeMemberId.value)
  if (idx < 0) return
  updateMember(idx, {
    standing_portrait: payload.standing_portrait,
    standing_portrait_expressions: payload.standing_portrait_expressions,
    voice_profile: payload.voice_profile,
    live2d_model_url: payload.live2d_model_url,
    live2d_controls: payload.live2d_controls,
  })
}

async function handleImportStAsNpc(file: File | null) {
  if (!file) return
  importing.value = true
  try {
    const res = await charactersApi.importCards({
      file_name: file.name,
      file_data: await fileToRawBase64(file),
      target: 'character_card',
      include_character_book: props.importEmbeddedLore,
    })
    const imported = res.card || res.cards?.[0]
    if (imported) {
      cast.value = [...cast.value, castMemberFromCard(imported)]
    } else {
      cast.value = [
        ...cast.value,
        createEmptyCastMember({ name: file.name.replace(/\.[^.]+$/, '') }),
      ]
    }
    emit('refresh-cards')
    toast.success(t('galCastStImported'))
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    importing.value = false
    stImportFile.value = null
  }
}

function hasStandingPortrait(member: InitialCastDraft): boolean {
  return Boolean(member.standing_portrait?.asset_id)
}

function expressionCount(member: InitialCastDraft): number {
  return Object.keys(member.standing_portrait_expressions || {}).length
}
</script>

<template>
  <section class="space-y-3" data-testid="initial-cast-editor">
    <div class="flex flex-wrap items-start justify-between gap-2">
      <div class="space-y-0.5">
        <div class="flex items-center gap-2">
          <h3 class="text-sm font-semibold text-[var(--text-primary)]">
            {{ t('galCastSectionTitle') }}
          </h3>
          <DfBadge v-if="cast.length" variant="accent" size="sm">{{ cast.length }}</DfBadge>
        </div>
        <p v-if="!compact" class="text-xs text-[var(--text-muted)]">
          {{ t('galCastSectionHint') }}
        </p>
      </div>

      <DfButton
        size="xs"
        variant="primary"
        data-testid="add-cast-member-btn"
        @click="addManualMember"
      >
        <Plus class="h-3.5 w-3.5" aria-hidden="true" />
        <span>{{ t('galCastAddManualBtn') }}</span>
      </DfButton>
    </div>

    <DfFilePicker
      v-model:file="stImportFile"
      accept=".json,.png,application/json,image/png"
      :disabled="importing"
      :button-label="t('galCastImportStBtn')"
      :placeholder="t('galCastImportStHint')"
      data-testid="initial-cast-st-picker"
      @change="handleImportStAsNpc"
    />

    <DfAlert v-if="presetNpcCount > 0" variant="info">
      {{ t('galCastAdventurePresetHint', { count: presetNpcCount }) }}
    </DfAlert>

    <div v-if="cards.length" class="flex flex-wrap items-center gap-2">
      <DfSelect
        v-model="selectedCardId"
        size="sm"
        class="min-w-[200px] flex-1 sm:flex-none"
        :aria-label="t('galCastFromLibraryPlaceholder')"
        data-testid="cast-library-select"
      >
        <option value="">{{ t('galCastFromLibraryPlaceholder') }}</option>
        <option
          v-for="card in cards"
          :key="String(card.card_id || card.id)"
          :value="String(card.card_id || card.id)"
        >
          {{ card.character_name }}{{ card.class ? ` · ${card.class}` : '' }}
        </option>
      </DfSelect>
      <DfButton
        size="sm"
        variant="accent-soft"
        :disabled="!selectedCardId"
        data-testid="add-cast-from-library-btn"
        @click="addFromCard"
      >
        <UserPlus class="h-3.5 w-3.5" aria-hidden="true" />
        <span>{{ t('galCastAddFromLibraryBtn') }}</span>
      </DfButton>
    </div>

    <DfEmptyState
      v-if="!cast.length"
      :icon="UserPlus"
      :title="t('galCastEmptyTitle')"
      :description="t('galCastEmptyDesc')"
      class="py-6"
    />

    <div v-else class="space-y-3">
      <article
        v-for="(member, idx) in cast"
        :key="member.id"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3.5 space-y-3"
        :data-testid="`cast-member-card-${idx}`"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-2">
            <DfBadge variant="neutral" size="sm">#{{ idx + 1 }}</DfBadge>
            <DfBadge v-if="hasStandingPortrait(member)" variant="success" size="sm">
              {{ t('galCastPortraitReady') }}
            </DfBadge>
            <DfBadge v-if="expressionCount(member)" variant="info" size="sm">
              {{ t('galCastExpressionCount', { count: expressionCount(member) }) }}
            </DfBadge>
            <DfBadge v-if="member.voice_profile" variant="accent" size="sm">
              {{ t('galCastVoiceReady') }}
            </DfBadge>
          </div>
          <div class="flex items-center gap-1.5">
            <DfButton
              size="xs"
              variant="accent-soft"
              :data-testid="`cast-portrait-btn-${idx}`"
              @click="openPortraitDrawer(member)"
            >
              <ImagePlus class="h-3.5 w-3.5" aria-hidden="true" />
              <span>{{ t('galCastPortraitVoiceBtn') }}</span>
            </DfButton>
            <DfButton
              size="icon"
              variant="ghost"
              class="h-8 w-8 text-[var(--text-muted)] hover:text-[var(--danger)]"
              :aria-label="t('galCastRemoveBtn')"
              :title="t('galCastRemoveBtn')"
              @click="removeMember(idx)"
            >
              <Trash2 class="h-3.5 w-3.5" aria-hidden="true" />
            </DfButton>
          </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-[1fr_140px] gap-2.5">
          <DfField :label="t('galCastNameLabel')">
            <DfInput
              :model-value="member.name"
              :placeholder="t('galCastNamePlaceholder')"
              @update:model-value="updateMember(idx, { name: String($event) })"
            />
          </DfField>
          <DfField :label="t('galCastAffectionLabel')">
            <div class="relative flex items-center">
              <Heart class="h-3.5 w-3.5 text-[var(--accent-strong)] absolute left-2.5 pointer-events-none" aria-hidden="true" />
              <DfInput
                type="number"
                class="pl-8"
                :model-value="member.initial_affection"
                @update:model-value="updateMember(idx, { initial_affection: clampAffection($event) })"
              />
            </div>
          </DfField>
        </div>

        <DfField :label="t('galCastPersonaLabel')">
          <DfTextarea
            :model-value="member.persona"
            :rows="2"
            :placeholder="t('galCastPersonaPlaceholder')"
            class="text-xs"
            @update:model-value="updateMember(idx, { persona: String($event) })"
          />
        </DfField>
      </article>
    </div>

    <StandingPortraitDrawer
      v-model:open="drawerOpen"
      :character-name="activeMember?.name || ''"
      :language="language"
      :initial-prompt="activeMember?.persona || ''"
      :standing-portrait="activeMember?.standing_portrait || null"
      :standing-portrait-expressions="activeMember?.standing_portrait_expressions || null"
      :voice-profile="activeMember?.voice_profile || ''"
      :live2d-model-url="activeMember?.live2d_model_url || ''"
      :live2d-controls="activeMember?.live2d_controls || null"
      @save-draft="handleSavePortraitDraft"
    />
  </section>
</template>
