<script setup lang="ts">
import { ref, watch } from 'vue'
import { ArrowUpCircle, Check, X } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import type { PlayerSeat } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  open: boolean
  gameKey: string
  player: PlayerSeat | null
}>()

const emit = defineEmits<{ close: []; refresh: [] }>()
const { t } = useAppLocale()
const toast = useToastStore()

const name = ref('')
const race = ref('')
const cls = ref('')
const level = ref(1)
const hp = ref(10)
const maxHp = ref(10)
const background = ref('')
const saving = ref(false)

const advPreview = ref<Record<string, unknown> | null>(null)
const advBusy = ref(false)
const proposals = ref<Array<Record<string, unknown>>>([])

function syncFromPlayer() {
  const p = props.player
  if (!p) return
  name.value = p.character_name || ''
  race.value = String(p.character_sheet?.race || '')
  cls.value = String(p.character_sheet?.class || '')
  level.value = Number(p.character_sheet?.level || 1)
  hp.value = Number(p.character_sheet?.hp ?? 10)
  maxHp.value = Number(p.character_sheet?.max_hp ?? 10)
  background.value = String(p.character_sheet?.background || '')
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
    const isAuthoritative = Boolean((props.player.character_sheet as Record<string, unknown> | undefined)?.ruleset_character)
    if (isAuthoritative) {
      await gamesApi.updateCharacterProfile(props.gameKey, props.player.user_id, {
        character_name: name.value.trim(),
      })
    } else {
      await gamesApi.updateCharacter(props.gameKey, props.player.user_id, {
        character_name: name.value.trim(),
        race: race.value.trim(),
        class: cls.value.trim(),
        level: Number(level.value) || 1,
        hp: Number(hp.value) || 0,
        max_hp: Number(maxHp.value) || 1,
        background: background.value.trim(),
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
    await gamesApi.advancementApply(props.gameKey, props.player.user_id)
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
    <div class="space-y-5">
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('characterName') }}</label>
          <DfInput v-model="name" />
        </div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('levelLabel') }}</label>
          <DfInput v-model.number="level" type="number" />
        </div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('race') }}</label>
          <DfInput v-model="race" />
        </div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('characterClass') }}</label>
          <DfInput v-model="cls" />
        </div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">HP</label>
          <DfInput v-model.number="hp" type="number" />
        </div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('maxHpLabel') }}</label>
          <DfInput v-model.number="maxHp" type="number" />
        </div>
        <div class="sm:col-span-2 space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('background') }}</label>
          <textarea v-model="background" rows="3" class="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]" />
        </div>
      </div>

      <!-- Character Advancement / Level-Up -->
      <div class="pt-3 border-t border-[var(--border-subtle)] space-y-2.5">
        <div class="flex items-center justify-between gap-2">
          <strong class="text-xs font-semibold text-[var(--accent-strong)] inline-flex items-center gap-1.5">
            <ArrowUpCircle class="h-4 w-4" />
            {{ t('levelUpPreview') }}
          </strong>
          <div class="flex items-center gap-2">
            <DfButton size="xs" variant="outline" :loading="advBusy" @click="previewLevelUp">{{ t('levelUpPreview') }}</DfButton>
            <DfButton v-if="advPreview" size="xs" variant="primary" :loading="advBusy" @click="applyLevelUp">{{ t('applyLevelUp') }}</DfButton>
          </div>
        </div>
        <pre v-if="advPreview" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-3 text-[11px] font-mono text-[var(--text-secondary)] overflow-x-auto max-h-40">{{ JSON.stringify(advPreview, null, 2) }}</pre>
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
