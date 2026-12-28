<script setup lang="ts">
import { ref } from 'vue'
import DfModal from '@/components/ui/DfModal.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfButton from '@/components/ui/DfButton.vue'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  open: boolean
  ship: Record<string, unknown> | null
}>()
const emit = defineEmits<{
  save: [ship: Record<string, unknown>]
  close: []
}>()
const { t } = useAppLocale()

const ship = ref<Record<string, string>>(
  { ...((props.ship as Record<string, string>) ?? {}) }
)

const openAccordion = ref<Record<string, boolean>>({})

function toggleAcc(key: string) {
  openAccordion.value[key] = !openAccordion.value[key]
}

function handleSave() {
  emit('save', { ...ship.value })
}

function handleClose() {
  emit('close')
}

</script>

<template>
  <DfModal
    :open="open"
    :title="t('editShip')"
    width="max-w-2xl"
    @close="handleClose"
  >
    <!-- Ship header: name + class -->
    <div class="mb-4">
      <div class="flex items-start justify-between gap-2">
        <DfInput
          v-model="ship.name"
          :placeholder="t('shipNamePlaceholder')"
          class="flex-1 text-sm font-semibold"
        />
        <DfInput
          v-model="ship.class"
          :placeholder="t('shipClassPlaceholder')"
          class="w-48 text-sm"
        />
      </div>
    </div>

    <!-- Core stats -->
    <section
      class="border border-[var(--border-subtle)] rounded-lg p-3 mb-3"
      :class="{ 'border-[var(--accent-border)]': openAccordion.core }"
    >
      <div class="flex items-center justify-between mb-2 cursor-pointer" @click="toggleAcc('core')">
        <span class="font-semibold text-xs text-[var(--text-primary)] uppercase tracking-wider">
          {{ t('shipCoreStats') }}
        </span>
        <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="openAccordion.core ? 'rotate-180' : ''" />
      </div>
      <div v-if="openAccordion.core" class="grid grid-cols-2 gap-2 text-[10px]">
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipHull') }}</span>
          <DfInput v-model="ship.hull" :placeholder="t('shipHullPlaceholder')" class="text-xs" />
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipShields') }}</span>
          <DfInput v-model="ship.shields" :placeholder="t('shipShieldsPlaceholder')" class="text-xs" />
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipSpeed') }}</span>
          <DfInput v-model="ship.speed" :placeholder="t('shipSpeedPlaceholder')" class="text-xs" />
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipArmour') }}</span>
          <DfInput v-model="ship.armour" :placeholder="t('shipArmourPlaceholder')" class="text-xs" />
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipManoeuvrability') }}</span>
          <DfInput v-model="ship.manoeuvrability" :placeholder="t('shipManoeuvrabilityPlaceholder')" class="text-xs" />
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipDetection') }}</span>
          <DfInput v-model="ship.detection" :placeholder="t('shipDetectionPlaceholder')" class="text-xs" />
        </div>
      </div>
    </section>

    <!-- Hull Integrity -->
    <section
      class="border border-[var(--border-subtle)] rounded-lg p-3 mb-3"
      :class="{ 'border-[var(--accent-border)]': openAccordion.hull }"
    >
      <div class="flex items-center justify-between mb-2 cursor-pointer" @click="toggleAcc('hull')">
        <span class="font-semibold text-xs text-[var(--text-primary)] uppercase tracking-wider">
          {{ t('shipHullIntegrity') }}
        </span>
        <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="openAccordion.hull ? 'rotate-180' : ''" />
      </div>
      <div v-if="openAccordion.hull" class="grid grid-cols-2 gap-2 text-[10px]">
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipHullTotal') }}</span>
          <DfInput v-model="ship.hull_integrity_total" type="number" :placeholder="t('shipHullTotalPlaceholder')" class="text-xs" />
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipHullCurrent') }}</span>
          <DfInput v-model="ship.hull_integrity_current" type="number" :placeholder="t('shipHullCurrentPlaceholder')" class="text-xs" />
        </div>
      </div>
    </section>

    <!-- Crew & Morale -->
    <section
      class="border border-[var(--border-subtle)] rounded-lg p-3 mb-3"
      :class="{ 'border-[var(--accent-border)]': openAccordion.crew }"
    >
      <div class="flex items-center justify-between mb-2 cursor-pointer" @click="toggleAcc('crew')">
        <span class="font-semibold text-xs text-[var(--text-primary)] uppercase tracking-wider">
          {{ t('shipCrewMorale') }}
        </span>
        <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="openAccordion.crew ? 'rotate-180' : ''" />
      </div>
      <div v-if="openAccordion.crew" class="grid grid-cols-2 gap-2 text-[10px]">
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipCrew') }}</span>
          <DfInput v-model="ship.crew_percent" type="number" :placeholder="t('shipCrewPlaceholder')" class="text-xs" />
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipMorale') }}</span>
          <DfInput v-model="ship.morale" :placeholder="t('shipMoralePlaceholder')" class="text-xs" />
        </div>
      </div>
    </section>

    <!-- Essential Components -->
    <section
      class="border border-[var(--border-subtle)] rounded-lg p-3 mb-3"
      :class="{ 'border-[var(--accent-border)]': openAccordion.components }"
    >
      <div class="flex items-center justify-between mb-2 cursor-pointer" @click="toggleAcc('components')">
        <span class="font-semibold text-xs text-[var(--text-primary)] uppercase tracking-wider">
          {{ t('shipEssentialComponents') }}
        </span>
        <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="openAccordion.components ? 'rotate-180' : ''" />
      </div>
      <div v-if="openAccordion.components" class="grid grid-cols-2 gap-2 text-[10px]">
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipSpaceAvailable') }}</span>
          <DfInput v-model="ship.space_available" :placeholder="t('shipSpaceAvailablePlaceholder')" class="text-xs" />
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipPowerAvailable') }}</span>
          <DfInput v-model="ship.power_available" :placeholder="t('shipPowerAvailablePlaceholder')" class="text-xs" />
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipSpaceUsed') }}</span>
          <DfInput v-model="ship.space_used" :placeholder="t('shipSpaceUsedPlaceholder')" class="text-xs" />
        </div>
        <div class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)]">{{ t('shipPowerUsed') }}</span>
          <DfInput v-model="ship.power_used" :placeholder="t('shipPowerUsedPlaceholder')" class="text-xs" />
        </div>
      </div>
    </section>

    <!-- Supplemental Components -->
    <section class="border border-[var(--border-subtle)] rounded-lg p-3 mb-3">
      <div class="flex items-start justify-between mb-2">
        <span class="font-semibold text-xs text-[var(--text-primary)] uppercase tracking-wider">
          {{ t('shipSupplementalComponents') }}
        </span>
      </div>
      <DfInput
        v-model="ship.supplemental_components"
        :placeholder="t('shipSupplementalComponentsPlaceholder')"
        rows="3"
        class="text-xs w-full"
      />
    </section>

    <!-- Complications / Past History -->
    <section class="border border-[var(--border-subtle)] rounded-lg p-3 mb-3">
      <div class="flex items-start justify-between mb-2">
        <span class="font-semibold text-xs text-[var(--text-primary)] uppercase tracking-wider">
          {{ t('shipComplications') }}
        </span>
      </div>
      <DfInput
        v-model="ship.complications_past_history"
        :placeholder="t('shipComplicationsPlaceholder')"
        rows="3"
        class="text-xs w-full"
      />
    </section>

    <!-- Weapon Capacity -->
    <section
      class="border border-[var(--border-subtle)] rounded-lg p-3 mb-4"
      :class="{ 'border-[var(--accent-border)]': openAccordion.weapons }"
    >
      <div class="flex items-center justify-between mb-2 cursor-pointer" @click="toggleAcc('weapons')">
        <span class="font-semibold text-xs text-[var(--text-primary)] uppercase tracking-wider">
          {{ t('shipWeaponCapacity') }}
        </span>
        <ChevronDown class="h-3.5 w-3.5 transition-transform" :class="openAccordion.weapons ? 'rotate-180' : ''" />
      </div>
      <div v-if="openAccordion.weapons" class="grid grid-cols-2 gap-2 text-[10px]">
        <div v-for="arc in ['dorsal', 'prow', 'keel', 'port', 'starboard']" :key="arc" class="flex flex-col gap-0.5">
          <span class="text-[var(--text-muted)] capitalize">{{ arc }}</span>
          <div class="flex gap-1">
            <DfInput v-model="ship[`weapon_cap_${arc}_current`]" type="number" :placeholder="t('shipWeaponCurrentPlaceholder')" class="text-xs flex-1" />
            <DfInput v-model="ship[`weapon_cap_${arc}_max`]" type="number" :placeholder="t('shipWeaponMaxPlaceholder')" class="text-xs flex-1" />
          </div>
        </div>
      </div>
    </section>

    <div class="flex justify-end gap-2 pt-3 border-t border-[var(--border-subtle)]">
      <DfButton
        variant="outline"
        size="xs"
        @click="handleClose"
      >
        {{ t('cancel') }}
      </DfButton>
      <DfButton
        size="xs"
        @click="handleSave"
      >
        {{ t('save') }}
      </DfButton>
    </div>
  </DfModal>
</template>
