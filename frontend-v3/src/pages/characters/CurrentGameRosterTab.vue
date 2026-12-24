<script setup lang="ts">
import { ref, watch } from 'vue'
import {
  ArrowUpCircle,
  BookmarkPlus,
  Check,
  Edit3,
  ImagePlus,
  Send,
  Trash2,
  User,
  Volume2,
  X,
} from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import PortraitPickerModal from './PortraitPickerModal.vue'
import RoleplayProfileEditor, { type RoleplayProfile } from '@/components/common/RoleplayProfileEditor.vue'
import PersonaProfileEditor from '@/pages/characters/PersonaProfileEditor.vue'
import { personaProfileOf, personaProfilePayload, type PersonaProfileFields } from '@/pages/characters/personaProfile'
import VoicePicker from '@/components/common/VoicePicker.vue'
import AdvancementWorkbenchHost from '@/features/rulesets/workbench/components/AdvancementWorkbenchHost.vue'
import { ApiError, errorMessage } from '@/api/client'
import { charactersApi, gamesApi } from '@/api/endpoints'
import type { JsonRecord } from '@/api/modules/rulesetGameplay'
import type { CharacterPortrait, PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  gameKey: string
  players: PlayerSeat[]
  npcs: Array<Record<string, unknown>>
  proposals: Array<Record<string, unknown>>
}>()

const emit = defineEmits<{ refresh: [] }>()

const { t } = useAppLocale()
const toast = useToastStore()

const busyKey = ref('')

// Player Edit Modal + FIELD_REQUIRES_GM proposal fallback
interface PlayerEditDraft {
  gameKey: string
  userId: string
  isAuthoritative: boolean
  character_name: string
  race: string
  className: string
  level: number
  hp: number
  max_hp: number
  gold: number
  background: string
  portrait: CharacterPortrait | null
  voice_profile: string
  roleplay_profile: RoleplayProfile | null
  personaProfile: PersonaProfileFields
}
const editingPlayer = ref<PlayerEditDraft | null>(null)
const editingGameKey = ref('')

function resetGameScopedUi() {
  editingPlayer.value = null
  editingGameKey.value = ''
  pendingProposalUpdates.value = null
  proposalReason.value = ''
  editSaveError.value = ''
  levelUpTarget.value = null
  npcPortraitTarget.value = null
  npcVoiceTarget.value = null
  playerPortraitPicking.value = false
  busyKey.value = ''
}

watch(() => props.gameKey, (next, prev) => {
  if (next !== prev) resetGameScopedUi()
})
const pendingProposalUpdates = ref<Record<string, unknown> | null>(null)
const proposalReason = ref('')
const editSaveError = ref('')

// Level-Up Modal (P0-21)
const levelUpTarget = ref<PlayerSeat | null>(null)

// NPC Portrait & Voice Modals
const npcPortraitTarget = ref<{ npcId: string; name: string } | null>(null)
const playerPortraitPicking = ref(false)
const npcVoiceTarget = ref<{ npcId: string; name: string; voice: string } | null>(null)

function npcIdOf(npc: Record<string, unknown>): string {
  return String(npc.npc_id || npc.id || npc.character_name || npc.name || '')
}

function npcNameOf(npc: Record<string, unknown>): string {
  return String(npc.character_name || npc.name || npc.id || '')
}

