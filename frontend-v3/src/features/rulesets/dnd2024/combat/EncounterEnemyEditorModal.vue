<script setup lang="ts">
import { ref, watch } from 'vue'
import { ChevronDown, ChevronRight, Plus, RotateCcw, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import { useAppLocale } from '@/lib/i18n'

export interface DraftEnemyAttack {
  id: string
  name: string
  attack_bonus: number
  damage: string
  range: number
  long_range: number
}

export interface DraftEnemy {
  id: string
  name: string
  hp: number
  armor_class: number
  speed: number
  position: number
  initiative_modifier: number
  challenge_rating?: string | number
  cr?: string | number
  monster_ref?: string
  size?: string
  raw?: Record<string, unknown>
  attacks: DraftEnemyAttack[]
  selected: boolean
  quantity: number
}

const props = defineProps<{
  open: boolean
  draft: DraftEnemy[]
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  save: [draft: DraftEnemy[]]
  restore: []
}>()

const { t } = useAppLocale()
const working = ref<DraftEnemy[]>([])
const expandedIds = ref<string[]>([])

function cloneDraft(source: DraftEnemy[]): DraftEnemy[] {
  return source.map(e => ({
    ...e,
    ...(e.raw ? { raw: { ...e.raw } } : {}),
    attacks: (e.attacks || []).map(a => ({ ...a })),
  }))
}

watch(() => [props.open, props.draft] as const, ([isOpen, next]) => {
  if (isOpen) {
    working.value = cloneDraft(next)
    expandedIds.value = []
  }
}, { immediate: true })

function isExpanded(id: string): boolean {
  return expandedIds.value.includes(id)
}

function toggleExpand(id: string): void {
  expandedIds.value = isExpanded(id)
    ? expandedIds.value.filter(item => item !== id)
    : [...expandedIds.value, id]
}

function addAttack(enemy: DraftEnemy): void {
  if (enemy.attacks.length >= 3) return
  const used = new Set(enemy.attacks.map(a => a.id))
  let idx = enemy.attacks.length + 1
  while (used.has(`attack-${idx}`)) idx += 1
  enemy.attacks.push({
    id: `attack-${idx}`,
    name: '',
    attack_bonus: 0,
    damage: '1d6',
    range: 5,
    long_range: 5,
  })
}

function removeAttack(enemy: DraftEnemy, attackId: string): void {
  if (enemy.attacks.length <= 1) return
  enemy.attacks = enemy.attacks.filter(a => a.id !== attackId)
}

// Mirrors Vue's v-model.number: numeric strings become numbers, empty/invalid input stays a string.
function numberValue(raw: string | number): number {
  if (typeof raw === 'number') return raw
  const parsed = parseFloat(raw)
  return (Number.isNaN(parsed) ? raw : parsed) as unknown as number
}
</script>

<template>
  <DfModal :open="open" :title="t('encounterEditorTitle')" size="lg" @update:open="emit('update:open', $event)">
    <div class="space-y-3">
      <div
        v-for="enemy in working"
        :key="enemy.id"
        class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3 space-y-2.5"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0 flex-1">
            <DfSwitch v-model="enemy.selected" :label="t('selected')" />
            <DfInput
              v-model="enemy.name"
              :aria-label="t('name')"
              class="flex-1 min-w-[120px] w-auto h-8 rounded-lg px-2 text-xs"
            />
          </div>
          <div class="flex items-center gap-2 text-xs">
            <label class="inline-flex items-center gap-1 text-[var(--text-muted)]">
              <span>×</span>
              <DfInput
                :model-value="enemy.quantity"
                type="number"
                min="1"
                max="12"
                :aria-label="t('combatEditorQuantity')"
                class="w-14 h-8 rounded-lg px-2 font-mono text-xs"
                @update:model-value="enemy.quantity = numberValue($event)"
              />
            </label>
            <button
              type="button"
              class="inline-flex items-center gap-1 px-2 h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-xs cursor-pointer"
              @click="toggleExpand(enemy.id)"
            >
              <ChevronDown v-if="isExpanded(enemy.id)" class="h-3.5 w-3.5" />
              <ChevronRight v-else class="h-3.5 w-3.5" />
              <span>{{ t('encounterEditorDetails') }}</span>
            </button>
          </div>
        </div>

        <div v-if="isExpanded(enemy.id)" class="space-y-3 pt-2 border-t border-[var(--border-subtle)]">
          <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
            <DfField :for-id="`encounter-${enemy.id}-hp`" :label="t('hp')" class="space-y-1">
              <template #default="{ id }">
                <DfInput
                  :id="id"
                  :model-value="enemy.hp"
                  type="number"
                  min="1"
                  class="h-8 rounded-lg px-2 font-mono text-xs"
                  @update:model-value="enemy.hp = numberValue($event)"
                />
              </template>
            </DfField>
            <DfField :for-id="`encounter-${enemy.id}-ac`" label="AC" class="space-y-1">
              <template #default="{ id }">
                <DfInput
                  :id="id"
                  :model-value="enemy.armor_class"
                  type="number"
                  min="1"
                  class="h-8 rounded-lg px-2 font-mono text-xs"
                  @update:model-value="enemy.armor_class = numberValue($event)"
                />
              </template>
            </DfField>
            <DfField :for-id="`encounter-${enemy.id}-speed`" :label="t('encounterEditorSpeed')" class="space-y-1">
              <template #default="{ id }">
                <DfInput
                  :id="id"
                  :model-value="enemy.speed"
                  type="number"
                  min="0"
                  step="5"
                  class="h-8 rounded-lg px-2 font-mono text-xs"
                  @update:model-value="enemy.speed = numberValue($event)"
                />
              </template>
            </DfField>
            <DfField :for-id="`encounter-${enemy.id}-init`" :label="t('encounterEditorInit')" class="space-y-1">
              <template #default="{ id }">
                <DfInput
                  :id="id"
                  :model-value="enemy.initiative_modifier"
                  type="number"
                  class="h-8 rounded-lg px-2 font-mono text-xs"
                  @update:model-value="enemy.initiative_modifier = numberValue($event)"
                />
              </template>
            </DfField>
          </div>

          <div class="space-y-2">
            <div class="flex items-center justify-between text-xs">
              <span class="font-medium text-[var(--text-secondary)]">{{ t('encounterEditorAttacks') }}</span>
              <DfButton v-if="enemy.attacks.length < 3" size="xs" variant="ghost" @click="addAttack(enemy)">
                <Plus class="h-3 w-3" />
                <span>{{ t('encounterEditorAddAttack') }}</span>
              </DfButton>
            </div>
            <div
              v-for="atk in enemy.attacks"
              :key="atk.id"
              class="grid grid-cols-12 gap-1.5 items-center text-xs"
            >
              <DfInput
                v-model="atk.name"
                :aria-label="t('name')"
                :placeholder="t('name')"
                class="col-span-4 h-7 rounded px-2 text-xs"
              />
              <DfInput
                :model-value="atk.attack_bonus"
                type="number"
                title="+Hit"
                class="col-span-2 h-7 rounded px-1.5 font-mono text-xs"
                @update:model-value="atk.attack_bonus = numberValue($event)"
              />
              <DfInput
                v-model="atk.damage"
                :aria-label="t('damage')"
                placeholder="1d6+2"
                class="col-span-3 h-7 rounded px-2 font-mono text-xs"
              />
              <DfInput
                :model-value="atk.range"
                type="number"
                min="5"
                step="5"
                class="col-span-2 h-7 rounded px-1.5 font-mono text-xs"
                @update:model-value="atk.range = numberValue($event)"
              />
              <button
                v-if="enemy.attacks.length > 1"
                type="button"
                class="col-span-1 h-7 inline-grid place-items-center text-[var(--danger)] hover:bg-[var(--danger-soft)] rounded cursor-pointer"
                :aria-label="t('encounterEditorRemoveAttack')"
                @click="removeAttack(enemy, atk.id)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[var(--border-subtle)]">
        <DfButton size="xs" variant="ghost" @click="emit('restore')">
          <RotateCcw class="h-3.5 w-3.5" />
          <span>{{ t('encounterEditorRestore') }}</span>
        </DfButton>
        <div class="flex gap-2">
          <DfButton size="xs" variant="outline" @click="emit('update:open', false)">
            {{ t('cancel') }}
          </DfButton>
          <DfButton size="xs" variant="primary" @click="emit('save', working)">
            {{ t('save') }}
          </DfButton>
        </div>
      </div>
    </div>
  </DfModal>
</template>

<style scoped>
</style>
