<script setup lang="ts">
import { computed, ref } from 'vue'
import { Backpack, BookOpen, KeyRound, Shield, Swords } from 'lucide-vue-next'
import type { CharacterItem } from '@/api/types'
import ListExpandToggle from '@/components/common/ListExpandToggle.vue'
import { useAppLocale } from '@/lib/i18n'
import type { FullDossierModel } from '../fullDossierModel'

const props = defineProps<{
  model: FullDossierModel
}>()

const { t } = useAppLocale()

const ITEM_PREVIEW_LIMIT = 6
const equipmentExpanded = ref(false)
const inventoryExpanded = ref(false)
const keyItemsExpanded = ref(false)
const visibleEquipment = computed(() => (
  equipmentExpanded.value ? props.model.equipment : props.model.equipment.slice(0, ITEM_PREVIEW_LIMIT)
))
const visibleInventory = computed(() => (
  inventoryExpanded.value ? props.model.inventory : props.model.inventory.slice(0, ITEM_PREVIEW_LIMIT)
))
const visibleKeyItems = computed(() => (
  keyItemsExpanded.value ? props.model.keyItems : props.model.keyItems.slice(0, ITEM_PREVIEW_LIMIT)
))

const hasProficiencies = computed(() => {
  const p = props.model.buildMeta.proficiencies
  return p.armor.length + p.weapons.length + p.tools.length + p.languages.length > 0
})

function itemLabel(item: CharacterItem): string {
  const name = String(item.name || t('unnamed'))
  const qty = Number(item.qty ?? 1)
  return qty > 1 ? `${name} ×${qty}` : name
}

function attunementLabel(item: CharacterItem): string {
  const state = String(item.attunement_state || '').toLowerCase()
  if (item.attuned || state === 'attuned') return t('itemAttunedBadge')
  if (item.requires_attunement || state === 'required' || state === 'unattuned' || item.attunement_requirement_text) {
    return t('itemAttunementRequired')
  }
  return ''
}

function isAttuned(item: CharacterItem): boolean {
  return Boolean(item.attuned || String(item.attunement_state || '').toLowerCase() === 'attuned')
}
</script>

