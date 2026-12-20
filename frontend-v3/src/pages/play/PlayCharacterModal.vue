<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowUpCircle, Check, X } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import CharacterSheetForm, { type CharacterFormDraft, type RuleAttrSpec } from '@/components/character/CharacterSheetForm.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  open: boolean
  gameKey: string
  player: PlayerSeat | null
  ruleId?: string
}>()

const emit = defineEmits<{ close: []; refresh: [] }>()
const { t } = useAppLocale()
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
const advPreview = ref<Record<string, unknown> | null>(null)
const advBusy = ref(false)
const proposals = ref<Array<Record<string, unknown>>>([])

const isAuthoritative = computed(() =>
  Boolean((props.player?.character_sheet as Record<string, unknown> | undefined)?.ruleset_character),
)

const ruleAttrSpecs = computed<RuleAttrSpec[]>(() =>
  Object.keys(draft.value.attributes || {}).map(k => ({ key: k, min: 1, max: 100 })),
)

const advSummaryRows = computed<Array<{ label: string; value: string }>>(() => {
  const p = advPreview.value
  if (!p) return []
  const rows: Array<{ label: string; value: string }> = []
  if (p.current_level !== undefined || p.next_level !== undefined) {
    rows.push({ label: t('levelLabel'), value: `${p.current_level ?? '?'} → ${p.next_level ?? '?'}` })
  }
  if (p.summary) rows.push({ label: t('overview'), value: String(p.summary) })
  if (p.reason) rows.push({ label: t('ruleset'), value: String(p.reason) })
  if (p.eligible !== undefined) rows.push({ label: t('status'), value: p.eligible ? t('ready') : t('waiting') })
  return rows
})

function syncFromPlayer() {
  const p = props.player
  if (!p) return
  const sheet = p.character_sheet || {}
  const rawSkills = Array.isArray(sheet.skills) ? sheet.skills : []
  draft.value = {
    character_name: p.character_name || '',
    race: String(sheet.race || ''),
    class: String(sheet.class || ''),
    level: Number(sheet.level || 1),
    hp: Number(sheet.hp ?? 10),
    max_hp: Number(sheet.max_hp ?? 10),
    background: String(sheet.background || ''),
    portrait: sheet.portrait || null,
    attributes: sheet.attributes ? { ...sheet.attributes } : {},
    skills: rawSkills.map(s =>
      typeof s === 'string'
        ? { name: s, value: '' }
        : { name: String(s.name || ''), value: s.value ?? '', effect: String(s.effect || '') },
    ),
  }
  advPreview.value = null
}

async function loadProposals() {
  if (!props.gameKey) return
  try {
    const res = await gamesApi.sheetProposals(props.gameKey)
    proposals.value = res.proposals || []
  } catch {
    proposals.value = []
  }
}

async function saveSheet() {
  if (!props.player) return
  saving.value = true
  try {
    if (isAuthoritative.value) {
      await gamesApi.updateCharacterProfile(props.gameKey, props.player.user_id, {
        character_name: draft.value.character_name.trim(),
        portrait: draft.value.portrait,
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
        attributes: Object.keys(draft.value.attributes).length ? draft.value.attributes : undefined,
        skills: draft.value.skills
          .filter(s => s.name.trim())
          .map(s => ({ name: s.name.trim(), value: s.value === '' ? 0 : Number(s.value), ...(s.effect?.trim() ? { effect: s.effect.trim() } : {}) })),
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

async function previewLevelUp() {
  if (!props.player) return
  advBusy.value = true
  try {
    advPreview.value = await gamesApi.advancementPreview(props.gameKey, props.player.user_id)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    advBusy.value = false
  }
}

async function applyLevelUp() {
  if (!props.player) return
  advBusy.value = true
  try {
    const rev = Number(advPreview.value?.revision ?? advPreview.value?.expected_revision ?? 0)
    await gamesApi.advancementApply(props.gameKey, props.player.user_id, {
      expected_revision: rev,
      operation_id: `adv_${Date.now().toString(36)}`,
    })
    toast.success(t('applyLevelUp'))
    advPreview.value = null
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    advBusy.value = false
  }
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
        :rule-attributes="ruleAttrSpecs"
      />

      <!-- Character Advancement / Level-Up (Structured Preview) -->
      <div class="pt-3 border-t border-[var(--border-subtle)] space-y-2.5">
        <div class="flex items-center justify-between gap-2">
          <strong class="text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
            <ArrowUpCircle class="h-4 w-4" />{{ t('levelUpPreview') }}
          </strong>
          <div class="flex items-center gap-2">
            <DfButton size="xs" variant="outline" :loading="advBusy" @click="previewLevelUp">{{ t('levelUpPreview') }}</DfButton>
            <DfButton v-if="advPreview" size="xs" variant="primary" :loading="advBusy" :disabled="advPreview.eligible === false" @click="applyLevelUp">{{ t('applyLevelUp') }}</DfButton>
          </div>
        </div>
        <div v-if="advPreview" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 space-y-1.5 text-xs">
          <div v-for="row in advSummaryRows" :key="row.label" class="flex items-center justify-between gap-2">
            <span class="text-[var(--text-muted)]">{{ row.label }}</span>
            <strong class="text-[var(--text-primary)]">{{ row.value }}</strong>
          </div>
          <p v-if="!advSummaryRows.length" class="text-[var(--text-secondary)]">{{ t('ready') }}</p>
        </div>
      </div>

      <!-- Pending Sheet Proposals -->
      <div v-if="proposals.length" class="pt-3 border-t border-[var(--border-subtle)] space-y-2">
        <strong class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('sheetProposalsTitle') }} ({{ proposals.length }})</strong>
        <div v-for="(prop, i) in proposals" :key="String(prop.id || i)" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 flex items-center justify-between gap-2">
          <span class="text-xs text-[var(--text-primary)] truncate">{{ prop.summary || prop.reason || prop.id }}</span>
          <div class="flex items-center gap-1.5 shrink-0">
            <DfButton size="xs" variant="primary" @click="resolveProposal(String(prop.id), true)"><Check class="h-3.5 w-3.5" /></DfButton>
            <DfButton size="xs" variant="danger" @click="resolveProposal(String(prop.id), false)"><X class="h-3.5 w-3.5" /></DfButton>
          </div>
        </div>
      </div>
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('cancel') }}</DfButton>
      <DfButton variant="primary" :loading="saving" @click="saveSheet">{{ t('saveAction') }}</DfButton>
    </template>
  </DfModal>
</template>