function openEditPlayer(p: PlayerSeat) {
  const sheet = (p.character_sheet || {}) as Record<string, unknown>
  const currency = (sheet.currency && typeof sheet.currency === 'object' ? sheet.currency : {}) as Record<string, unknown>
  editingGameKey.value = props.gameKey
  editingPlayer.value = {
    gameKey: props.gameKey,
    userId: p.user_id,
    isAuthoritative: Boolean(sheet.ruleset_character),
    character_name: p.character_name || '',
    race: String(sheet.race || ''),
    className: String(sheet.class || ''),
    level: Number(sheet.level ?? 1),
    hp: Number(sheet.hp ?? sheet.max_hp ?? 10),
    max_hp: Number(sheet.max_hp ?? 10),
    gold: Number(currency.amount ?? sheet.gold ?? 0),
    background: String(sheet.background || ''),
    portrait: (sheet.portrait || null) as CharacterPortrait | null,
    voice_profile: String(sheet.voice_profile || ''),
    roleplay_profile: (sheet.roleplay_profile || null) as RoleplayProfile | null,
    personaProfile: personaProfileOf(sheet),
  }
  pendingProposalUpdates.value = null
  proposalReason.value = ''
  editSaveError.value = ''
}

async function savePlayerEdit() {
  const draft = editingPlayer.value
  const draftGame = editingGameKey.value || draft?.gameKey || ''
  if (!draft || !props.gameKey || !draft.character_name.trim()) return
  // A draft belongs to the game it was opened from; never submit it against
  // another game after the route switched.
  if (draftGame !== props.gameKey) {
    resetGameScopedUi()
    return
  }
  busyKey.value = `edit:${draft.userId}`
  editSaveError.value = ''
  pendingProposalUpdates.value = null
  const updates: Record<string, unknown> = {
    character_name: draft.character_name.trim(),
    race: draft.race.trim(),
    class: draft.className.trim(),
    level: Number(draft.level) || 1,
    hp: Number(draft.hp) || 0,
    max_hp: Number(draft.max_hp) || 1,
    gold: Number(draft.gold) || 0,
    background: draft.background,
    portrait: draft.portrait,
    voice_profile: draft.voice_profile || '',
    roleplay_profile: draft.roleplay_profile,
    profile: personaProfilePayload(draft.personaProfile, { includeBackstory: false }),
  }
  try {
    if (draft.isAuthoritative) {
      await gamesApi.updateCharacterProfile(draftGame, draft.userId, {
        character_name: draft.character_name.trim(),
        portrait: draft.portrait,
        roleplay_profile: draft.roleplay_profile,
        profile: {
          ...personaProfilePayload(draft.personaProfile, { includeBackstory: false }),
          ...(draft.background.trim() ? { backstory: draft.background } : {}),
        },
      })
    } else {
      await gamesApi.updateCharacter(draftGame, draft.userId, updates)
    }
    editingPlayer.value = null
    toast.success(t('characterSaved'))
    emit('refresh')
  } catch (err) {
    editSaveError.value = errorMessage(err)
    if (err instanceof ApiError && err.code === 'FIELD_REQUIRES_GM') {
      pendingProposalUpdates.value = updates
    } else {
      toast.error(editSaveError.value)
    }
  } finally {
    busyKey.value = ''
  }
}

