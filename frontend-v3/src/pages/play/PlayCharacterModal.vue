<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowUpCircle, Check, X } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import CharacterSheetForm, { type CharacterFormDraft, type RuleAttrSpec } from '@/components/character/CharacterSheetForm.vue'
import RoleplayProfileEditor, { type RoleplayProfile } from '@/components/common/RoleplayProfileEditor.vue'
import PersonaProfileEditor from '@/pages/characters/PersonaProfileEditor.vue'
import { blankPersonaProfile, personaProfileOf, personaProfilePayload, type PersonaProfileFields } from '@/pages/characters/personaProfile'
import VoicePicker from '@/components/common/VoicePicker.vue'
import StandingPortraitField from '@/features/portraits/StandingPortraitField.vue'
import type { StandingPortraitExpressions, StandingPortraitRef } from '@/api/modules/standingPortraits'
import AdvancementWorkbenchHost from '@/features/rulesets/workbench/components/AdvancementWorkbenchHost.vue'
import GmAuthoritativeAdjustPanel from './GmAuthoritativeAdjustPanel.vue'
import { gamesApi } from '@/api/endpoints'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import { errorMessage } from '@/api/client'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  open: boolean
  gameKey: string
  player: PlayerSeat | null
  ruleId?: string
  isGm?: boolean
}>()

const emit = defineEmits<{ close: []; refresh: [] }>()
const { locale, t } = useAppLocale()
const toast = useToastStore()

const draft = ref<CharacterFormDraft>({
  character_name: '',
  race: '',
  class: '',
  level: 1,
  hp: 10,
  max_hp: 10,
  background: '',
  portrait: null,
  attributes: {},
  skills: [],
})

const saving = ref(false)
const advModalOpen = ref(false)
const voiceProfile = ref('')
const standingPortrait = ref<StandingPortraitRef | null>(null)
const standingPortraitExpressions = ref<StandingPortraitExpressions>({})
const standingPortraitDirty = ref(false)
const roleplayProfile = ref<RoleplayProfile | null>(null)
const personaProfile = ref<PersonaProfileFields>(blankPersonaProfile())
const proposals = ref<Array<Record<string, unknown>>>([])

const isAuthoritative = computed(() =>
  Boolean((props.player?.character_sheet as Record<string, unknown> | undefined)?.ruleset_character),
)

const ruleAttrSpecs = computed<RuleAttrSpec[]>(() =>
  Object.keys(draft.value.attributes || {}).map(k => ({ key: k, min: 1, max: 100 })),
)

function syncFromPlayer() {
  const p = props.player
  if (!p) return
  const sheet = (p.character_sheet || {}) as Record<string, unknown>
  const rawSkills = Array.isArray(sheet.skills) ? sheet.skills : []
  draft.value = {
    character_name: p.character_name || '',
    race: String(sheet.race || ''),
    class: String(sheet.class || ''),
    level: Number(sheet.level || 1),
    hp: Number(sheet.hp ?? 10),
    max_hp: Number(sheet.max_hp ?? 10),
    background: String(sheet.background || ''),
    portrait: ((p as unknown as Record<string, unknown>).portrait || sheet.portrait || null) as CharacterFormDraft['portrait'],
    attributes: sheet.attributes && typeof sheet.attributes === 'object' ? { ...(sheet.attributes as Record<string, number>) } : {},
    skills: rawSkills.map(s =>
      typeof s === 'string'
        ? { name: s, value: '' }
        : {
            ...(s as Record<string, unknown>),
            name: String((s as Record<string, unknown>).name || ''),
            value: ((s as Record<string, unknown>).value ?? '') as string | number,
            effect: String((s as Record<string, unknown>).effect || ''),
          },
    ),
  }
  voiceProfile.value = String(sheet.voice_profile || '')
  const sp = sheet.standing_portrait && typeof sheet.standing_portrait === 'object' ? (sheet.standing_portrait as StandingPortraitRef) : null
  standingPortrait.value = sp && sp.kind === 'upload' && sp.asset_id ? { ...sp } : null
  standingPortraitExpressions.value = sheet.standing_portrait_expressions && typeof sheet.standing_portrait_expressions === 'object'
    ? { ...(sheet.standing_portrait_expressions as StandingPortraitExpressions) }
    : {}
  standingPortraitDirty.value = false
  roleplayProfile.value = (sheet.roleplay_profile || null) as RoleplayProfile | null
  personaProfile.value = personaProfileOf(sheet)
  advModalOpen.value = false
}

