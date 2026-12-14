<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { Plus, Trash2, Upload, User, Users } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import type { CharacterCard } from '@/api/types'
import type { RuleBuilderDiscovery } from '@/features/rulesets/builderHelper'
import { useAppLocale } from '@/lib/i18n'

export interface PartyDraft {
  id: string
  character_name: string
  race: string
  class: string
  background: string
  card_id?: string
  preset_id?: string
  control: 'human' | 'ai' | 'unclaimed'
}

const props = defineProps<{
  party: PartyDraft[]
  cards: CharacterCard[]
  ruleBuilder: RuleBuilderDiscovery
  soloMode: boolean
  roomPassword: string
  importEmbeddedLore: boolean
}>()

const emit = defineEmits<{
  'update:soloMode': [val: boolean]
  'update:roomPassword': [val: string]
  'update:importEmbeddedLore': [val: boolean]
  'add-seat': []
  'remove-seat': [id: string]
  'cycle-control': [seat: PartyDraft]
  'apply-card': [seat: PartyDraft, cardId: string]
  'import-st': [file: File]
}>()

const router = useRouter()
const { t } = useAppLocale()
const stInput = ref<HTMLInputElement | null>(null)

function controlLabel(mode: PartyDraft['control']): string {
  if (mode === 'ai') return t('seatControlAi')
  if (mode === 'unclaimed') return t('seatControlUnclaimed')
  return t('seatControlHuman')
}

function onPickSt(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (file) emit('import-st', file)
}
</script>

<template>
  <div class="space-y-5">
    <input ref="stInput" type="file" accept=".json,.png,application/json,image/png" class="hidden" @change="onPickSt" />

    <!-- Solo vs Multiplayer Room Setting (Naturally lives with Party Roster) -->
    <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('playMode') }}</span>
        <div class="grid grid-cols-2 gap-2 w-full sm:w-auto sm:min-w-[260px]">
          <button
            type="button"
            class="h-9 px-3 rounded-xl border flex items-center justify-center gap-2 text-xs font-semibold cursor-pointer transition-colors"
            :class="soloMode ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
            @click="emit('update:soloMode', true)"
          >
            <User class="h-3.5 w-3.5" /><span>{{ t('soloMode') }}</span>
          </button>
          <button
            type="button"
            class="h-9 px-3 rounded-xl border flex items-center justify-center gap-2 text-xs font-semibold cursor-pointer transition-colors"
            :class="!soloMode ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
            @click="emit('update:soloMode', false)"
          >
            <Users class="h-3.5 w-3.5" /><span>{{ t('multiplayerMode') }}</span>
          </button>
        </div>
      </div>
      <div v-if="!soloMode" class="max-w-md space-y-1">
        <label class="text-xs text-[var(--text-secondary)]">{{ t('roomPasswordLabel') }}</label>
        <DfInput :model-value="roomPassword" type="password" :placeholder="t('optional')" @update:model-value="emit('update:roomPassword', String($event))" />
      </div>
    </div>

    <!-- Roster Toolbar -->
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="text-sm font-semibold text-[var(--text-primary)]">{{ t('party') }} ({{ party.length }})</h3>
      <div class="flex flex-wrap items-center gap-2">
        <label class="inline-flex items-center gap-1.5 text-xs text-[var(--text-secondary)] cursor-pointer">
          <input :checked="importEmbeddedLore" type="checkbox" class="accent-[var(--accent)]" @change="emit('update:importEmbeddedLore', ($event.target as HTMLInputElement).checked)" />
          <span>{{ t('lorebook') }}</span>
        </label>
        <DfButton size="xs" variant="ghost" @click="router.push('/characters')">
          <Users class="h-3.5 w-3.5" /><span>{{ t('characterManagement') }}</span>
        </DfButton>
        <DfButton size="xs" variant="outline" @click="stInput?.click()">
          <Upload class="h-3.5 w-3.5" /><span>SillyTavern PNG/JSON</span>
        </DfButton>
        <DfButton size="xs" variant="primary" @click="emit('add-seat')">
          <Plus class="h-3.5 w-3.5" /><span>{{ t('player') }}</span>
        </DfButton>
      </div>
    </div>

    <!-- Seat Cards -->
    <div class="space-y-3">
      <article
        v-for="(seat, idx) in party"
        :key="seat.id"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-4 space-y-3"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div v-if="ruleBuilder.quickPresets.length && !seat.card_id" class="w-full mb-1 flex flex-wrap items-center gap-1.5">
            <span class="text-[11px] font-medium text-[var(--accent-strong)]">{{ t('chooseTemplate') }}:</span>
            <button
              v-for="preset in ruleBuilder.quickPresets"
              :key="preset.id"
              type="button"
              class="h-6 px-2 rounded-md border text-[11px] cursor-pointer transition-colors"
              :class="(seat.preset_id || ruleBuilder.quickPresets[0]?.id) === preset.id
                ? 'border-[var(--accent-border)] bg-[var(--accent-soft)] text-[var(--accent-strong)] font-semibold'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-[var(--text-secondary)]'"
              @click="seat.preset_id = preset.id"
            >
              {{ preset.name }}
            </button>
          </div>
          <span class="text-xs font-bold text-[var(--accent-strong)]">#{{ idx + 1 }}</span>
          <div class="flex items-center gap-2">
            <button
              type="button"
              class="h-7 px-2.5 rounded-lg border border-[var(--accent-border)] bg-[var(--accent-soft)] text-[11px] font-medium text-[var(--accent-strong)] cursor-pointer"
              @click="emit('cycle-control', seat)"
            >
              {{ controlLabel(seat.control) }}
            </button>
            <select
              v-if="cards.length"
              :value="seat.card_id || ''"
              class="h-7 max-w-[180px] rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-xs text-[var(--text-primary)]"
              @change="emit('apply-card', seat, ($event.target as HTMLSelectElement).value)"
            >
              <option value="">{{ t('sharedCharacterLibrary') }}…</option>
              <option v-for="c in cards" :key="String(c.card_id || c.id)" :value="String(c.card_id || c.id)">{{ c.character_name }}</option>
            </select>
            <button
              v-if="party.length > 1"
              type="button"
              class="h-7 w-7 rounded-lg grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer"
              @click="emit('remove-seat', seat.id)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
          <DfInput v-model="seat.character_name" :placeholder="t('characterNamePlaceholder')" />
          <DfInput v-model="seat.race" :placeholder="t('originIdentity')" />
          <DfInput v-model="seat.class" :placeholder="t('classRole')" />
        </div>
        <textarea
          v-model="seat.background"
          rows="2"
          :placeholder="t('background')"
          class="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-2.5 text-xs text-[var(--text-primary)] outline-none focus:border-[var(--accent-border)]"
        />
      </article>
    </div>
  </div>
</template>