async function submitGmProposal() {
  const draft = editingPlayer.value
  const draftGame = editingGameKey.value || draft?.gameKey || ''
  if (!draft || !pendingProposalUpdates.value || !props.gameKey) return
  if (draftGame !== props.gameKey) {
    resetGameScopedUi()
    return
  }
  busyKey.value = `proposal:${draft.userId}`
  try {
    await gamesApi.proposeSheetChange(draftGame, draft.userId, pendingProposalUpdates.value, proposalReason.value.trim())
    editingPlayer.value = null
    pendingProposalUpdates.value = null
    toast.success(t('sheetProposalSubmitted'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyKey.value = ''
  }
}

function canLevelUp(p: PlayerSeat): boolean {
  return Boolean((p.character_sheet as Record<string, unknown> | undefined)?.ruleset_character)
}

function openLevelUp(p: PlayerSeat) {
  if (!props.gameKey || !canLevelUp(p)) return
  levelUpTarget.value = p
}

function onLevelUpApplied() {
  toast.success(t('applyLevelUp'))
  levelUpTarget.value = null
  emit('refresh')
}

async function savePlayerToLibrary(p: PlayerSeat) {
  busyKey.value = `lib:${p.user_id}`
  try {
    const sheet = (p.character_sheet || {}) as Record<string, unknown>
    await charactersApi.createCard({
      ...sheet,
      character_name: p.character_name,
      race: sheet.race || '',
      class: sheet.class || '',
      background: sheet.background || '',
      source: props.gameKey ? `game:${props.gameKey}` : 'roster',
    })
    toast.success(t('savedToLibrary'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyKey.value = ''
  }
}

async function removePlayer(p: PlayerSeat) {
  if (!props.gameKey) return
  const ok = await toast.confirm({
    title: t('removeCharacterTitle'),
    content: t('removeCharacterConfirm', { name: p.character_name }),
    danger: true,
  })
  if (!ok) return
  busyKey.value = `del:${p.user_id}`
  try {
    await gamesApi.deleteCharacter(props.gameKey, p.user_id)
    toast.success(t('deleted'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyKey.value = ''
  }
}

async function resolveProposal(id: string, approved: boolean) {
  if (!props.gameKey) return
  busyKey.value = `prop:${id}`
  try {
    await gamesApi.resolveSheetProposal(props.gameKey, id, approved)
    toast.success(approved ? t('approve') : t('reject'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyKey.value = ''
  }
}

async function onPortraitPicked(portrait: CharacterPortrait | null) {
  if (playerPortraitPicking.value && editingPlayer.value) {
    editingPlayer.value.portrait = portrait
    playerPortraitPicking.value = false
    return
  }
  if (!npcPortraitTarget.value || !props.gameKey) return
  const target = npcPortraitTarget.value
  npcPortraitTarget.value = null
  busyKey.value = `npc-portrait:${target.npcId}`
  try {
    await gamesApi.updateNpcPortrait(props.gameKey, target.npcId, portrait)
    toast.success(t('saved'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyKey.value = ''
  }
}

function looseNumber(raw: string | number): number {
  const parsed = parseFloat(String(raw))
  return (Number.isNaN(parsed) ? raw : parsed) as number
}

async function saveNpcVoice() {
  if (!npcVoiceTarget.value || !props.gameKey) return
  const target = npcVoiceTarget.value
  busyKey.value = `npc-voice:${target.npcId}`
  try {
    await gamesApi.updateNpcVoice(props.gameKey, target.npcId, target.voice || null)
    npcVoiceTarget.value = null
    toast.success(t('saved'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busyKey.value = ''
  }
}
</script>

<template>
  <div class="space-y-4">
    <!-- Pending Sheet Change Proposals -->
    <section v-if="proposals.length" class="rounded-xl border border-[var(--accent-border)] bg-[var(--accent-soft)]/35 p-4 space-y-2.5">
      <h3 class="text-xs font-bold text-[var(--accent-strong)]">{{ t('sheetProposalsTitle') }} ({{ proposals.length }})</h3>
      <div v-for="pr in proposals" :key="String(pr.id || pr.proposal_id)" class="rounded-lg bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] p-3 flex items-center justify-between gap-3 text-xs">
        <div class="min-w-0">
          <strong class="block text-[var(--text-primary)]">{{ pr.character_name || pr.summary || pr.id }}</strong>
          <span class="text-[var(--text-muted)]">{{ pr.reason || pr.description || '' }}</span>
        </div>
        <div class="flex gap-1.5 shrink-0">
          <DfButton size="xs" variant="primary" :loading="busyKey === `prop:${pr.id || pr.proposal_id}`" @click="resolveProposal(String(pr.id || pr.proposal_id), true)">
            <Check class="h-3 w-3" /><span>{{ t('approve') }}</span>
          </DfButton>
          <DfButton size="xs" variant="danger" :loading="busyKey === `prop:${pr.id || pr.proposal_id}`" @click="resolveProposal(String(pr.id || pr.proposal_id), false)">
            <X class="h-3 w-3" /><span>{{ t('reject') }}</span>
          </DfButton>
        </div>
      </div>
    </section>

    <!-- Player Characters -->
    <p v-if="!players.length" class="rounded-xl border border-dashed border-[var(--border-default)] bg-[var(--bg-surface-1)] py-14 text-center text-xs text-[var(--text-muted)]">
      {{ t('noCharacters') }}
    </p>
    <div v-else class="grid grid-cols-1 md:grid-cols-2 gap-3.5">
      <article v-for="p in players" :key="p.user_id" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4 flex flex-col justify-between gap-3">
        <div class="flex items-start gap-3">
          <div class="h-11 w-11 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] overflow-hidden grid place-items-center shrink-0">
            <img v-if="p.character_sheet?.portrait?.url" :src="p.character_sheet.portrait.url" :alt="p.character_name" class="h-full w-full object-cover" />
            <User v-else class="h-5 w-5 text-[var(--text-muted)]" />
          </div>
          <div class="min-w-0 flex-1 space-y-1">
            <div class="flex items-center justify-between gap-2">
              <strong class="text-[15px] font-bold text-[var(--text-primary)] truncate">{{ p.character_name }}</strong>
              <span class="text-xs px-2 py-0.5 rounded-full bg-[var(--success-soft)] text-[var(--success)] shrink-0">Lv.{{ p.character_sheet?.level || 1 }}</span>
            </div>
            <p class="text-xs text-[var(--text-muted)]">
              {{ [p.character_sheet?.race, p.character_sheet?.class].filter(Boolean).join(' · ') }}
              <span v-if="p.character_sheet?.max_hp"> · HP {{ p.character_sheet.hp }}/{{ p.character_sheet.max_hp }}</span>
            </p>
            <p v-if="p.character_sheet?.background" class="text-xs text-[var(--text-secondary)] line-clamp-2">{{ p.character_sheet.background }}</p>
          </div>
        </div>
        <div class="flex flex-wrap items-center justify-end gap-1.5 pt-2.5 border-t border-[var(--border-subtle)]">
          <DfButton size="xs" @click="openEditPlayer(p)">
            <Edit3 class="h-3 w-3" /><span>{{ t('edit') }}</span>
          </DfButton>
          <DfButton v-if="canLevelUp(p)" size="xs" variant="accent-soft" @click="openLevelUp(p)">
            <ArrowUpCircle class="h-3 w-3" /><span>{{ t('levelUpAction') }}</span>
          </DfButton>
          <DfButton size="xs" variant="outline" :loading="busyKey === `lib:${p.user_id}`" @click="savePlayerToLibrary(p)">
            <BookmarkPlus class="h-3 w-3" /><span>{{ t('saveToLibrary') }}</span>
          </DfButton>
          <DfButton size="xs" variant="danger" :loading="busyKey === `del:${p.user_id}`" @click="removePlayer(p)">
            <Trash2 class="h-3 w-3" />
          </DfButton>
        </div>
      </article>
    </div>

    <!-- Current Game NPCs with Portrait & Voice Controls -->
    <section v-if="npcs.length" class="space-y-2.5 pt-2">
      <h3 class="text-xs font-semibold text-[var(--text-secondary)]">NPC ({{ npcs.length }})</h3>
      <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
        <article v-for="(npc, i) in npcs" :key="npcIdOf(npc) || i" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 flex flex-col justify-between gap-2.5">
          <div class="flex items-start gap-2.5">
            <div class="h-10 w-10 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] overflow-hidden grid place-items-center shrink-0">
              <img v-if="(npc.portrait as CharacterPortrait | undefined)?.url" :src="(npc.portrait as CharacterPortrait).url" :alt="npcNameOf(npc)" class="h-full w-full object-cover" />
              <User v-else class="h-4 w-4 text-[var(--text-muted)]" />
            </div>
            <div class="min-w-0 flex-1 space-y-0.5">
              <strong class="block text-xs font-bold text-[var(--text-primary)] truncate">{{ npcNameOf(npc) }}</strong>
              <p class="text-[11px] text-[var(--text-muted)] line-clamp-2">{{ npc.description || npc.background || npc.role }}</p>
            </div>
          </div>
          <div class="flex items-center justify-end gap-1.5 pt-2 border-t border-[var(--border-subtle)]">
            <DfButton size="xs" variant="outline" :loading="busyKey === `npc-portrait:${npcIdOf(npc)}`" @click="npcPortraitTarget = { npcId: npcIdOf(npc), name: npcNameOf(npc) }">
              <ImagePlus class="h-3 w-3" /><span>{{ t('portraitPicker') }}</span>
            </DfButton>
            <DfButton size="xs" variant="outline" :loading="busyKey === `npc-voice:${npcIdOf(npc)}`" @click="npcVoiceTarget = { npcId: npcIdOf(npc), name: npcNameOf(npc), voice: String(npc.voice_profile || '') }">
              <Volume2 class="h-3 w-3" /><span>{{ t('npcVoiceAction') }}</span>
            </DfButton>
          </div>
        </article>
      </div>
    </section>

    <!-- Player Character Edit Modal -->
    <DfModal :open="Boolean(editingPlayer)" :title="editingPlayer?.character_name || t('edit')" width="max-w-xl" @close="editingPlayer = null">
      <div v-if="editingPlayer" class="space-y-3 text-xs">
        <div class="flex items-center gap-3">
          <div class="h-12 w-12 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] overflow-hidden grid place-items-center shrink-0">
            <img v-if="editingPlayer.portrait?.url" :src="editingPlayer.portrait.url" :alt="editingPlayer.character_name" class="h-full w-full object-cover" />
            <User v-else class="h-5 w-5 text-[var(--text-muted)]" />
          </div>
          <DfButton size="xs" variant="outline" @click="playerPortraitPicking = true">
            <ImagePlus class="h-3.5 w-3.5" /><span>{{ t('portraitPicker') }}</span>
          </DfButton>
        </div>

        <div class="space-y-1">
          <label class="font-medium text-[var(--text-secondary)]">{{ t('characterName') }}</label>
          <DfInput v-model="editingPlayer.character_name" />
        </div>

        <template v-if="!editingPlayer.isAuthoritative">
          <div class="grid grid-cols-2 gap-2.5">
            <div class="space-y-1"><label class="text-[var(--text-secondary)]">{{ t('originIdentity') }}</label><DfInput v-model="editingPlayer.race" /></div>
            <div class="space-y-1"><label class="text-[var(--text-secondary)]">{{ t('classRole') }}</label><DfInput v-model="editingPlayer.className" /></div>
          </div>
          <div class="grid grid-cols-4 gap-2">
            <DfField for-id="roster-player-level" label="Lv" class="space-y-1">
              <template #default="{ id }">
                <DfInput :id="id" type="number" min="1" class="h-9 rounded-lg px-2 font-mono" :model-value="editingPlayer.level" @update:model-value="editingPlayer.level = looseNumber($event)" />
              </template>
            </DfField>
            <DfField for-id="roster-player-hp" label="HP" class="space-y-1">
              <template #default="{ id }">
                <DfInput :id="id" type="number" class="h-9 rounded-lg px-2 font-mono" :model-value="editingPlayer.hp" @update:model-value="editingPlayer.hp = looseNumber($event)" />
              </template>
            </DfField>
            <DfField for-id="roster-player-max-hp" label="Max HP" class="space-y-1">
              <template #default="{ id }">
                <DfInput :id="id" type="number" min="1" class="h-9 rounded-lg px-2 font-mono" :model-value="editingPlayer.max_hp" @update:model-value="editingPlayer.max_hp = looseNumber($event)" />
              </template>
            </DfField>
            <DfField for-id="roster-player-gold" :label="t('cardCurrencyLabel')" class="space-y-1">
              <template #default="{ id }">
                <DfInput :id="id" type="number" class="h-9 rounded-lg px-2 font-mono" :model-value="editingPlayer.gold" @update:model-value="editingPlayer.gold = looseNumber($event)" />
              </template>
            </DfField>
          </div>
        </template>

        <DfField for-id="roster-player-background" :label="t('background')" class="space-y-1">
          <template #default="{ id }">
            <DfTextarea :id="id" v-model="editingPlayer.background" :rows="3" class="rounded-lg p-2.5 text-xs" />
          </template>
        </DfField>

        <VoicePicker v-if="!editingPlayer.isAuthoritative" v-model="editingPlayer.voice_profile" compact />
        <PersonaProfileEditor v-model="editingPlayer.personaProfile" hide-backstory />
        <RoleplayProfileEditor v-model="editingPlayer.roleplay_profile" compact />

        <!-- FIELD_REQUIRES_GM Proposal Fallback -->
        <div v-if="pendingProposalUpdates" class="rounded-xl border border-[var(--warning)]/45 bg-[var(--warning-soft)] p-3 space-y-2">
          <p class="font-semibold text-[var(--warning)]">{{ editSaveError }}</p>
          <p class="text-[11px] text-[var(--text-secondary)]">{{ t('sheetProposalFallbackHint') }}</p>
          <DfInput v-model="proposalReason" :placeholder="t('sheetProposalReasonPlaceholder')" />
          <DfButton size="xs" variant="primary" :loading="busyKey === `proposal:${editingPlayer.userId}`" @click="submitGmProposal">
            <Send class="h-3 w-3" /><span>{{ t('sheetProposalSubmitAction') }}</span>
          </DfButton>
        </div>
        <p v-else-if="editSaveError" class="rounded-lg border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-2.5 text-[var(--danger)]">
          {{ editSaveError }}
        </p>
      </div>
      <template #footer>
        <DfButton variant="ghost" @click="editingPlayer = null">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="Boolean(editingPlayer && busyKey === `edit:${editingPlayer.userId}`)" @click="savePlayerEdit">
          {{ t('saveAction') }}
        </DfButton>
      </template>
    </DfModal>

    <!-- Live Level-Up Modal (P0-21) -->
    <AdvancementWorkbenchHost
      v-if="levelUpTarget"
      :open="Boolean(levelUpTarget)"
      :character="((levelUpTarget.character_sheet || {}) as JsonRecord)"
      :game-key="gameKey"
      :user-id="levelUpTarget.user_id"
      @update:open="(v) => { if (!v) levelUpTarget = null }"
      @applied="onLevelUpApplied"
    />

    <!-- NPC Voice Picker Modal -->
    <DfModal :open="Boolean(npcVoiceTarget)" :title="`${npcVoiceTarget?.name || ''} · ${t('npcVoiceAction')}`" width="max-w-lg" @close="npcVoiceTarget = null">
      <VoicePicker v-if="npcVoiceTarget" v-model="npcVoiceTarget.voice" />
      <template #footer>
        <DfButton variant="ghost" @click="npcVoiceTarget = null">{{ t('cancel') }}</DfButton>
        <DfButton variant="primary" :loading="Boolean(npcVoiceTarget && busyKey === `npc-voice:${npcVoiceTarget.npcId}`)" @click="saveNpcVoice">
          {{ t('saveAction') }}
        </DfButton>
      </template>
    </DfModal>

    <PortraitPickerModal
      :open="playerPortraitPicking || Boolean(npcPortraitTarget)"
      :character-name="playerPortraitPicking ? editingPlayer?.character_name : npcPortraitTarget?.name"
      @close="playerPortraitPicking = false; npcPortraitTarget = null"
      @select="onPortraitPicked"
    />
  </div>
</template>
