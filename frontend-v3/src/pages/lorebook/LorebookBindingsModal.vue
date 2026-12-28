<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Link2, Plus, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import type { LoreBindingItem } from '@/api/modules/lorebook'
import type { GameSummary, PlayerSeat, WorldSummary } from '@/api/types'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  open: boolean
  bookName?: string
  bindings: LoreBindingItem[]
  loading?: boolean
  busy?: boolean
  worlds: WorldSummary[]
  games: GameSummary[]
  characters: PlayerSeat[]
  selectedWorldId?: string
  activeGameKey?: string
}>()

const emit = defineEmits<{
  close: []
  add: [binding: { scope_kind: 'world' | 'game' | 'character' | 'global'; scope_id: string }]
  remove: [bindingId: string]
}>()

const { t } = useAppLocale()

const scope = ref<'world' | 'game' | 'character' | 'global'>('world')
const targetWorldId = ref('')
const targetGameKey = ref('')
const targetCharacterUid = ref('')

const dialogTitle = computed(() =>
  props.bookName ? `${t('loreBindingsTitle')} · ${props.bookName}` : t('loreBindingsTitle'),
)

const canSubmit = computed(() => {
  if (props.busy) return false
  if (scope.value === 'global') return true
  if (scope.value === 'world') return Boolean(targetWorldId.value)
  if (scope.value === 'game') return Boolean(targetGameKey.value)
  return Boolean(targetCharacterUid.value)
})

function scopeLabel(kind: string): string {
  if (kind === 'world') return t('loreScopeWorld')
  if (kind === 'game') return t('loreScopeGame')
  if (kind === 'character') return t('loreScopeCharacter')
  if (kind === 'global') return t('loreScopeGlobal')
  return kind
}

function targetDisplay(binding: LoreBindingItem): string {
  if (binding.scope_kind === 'global') return t('loreScopeGlobal')
  if (binding.scope_kind === 'world') {
    const w = props.worlds.find(item => String(item.id || item.world_id) === binding.scope_id)
    return String(w?.name || w?.world_name || binding.scope_id || '—')
  }
  if (binding.scope_kind === 'game') {
    const g = props.games.find(item => item.game_key === binding.scope_id)
    return g ? `${g.world_name || g.game_key} (${g.game_key})` : (binding.scope_id || '—')
  }
  if (binding.scope_kind === 'character') {
    const ch = props.characters.find(item => item.user_id === binding.scope_id)
    return ch?.character_name || binding.scope_id || '—'
  }
  return binding.scope_id || '—'
}

function setScope(raw: string | number) {
  const value = String(raw)
  if (value === 'world' || value === 'game' || value === 'character' || value === 'global') scope.value = value
}

function submitAdd() {
  if (!canSubmit.value) return
  if (scope.value === 'global') {
    emit('add', { scope_kind: 'global', scope_id: '' })
  } else if (scope.value === 'world') {
    emit('add', { scope_kind: 'world', scope_id: targetWorldId.value })
  } else if (scope.value === 'game') {
    emit('add', { scope_kind: 'game', scope_id: targetGameKey.value })
  } else {
    emit('add', { scope_kind: 'character', scope_id: targetCharacterUid.value })
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) return
    scope.value = 'world'
    targetWorldId.value = props.selectedWorldId || String(props.worlds[0]?.id || props.worlds[0]?.world_id || '')
    targetGameKey.value = props.activeGameKey || props.games[0]?.game_key || ''
    targetCharacterUid.value = props.characters[0]?.user_id || ''
  },
  { immediate: true },
)
</script>

