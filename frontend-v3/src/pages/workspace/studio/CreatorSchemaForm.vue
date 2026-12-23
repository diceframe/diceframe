<script setup lang="ts">
import { Plus, Trash2 } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import {
  appendArrayItem,
  applyField,
  cloneJson,
  getArray,
  getPath,
  removeArrayItem,
  setArrayItem,
  setPath,
  type FieldDef,
  type ListFieldDef,
  type SchemaDescriptor,
} from '@/features/creator/schemaEngine'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{
  descriptor: SchemaDescriptor
  disabled?: boolean
}>()

const model = defineModel<Record<string, unknown>>({ required: true })
const { t } = useAppLocale()

function readField(path: string, source: unknown = model.value): string {
  const val = getPath(source, path)
  if (Array.isArray(val)) return val.map(String).join(', ')
  return val === undefined || val === null ? '' : String(val)
}

function readBool(path: string, source: unknown = model.value): boolean {
  return Boolean(getPath(source, path))
}

function writeField(field: FieldDef, raw: unknown) {
  let parsed: unknown = raw
  if (field.type === 'number') {
    const n = Number(raw)
    parsed = Number.isFinite(n) ? n : 0
  } else if (field.type === 'tags') {
    parsed = String(raw || '').split(/[,，]/).map(s => s.trim()).filter(Boolean)
  } else if (field.type === 'toggle') {
    parsed = Boolean(raw)
  }
  model.value = applyField(model.value, field.path, parsed)
}

function writeListItem(list: ListFieldDef, idx: number, field: FieldDef, raw: unknown) {
  const rows = getArray(model.value, list.path)
  const nextRow = cloneJson(rows[idx] || {})
  let parsed: unknown = raw
  if (field.type === 'number') {
    const n = Number(raw)
    parsed = Number.isFinite(n) ? n : 0
  } else if (field.type === 'tags') {
    parsed = String(raw || '').split(/[,，]/).map(s => s.trim()).filter(Boolean)
  } else if (field.type === 'toggle') {
    parsed = Boolean(raw)
  }
  setPath(nextRow, field.path, parsed)
  model.value = setArrayItem(model.value, list.path, idx, nextRow)
}

function addRow(list: ListFieldDef) {
  model.value = appendArrayItem(model.value, list.path, list.blank())
}

function removeRow(list: ListFieldDef, idx: number) {
  model.value = removeArrayItem(model.value, list.path, idx)
}
</script>

<template>
  <div class="space-y-4 text-xs" data-testid="creator-schema-form">
    <!-- Scalar / Textarea / Tags / Toggle Fields -->
    <div v-if="props.descriptor.fields.length" class="grid grid-cols-1 sm:grid-cols-2 gap-3">
      <div
        v-for="field in props.descriptor.fields"
        :key="field.path"
        class="space-y-1"
        :class="field.type === 'textarea' ? 'sm:col-span-2' : ''"
      >
        <div v-if="field.type === 'toggle'" class="flex items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 px-3 py-2">
          <span class="font-medium text-[var(--text-secondary)]">{{ field.label }}</span>
          <DfSwitch
            :model-value="readBool(field.path)"
            :disabled="disabled"
            :label="field.label"
            @update:model-value="writeField(field, $event)"
          />
        </div>
        <DfField v-else :for-id="`creator-schema-${field.path}`" :label="field.label" class="space-y-1">
          <template #default="{ id }">
            <DfTextarea
              v-if="field.type === 'textarea'"
              :id="id"
              :model-value="readField(field.path)"
              :rows="3"
              :disabled="disabled"
              :placeholder="field.placeholder"
              class="p-2.5 text-xs"
              @update:model-value="writeField(field, $event)"
            />
            <DfSelect
              v-else-if="field.type === 'select' && field.options?.length"
              :id="id"
              class="pl-2.5 text-xs"
              :model-value="readField(field.path)"
              :disabled="disabled"
              @update:model-value="writeField(field, $event)"
            >
              <option v-for="opt in field.options" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
            </DfSelect>
            <DfInput
              v-else
              :id="id"
              :type="field.type === 'number' ? 'number' : 'text'"
              :model-value="readField(field.path)"
              :disabled="disabled || field.type === 'readonly'"
              :placeholder="field.placeholder"
              @update:model-value="writeField(field, $event)"
            />
          </template>
        </DfField>
      </div>
    </div>

    <!-- Repeating Structured Lists -->
    <div
      v-for="list in props.descriptor.lists"
      :key="list.path"
      class="space-y-2.5 pt-3 border-t border-[var(--border-subtle)]"
    >
      <div class="flex items-center justify-between gap-2">
        <span class="font-semibold text-[var(--text-primary)]">
          {{ list.label }} ({{ getArray(model, list.path).length }})
        </span>
        <DfButton size="xs" variant="outline" :disabled="disabled" @click="addRow(list)">
          <Plus class="h-3 w-3" />
          <span>{{ t('add') }}</span>
        </DfButton>
      </div>

      <div v-if="!getArray(model, list.path).length" class="rounded-xl border border-dashed border-[var(--border-subtle)] py-6 text-center text-[var(--text-muted)]">
        {{ t('noResults') }}
      </div>

      <div v-else class="space-y-2">
        <div
          v-for="(item, idx) in getArray(model, list.path)"
          :key="list.keyOf(item, idx)"
          class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3 space-y-2"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="text-[11px] font-mono text-[var(--text-muted)]">#{{ idx + 1 }}</span>
            <button
              type="button"
              class="h-6 w-6 rounded grid place-items-center text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer"
              :disabled="disabled"
              :title="t('delete')"
              @click="removeRow(list, idx)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <DfField
              v-for="sub in list.fields"
              :key="sub.path"
              :for-id="`creator-schema-${list.path}-${idx}-${sub.path}`"
              :label="sub.label"
              class="space-y-1"
              :class="sub.type === 'textarea' ? 'sm:col-span-2' : ''"
            >
              <template #default="{ id }">
                <DfTextarea
                  v-if="sub.type === 'textarea'"
                  :id="id"
                  :model-value="readField(sub.path, item)"
                  :rows="2"
                  :disabled="disabled"
                  class="rounded-lg p-2 text-xs"
                  @update:model-value="writeListItem(list, idx, sub, $event)"
                />
                <DfInput
                  v-else
                  :id="id"
                  :type="sub.type === 'number' ? 'number' : 'text'"
                  :model-value="readField(sub.path, item)"
                  :disabled="disabled"
                  @update:model-value="writeListItem(list, idx, sub, $event)"
                />
              </template>
            </DfField>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