<template>
  <div class="space-y-4">
    <!-- Build Summary Grid -->
    <div class="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
      <div v-if="model.buildMeta.species" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3">
        <div class="text-[11px] text-[var(--text-muted)]">{{ t('race') }}</div>
        <div class="mt-0.5 text-sm font-semibold text-[var(--text-primary)]">{{ model.buildMeta.species }}</div>
      </div>
      <div v-if="model.buildMeta.classes.length" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3">
        <div class="text-[11px] text-[var(--text-muted)]">{{ t('characterClass') }}</div>
        <div class="mt-0.5 text-sm font-semibold text-[var(--text-primary)]">{{ model.buildMeta.classes.join(' / ') }}</div>
      </div>
      <div v-if="model.buildMeta.background" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3">
        <div class="text-[11px] text-[var(--text-muted)]">{{ t('background') }}</div>
        <div class="mt-0.5 text-sm font-semibold text-[var(--text-primary)]">{{ model.buildMeta.background }}</div>
      </div>
      <div v-if="model.buildMeta.size" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3">
        <div class="text-[11px] text-[var(--text-muted)]">{{ t('dossierSize') }}</div>
        <div class="mt-0.5 text-sm font-semibold text-[var(--text-primary)]">{{ model.buildMeta.size }}</div>
      </div>
      <div v-if="model.buildMeta.alignment" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3">
        <div class="text-[11px] text-[var(--text-muted)]">{{ t('dossierAlignment') }}</div>
        <div class="mt-0.5 text-sm font-semibold text-[var(--text-primary)]">{{ model.buildMeta.alignment }}</div>
      </div>
      <div v-if="model.xp !== null" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3">
        <div class="text-[11px] text-[var(--text-muted)]">{{ t('dossierXp') }}</div>
        <div class="mt-0.5 font-mono text-sm font-semibold text-[var(--accent-strong)]">{{ model.xp }}</div>
      </div>
    </div>

    <!-- Feats -->
    <section v-if="model.buildMeta.feats.length" class="space-y-2">
      <h4 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">{{ t('dossierFeats') }}</h4>
      <div class="flex flex-wrap gap-1.5">
        <span
          v-for="feat in model.buildMeta.feats"
          :key="feat"
          class="px-2.5 py-1 rounded-full border border-[var(--accent-border)]/60 bg-[var(--accent-soft)]/25 text-xs text-[var(--text-primary)]"
        >
          {{ feat }}
        </span>
      </div>
    </section>

    <!-- Class Features -->
    <section v-if="model.classFeatures.length" class="space-y-2">
      <h4 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)] inline-flex items-center gap-1.5">
        <BookOpen class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('dossierClassFeatures') }}
      </h4>
      <div class="space-y-2">
        <article
          v-for="feat in model.classFeatures"
          :key="feat.id"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 px-3.5 py-2.5 space-y-1"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <strong class="text-xs font-semibold text-[var(--text-primary)]">{{ feat.name }}</strong>
            <span v-if="feat.detail" class="font-mono text-[11px] text-[var(--accent-strong)]">{{ feat.detail }}</span>
          </div>
          <p v-if="feat.summary" class="text-xs text-[var(--text-secondary)] leading-relaxed">{{ feat.summary }}</p>
        </article>
      </div>
    </section>

    <!-- Proficiencies -->
    <section v-if="hasProficiencies" class="space-y-2">
      <h4 class="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)] inline-flex items-center gap-1.5">
        <Shield class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('dossierProficiencies') }}
      </h4>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
        <div v-if="model.buildMeta.proficiencies.armor.length" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-2.5">
          <div class="text-[11px] text-[var(--text-muted)] mb-1">{{ t('dossierProfArmor') }}</div>
          <div class="text-[var(--text-primary)]">{{ model.buildMeta.proficiencies.armor.join(' · ') }}</div>
        </div>
        <div v-if="model.buildMeta.proficiencies.weapons.length" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-2.5">
          <div class="text-[11px] text-[var(--text-muted)] mb-1">{{ t('dossierProfWeapons') }}</div>
          <div class="text-[var(--text-primary)]">{{ model.buildMeta.proficiencies.weapons.join(' · ') }}</div>
        </div>
        <div v-if="model.buildMeta.proficiencies.tools.length" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-2.5">
          <div class="text-[11px] text-[var(--text-muted)] mb-1">{{ t('dossierProfTools') }}</div>
          <div class="text-[var(--text-primary)]">{{ model.buildMeta.proficiencies.tools.join(' · ') }}</div>
        </div>
        <div v-if="model.buildMeta.proficiencies.languages.length" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-2.5">
          <div class="text-[11px] text-[var(--text-muted)] mb-1">{{ t('dossierProfLanguages') }}</div>
          <div class="text-[var(--text-primary)]">{{ model.buildMeta.proficiencies.languages.join(' · ') }}</div>
        </div>
      </div>
    </section>

    <!-- Equipment / Inventory / Key Items -->
    <div class="grid grid-cols-1 md:grid-cols-3 gap-3">
      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3 space-y-2">
        <h4 class="text-xs font-semibold text-[var(--text-primary)] inline-flex items-center gap-1.5">
          <Swords class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('equipment') }} ({{ model.equipment.length }})
        </h4>
        <p v-if="!model.equipment.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
        <ul v-else class="space-y-1.5 text-xs">
          <li v-for="(item, idx) in visibleEquipment" :key="`eq-${idx}`" class="rounded-lg bg-[var(--bg-surface-1)]/75 px-2.5 py-1.5">
            <div class="flex flex-wrap items-center gap-1.5 font-medium text-[var(--text-primary)]">
              <span>{{ itemLabel(item) }}</span>
              <span
                v-if="attunementLabel(item)"
                :title="item.attunement_requirement_text || undefined"
                class="px-1.5 py-0.5 rounded text-[10px] font-semibold"
                :class="isAttuned(item) ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
                data-testid="item-attunement-tag"
              >
                {{ attunementLabel(item) }}
              </span>
            </div>
            <div v-if="item.attunement_requirement_text" class="text-[10.5px] text-[var(--accent-strong)] mt-0.5" data-testid="item-attunement-req">
              {{ item.attunement_requirement_text }}
            </div>
            <div v-if="item.damage_dice || item.effect || item.note" class="text-[11px] text-[var(--text-muted)] mt-0.5">
              {{ [item.damage_dice, item.effect, item.note].filter(Boolean).join(' · ') }}
            </div>
          </li>
        </ul>
        <ListExpandToggle
          v-if="model.equipment.length > ITEM_PREVIEW_LIMIT"
          :total="model.equipment.length"
          :expanded="equipmentExpanded"
          @toggle="equipmentExpanded = !equipmentExpanded"
        />
      </section>

      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3 space-y-2">
        <h4 class="text-xs font-semibold text-[var(--text-primary)] inline-flex items-center gap-1.5">
          <Backpack class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('inventory') }} ({{ model.inventory.length }})
        </h4>
        <p v-if="!model.inventory.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
        <ul v-else class="space-y-1.5 text-xs">
          <li v-for="(item, idx) in visibleInventory" :key="`inv-${idx}`" class="rounded-lg bg-[var(--bg-surface-1)]/75 px-2.5 py-1.5">
            <div class="flex flex-wrap items-center gap-1.5 font-medium text-[var(--text-primary)]">
              <span>{{ itemLabel(item) }}</span>
              <span
                v-if="attunementLabel(item)"
                :title="item.attunement_requirement_text || undefined"
                class="px-1.5 py-0.5 rounded text-[10px] font-semibold"
                :class="isAttuned(item) ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
                data-testid="item-attunement-tag"
              >
                {{ attunementLabel(item) }}
              </span>
            </div>
            <div v-if="item.attunement_requirement_text" class="text-[10.5px] text-[var(--accent-strong)] mt-0.5" data-testid="item-attunement-req">
              {{ item.attunement_requirement_text }}
            </div>
            <div v-if="item.effect || item.note" class="text-[11px] text-[var(--text-muted)] mt-0.5">{{ item.effect || item.note }}</div>
          </li>
        </ul>
        <ListExpandToggle
          v-if="model.inventory.length > ITEM_PREVIEW_LIMIT"
          :total="model.inventory.length"
          :expanded="inventoryExpanded"
          @toggle="inventoryExpanded = !inventoryExpanded"
        />
      </section>

      <section class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/55 p-3 space-y-2">
        <h4 class="text-xs font-semibold text-[var(--text-primary)] inline-flex items-center gap-1.5">
          <KeyRound class="h-3.5 w-3.5 text-[var(--accent-strong)]" />{{ t('keyItems') }} ({{ model.keyItems.length }})
        </h4>
        <p v-if="!model.keyItems.length" class="text-xs text-[var(--text-muted)]">{{ t('none') }}</p>
        <ul v-else class="space-y-1.5 text-xs">
          <li v-for="(item, idx) in visibleKeyItems" :key="`key-${idx}`" class="rounded-lg bg-[var(--bg-surface-1)]/75 px-2.5 py-1.5">
            <div class="flex flex-wrap items-center gap-1.5 font-medium text-[var(--text-primary)]">
              <span>{{ itemLabel(item) }}</span>
              <span
                v-if="attunementLabel(item)"
                :title="item.attunement_requirement_text || undefined"
                class="px-1.5 py-0.5 rounded text-[10px] font-semibold"
                :class="isAttuned(item) ? 'bg-[var(--accent-soft)] text-[var(--accent-strong)]' : 'bg-[var(--bg-surface-2)] text-[var(--text-muted)]'"
                data-testid="item-attunement-tag"
              >
                {{ attunementLabel(item) }}
              </span>
            </div>
            <div v-if="item.attunement_requirement_text" class="text-[10.5px] text-[var(--accent-strong)] mt-0.5" data-testid="item-attunement-req">
              {{ item.attunement_requirement_text }}
            </div>
            <div v-if="item.effect || item.note" class="text-[11px] text-[var(--text-muted)] mt-0.5">{{ item.effect || item.note }}</div>
          </li>
        </ul>
        <ListExpandToggle
          v-if="model.keyItems.length > ITEM_PREVIEW_LIMIT"
          :total="model.keyItems.length"
          :expanded="keyItemsExpanded"
          @toggle="keyItemsExpanded = !keyItemsExpanded"
        />
      </section>
    </div>
  </div>
</template>
