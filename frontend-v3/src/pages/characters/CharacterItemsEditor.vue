<script setup lang="ts">
import { Plus, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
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

function looseNumber(raw: string | number): number {
  const parsed = parseFloat(String(raw))
  return (Number.isNaN(parsed) ? raw : parsed) as number
}

function setEquipmentType(row: EquipmentRow, raw: string | number) {
  const value = String(raw)
  if (value === 'weapon' || value === 'armor' || value === 'item') row.type = value
}

function setEquipmentSlot(row: EquipmentRow, raw: string | number) {
  const value = String(raw)
  if (value === 'main_hand' || value === 'off_hand' || value === 'armor' || value === 'head' || value === 'none') {
    row.slot = value
  }
}

function setEquipmentDamage(row: EquipmentRow, raw: string | number) {
  row.damage = looseNumber(raw)
}

function setInventoryQty(row: InventoryRow, raw: string | number) {
  row.qty = looseNumber(raw)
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
      <div v-for="(it, i) in equipment" :key="stableRowKey(it, 'equip')" class="grid grid-cols-6 sm:grid-cols-12 gap-1.5 items-center rounded-lg border border-[var(--border-subtle)]/70 p-2 sm:border-0 sm:p-0">
        <DfInput v-model="it.name" :placeholder="t('itemName')" class="col-span-4 sm:col-span-4" />
        <div class="col-span-2 sm:col-span-2 min-w-0">
          <DfSelect
            size="sm"
            class="pl-1.5 text-xs"
            :aria-label="t('type')"
            :model-value="it.type"
            @update:model-value="setEquipmentType(it, $event)"
          >
            <option value="weapon">{{ t('itemTypeWeapon') }}</option>
            <option value="armor">{{ t('itemTypeArmor') }}</option>
            <option value="item">{{ t('itemTypeItem') }}</option>
          </DfSelect>
        </div>
        <DfInput
          type="number"
          class="col-span-2 sm:col-span-2 h-9 rounded-lg px-2 font-mono text-xs"
          :aria-label="t('damage')"
          :placeholder="t('damage')"
          :model-value="it.damage"
          @update:model-value="setEquipmentDamage(it, $event)"
        />
        <div class="col-span-3 sm:col-span-3 min-w-0">
          <DfSelect
            size="sm"
            class="pl-1.5 text-xs"
            :aria-label="t('itemSlotLabel')"
            :model-value="it.slot"
            @update:model-value="setEquipmentSlot(it, $event)"
          >
            <option value="main_hand">{{ t('itemSlotMainHand') }}</option>
            <option value="off_hand">{{ t('itemSlotOffHand') }}</option>
            <option value="armor">{{ t('itemSlotArmor') }}</option>
            <option value="head">{{ t('itemSlotHead') }}</option>
            <option value="none">{{ t('itemSlotNone') }}</option>
          </DfSelect>
        </div>
        <button type="button" class="col-span-1 sm:col-span-1 h-9 grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="removeEquipment(i)" :aria-label="t('removeEquipment')">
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
      <div v-for="(it, i) in inventory" :key="stableRowKey(it, 'inv')" class="grid grid-cols-6 sm:grid-cols-12 gap-1.5 items-center rounded-lg border border-[var(--border-subtle)]/70 p-2 sm:border-0 sm:p-0">
        <DfInput v-model="it.name" :placeholder="t('itemName')" class="col-span-4 sm:col-span-5" />
        <DfInput
          type="number"
          min="1"
          class="col-span-2 sm:col-span-2 h-9 rounded-lg px-2 font-mono text-xs"
          :aria-label="t('qty')"
          :model-value="it.qty"
          @update:model-value="setInventoryQty(it, $event)"
        />
        <DfInput v-model="it.effect" :placeholder="t('effect')" class="col-span-5 sm:col-span-4" />
        <button type="button" class="col-span-1 sm:col-span-1 h-9 grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" @click="removeInventory(i)" :aria-label="t('removeInventoryItem')">
          <Trash2 class="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  </div>
</template>