async function loadProposals() {
  if (!props.gameKey) return
  try {
    const res = await gamesApi.sheetProposals(props.gameKey)
    const targetUid = props.player?.user_id || ''
    proposals.value = (res.proposals || []).filter((p) => {
      const status = String(p.status || 'pending')
      if (status !== 'pending') return false
      if (targetUid && p.user_id && String(p.user_id) !== targetUid) return false
      return true
    })
  } catch {
    proposals.value = []
  }
}

function serializeSkillForSave(skill: CharacterFormDraft['skills'][number]): Record<string, unknown> {
  const { effect: rawEffect, ...rest } = skill
  const trimmedEffect = String(rawEffect || '').trim()
  return {
    ...rest,
    name: skill.name.trim(),
    value: skill.value === '' ? 0 : Number(skill.value),
    ...(trimmedEffect ? { effect: trimmedEffect } : {}),
  }
}

async function saveSheet() {
  if (!props.player) return
  saving.value = true
  try {
    const standingPayload = standingPortraitDirty.value || standingPortrait.value || Object.keys(standingPortraitExpressions.value || {}).length
      ? {
          standing_portrait: standingPortrait.value,
          standing_portrait_expressions: Object.keys(standingPortraitExpressions.value || {}).length
            ? standingPortraitExpressions.value
            : null,
        }
      : {}
    if (isAuthoritative.value) {
      await gamesApi.updateCharacterProfile(props.gameKey, props.player.user_id, {
        character_name: draft.value.character_name.trim(),
        portrait: draft.value.portrait,
        roleplay_profile: roleplayProfile.value,
        profile: personaProfilePayload(personaProfile.value, { includeBackstory: false }),
      })
    } else if (!props.isGm) {
      await gamesApi.updateCharacter(props.gameKey, props.player.user_id, {
        character_name: draft.value.character_name.trim(),
        race: draft.value.race.trim(),
        background: draft.value.background.trim(),
        portrait: draft.value.portrait,
        ...standingPayload,
        voice_profile: voiceProfile.value || null,
        roleplay_profile: roleplayProfile.value,
        profile: personaProfilePayload(personaProfile.value, { includeBackstory: false }),
      })
    } else {
      await gamesApi.updateCharacter(props.gameKey, props.player.user_id, {
        character_name: draft.value.character_name.trim(),
        race: draft.value.race.trim(),
        class: draft.value.class.trim(),
        level: Number(draft.value.level) || 1,
        hp: Number(draft.value.hp) || 0,
        max_hp: Number(draft.value.max_hp) || 1,
        background: draft.value.background.trim(),
        portrait: draft.value.portrait,
        ...standingPayload,
        voice_profile: voiceProfile.value || null,
        roleplay_profile: roleplayProfile.value,
        profile: personaProfilePayload(personaProfile.value, { includeBackstory: false }),
        attributes: Object.keys(draft.value.attributes).length ? draft.value.attributes : undefined,
        skills: draft.value.skills
          .filter(s => s.name.trim())
          .map(serializeSkillForSave),
      })
    }
    toast.success(t('characterSaved'))
    emit('refresh')
    emit('close')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

function onAdvancementApplied() {
  toast.success(t('applyLevelUp'))
  advModalOpen.value = false
  emit('refresh')
}

async function resolveProposal(id: string, approved: boolean) {
  try {
    await gamesApi.resolveSheetProposal(props.gameKey, id, approved)
    await loadProposals()
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  }
}

watch(() => props.open, (v) => {
  if (v) {
    syncFromPlayer()
    void loadProposals()
  }
})
</script>

<template>
  <DfModal :open="open" :title="t('editCharacterSheet')" width="max-w-xl" @close="emit('close')">
    <div class="space-y-5 max-h-[70vh] overflow-y-auto overflow-x-hidden pr-1">
      <CharacterSheetForm
        v-model="draft"
        :mode="isAuthoritative ? 'play-authoritative' : 'play-free'"
        :rule-id="ruleId"
        :seed="player?.user_id || draft.character_name"
        :rule-attributes="ruleAttrSpecs"
        :readonly-mechanics="!isGm && !isAuthoritative"
      />

      <!-- GM-Only Audited Mechanical Adjustment for Authoritative Characters -->
      <GmAuthoritativeAdjustPanel
        v-if="isAuthoritative && isGm && player"
        :game-key="gameKey"
        :player="player"
        @applied="emit('refresh')"
      />

      <!-- Voice & Roleplay Profile (P1-13) -->
      <div class="pt-3 border-t border-[var(--border-subtle)] space-y-3">
        <StandingPortraitField
          v-if="!isAuthoritative"
          v-model:standing-portrait="standingPortrait"
          v-model:standing-portrait-expressions="standingPortraitExpressions"
          v-model:voice-profile="voiceProfile"
          :character-name="draft.character_name"
          :language="locale"
          @updated="standingPortraitDirty = true"
        />
        <VoicePicker v-if="!isAuthoritative" v-model="voiceProfile" :language="locale" compact />
        <PersonaProfileEditor v-model="personaProfile" hide-backstory />
        <RoleplayProfileEditor v-model="roleplayProfile" compact />
      </div>

      <!-- Character Advancement / Level-Up (P0-21) -->
      <div v-if="player && isAuthoritative" class="pt-3 border-t border-[var(--border-subtle)] flex items-center justify-between gap-2">
        <strong class="text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
          <ArrowUpCircle class="h-4 w-4" />{{ t('levelUpAction') }}
        </strong>
        <DfButton size="xs" variant="outline" @click="advModalOpen = true">
          <ArrowUpCircle class="h-3.5 w-3.5" />
          <span>{{ t('levelUpPreview') }}</span>
        </DfButton>
      </div>

      <!-- Pending Sheet Proposals -->
      <div v-if="proposals.length" class="pt-3 border-t border-[var(--border-subtle)] space-y-2">
        <strong class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('sheetProposalsTitle') }} ({{ proposals.length }})</strong>
        <div v-for="(prop, i) in proposals" :key="String(prop.id || i)" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 flex items-center justify-between gap-2">
          <span class="text-xs text-[var(--text-primary)] truncate">{{ prop.summary || prop.reason || prop.id }}</span>
          <div v-if="isGm" class="flex items-center gap-1.5 shrink-0">
            <DfButton size="xs" variant="primary" :title="`${t('approve')} ${String(prop.id)}`" :aria-label="`${t('approve')} ${String(prop.id)}`" @click="resolveProposal(String(prop.id), true)"><Check class="h-3.5 w-3.5" /></DfButton>
            <DfButton size="xs" variant="danger" :title="`${t('reject')} ${String(prop.id)}`" :aria-label="`${t('reject')} ${String(prop.id)}`" @click="resolveProposal(String(prop.id), false)"><X class="h-3.5 w-3.5" /></DfButton>
          </div>
        </div>
      </div>
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="saving" @click="saveSheet">{{ t('saveAction') }}</DfButton>
    </template>
  </DfModal>

  <AdvancementWorkbenchHost
    v-if="player && isAuthoritative"
    v-model:open="advModalOpen"
    :character="((player.character_sheet || {}) as JsonRecord)"
    :game-key="gameKey"
    :user-id="player.user_id"
    :rule-id="ruleId || ''"
    :language="locale"
    @applied="onAdvancementApplied"
  />
</template>
