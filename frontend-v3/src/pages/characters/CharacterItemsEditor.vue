<script setup lang="ts">
import { Plus, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import type { EquipmentRow, InventoryRow } from './characterSchemaHelper'
import { useAppLocale } from '@/lib/i18n'
import { stableRowKey } from '@/lib/stableKey'

const equipment = defineModel<EquipmentRow[]>('equipment', { required: true })
const inventory = defineModel<InventoryRow[]>('inventory', { required: true })

const { t } = useAppLocale()

function addEquipment() {
  equipment.value = [...equipment.value, { name: '', type: 'weapon', damage: 0, slot: 'main_hand', quality: 'common' }]
}

function removeEquipment(idx: number) {
  equipment.value = equipment.value.filter((_, i) => i !== idx)
}

function addInventory() {
  inventory.value = [...inventory.value, { name: '', qty: 1, effect: '' }]
}

function removeInventory(idx: number) {
  inventory.value = inventory.value.filter((_, i) => i !== idx)
}
</script>

<template>
  <div class="space-y-3 text-xs">
    <div class="space-y-2">
      <div class="flex items-center justify-between">
        <label class="font-semibold text-[var(--text-secondary)]">{{ t('cardEquipmentLabel') }}</label>
        <DfButton size="xs" variant="outline" @click="addEquipment">
          <Plus class="h-3 w-3" /><span>{{ t('addItem') }}</span>
        </DfButton>
      </div>
      <div v-for="(it, i) in equipment" :key="stableRowKey(it, 'equip')" class="grid grid-cols-12 gap-1.5 items-center">
        <DfInput v-model="it.name" :placeholder="t('itemName')" class="col-span-4" />
        <select v-model="it.type" class="col-span-2 h-9 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-1.5 text-xs">
          <option value="weapon">{{ t('itemTypeWeapon') }}</option>
          <option value="armor">{{ t('itemTypeArmor') }}</option>
          <option value="item">{{ t('itemTypeItem') }}</option>
        </select>
        <input v-model.number="it.damage" type="number" :placeholder="t('damage')" class="col-span-2 h-9 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 font-mono text-xs" />
        <select v-model="it.slot" class="col-span-3 h-9 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-1.5 text-xs">
          <option value="main_hand">{{ t('itemSlotMainHand') }}</option>
          <option value="off_hand">{{ t('itemSlotOffHand') }}</option>
          <option value="armor">{{ t('itemSlotArmor') }}</option>
          <option value="head">{{ t('itemSlotHead') }}</option>
          <option value="none">{{ t('itemSlotNone') }}</option>
        </select>
        <button type="button" class="col-span-1 h-9 grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="removeEquipment(i)" :aria-label="t('removeEquipment')">
          <Trash2 class="h-3.5 w-3.5" />
        </button>
      </div>
    </div>

    <div class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
      <div class="flex items-center justify-between">
        <label class="font-semibold text-[var(--text-secondary)]">{{ t('inventory') }}</label>
        <DfButton size="xs" variant="outline" @click="addInventory">
          <Plus class="h-3 w-3" /><span>{{ t('addItem') }}</span>
        </DfButton>
      </div>
      <div v-for="(it, i) in inventory" :key="stableRowKey(it, 'inv')" class="grid grid-cols-12 gap-1.5 items-center">
        <DfInput v-model="it.name" :placeholder="t('itemName')" class="col-span-5" />
        <input v-model.number="it.qty" type="number" min="1" class="col-span-2 h-9 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2 font-mono text-xs" />
        <DfInput v-model="it.effect" :placeholder="t('effect')" class="col-span-4" />
        <button type="button" class="col-span-1 h-9 grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="removeInventory(i)" :aria-label="t('removeInventoryItem')">
          <Trash2 class="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  </div>
</template>