<template>
  <DfModal :open="open" :title="dialogTitle" width="max-w-lg" @close="emit('close')">
    <div class="space-y-4 text-xs">
      <!-- Existing Bindings Table -->
      <div class="rounded-xl border border-[var(--border-subtle)] overflow-x-auto">
        <div class="px-3 py-2 bg-[var(--bg-surface-2)]/80 border-b border-[var(--border-subtle)] flex items-center gap-1.5 font-semibold text-[var(--text-secondary)]">
          <Link2 class="h-3.5 w-3.5 text-[var(--accent-strong)]" />
          <span>{{ t('loreBindingsCurrentList') }}</span>
        </div>
        <p v-if="loading" class="p-4 text-center text-[var(--text-muted)]">{{ t('loading') }}</p>
        <p v-else-if="!bindings.length" class="p-4 text-center text-[var(--text-muted)]">{{ t('loreBindingsEmpty') }}</p>
        <table v-else class="w-full min-w-[440px] text-left border-collapse">
          <thead>
            <tr class="border-b border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)] bg-[var(--bg-surface-2)]/40">
              <th class="px-3 py-2 font-medium">{{ t('loreBindingsScopeTh') }}</th>
              <th class="px-3 py-2 font-medium">{{ t('loreBindingsTargetTh') }}</th>
              <th class="px-3 py-2 font-medium">{{ t('loreBindingsRoleTh') }}</th>
              <th class="px-3 py-2 w-16" />
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="binding in bindings"
              :key="binding.id"
              class="border-b last:border-b-0 border-[var(--border-subtle)]"
            >
              <td class="px-3 py-2 font-medium text-[var(--text-primary)]">{{ scopeLabel(binding.scope_kind) }}</td>
              <td class="px-3 py-2 text-[var(--text-secondary)] truncate max-w-[180px]">{{ targetDisplay(binding) }}</td>
              <td class="px-3 py-2 text-[var(--text-muted)]">{{ binding.role || '—' }}</td>
              <td class="px-3 py-2 text-right">
                <DfButton
                  size="xs"
                  variant="ghost"
                  :disabled="busy"
                  :title="t('delete')"
                  @click="emit('remove', binding.id)"
                >
                  <Trash2 class="h-3.5 w-3.5 text-[var(--danger)]" />
                </DfButton>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Add Binding Form with Dropdown Target Selectors -->
      <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3.5 space-y-3">
        <p class="font-semibold text-[var(--text-secondary)]">{{ t('loreBindingsAddTitle') }}</p>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <DfField for-id="lore-binding-scope" :label="t('loreBindingsScopeTh')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect
                :id="id"
                size="sm"
                class="rounded-lg text-xs"
                :model-value="scope"
                @update:model-value="setScope"
              >
                <option value="world">{{ t('loreScopeWorld') }}</option>
                <option value="game" :disabled="!games.length">{{ t('loreScopeGame') }}</option>
                <option value="character" :disabled="!characters.length">{{ t('loreScopeCharacter') }}</option>
                <option value="global">{{ t('loreScopeGlobal') }}</option>
              </DfSelect>
            </template>
          </DfField>

          <DfField v-if="scope === 'world'" for-id="lore-binding-world" :label="t('loreBindingsTargetTh')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect
                :id="id"
                size="sm"
                class="rounded-lg text-xs"
                :model-value="targetWorldId"
                @update:model-value="targetWorldId = String($event)"
              >
                <option v-for="w in worlds" :key="String(w.id || w.world_id)" :value="String(w.id || w.world_id)">
                  {{ w.name || w.world_name || w.id }}
                </option>
              </DfSelect>
            </template>
          </DfField>

          <DfField v-else-if="scope === 'game'" for-id="lore-binding-game" :label="t('loreBindingsTargetTh')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect
                :id="id"
                size="sm"
                class="rounded-lg text-xs"
                :model-value="targetGameKey"
                @update:model-value="targetGameKey = String($event)"
              >
                <option v-for="g in games" :key="g.game_key" :value="g.game_key">
                  {{ g.world_name || g.game_key }} ({{ g.game_key }})
                </option>
              </DfSelect>
            </template>
          </DfField>

          <DfField v-else-if="scope === 'character'" for-id="lore-binding-character" :label="t('loreBindingsTargetTh')" class="space-y-1">
            <template #default="{ id }">
              <DfSelect
                :id="id"
                size="sm"
                class="rounded-lg text-xs"
                :model-value="targetCharacterUid"
                @update:model-value="targetCharacterUid = String($event)"
              >
                <option v-for="ch in characters" :key="ch.user_id" :value="ch.user_id">
                  {{ ch.character_name || ch.user_id }}
                </option>
              </DfSelect>
            </template>
          </DfField>
        </div>
        <div class="flex justify-end">
          <DfButton size="xs" variant="primary" :loading="busy" :disabled="!canSubmit" @click="submitAdd">
            <Plus class="h-3.5 w-3.5" />
            <span>{{ t('loreBindingsAddAction') }}</span>
          </DfButton>
        </div>
      </div>
    </div>

    <template #footer>
      <DfButton variant="ghost" @click="emit('close')">{{ t('close') }}</DfButton>
    </template>
  </DfModal>
</template>
