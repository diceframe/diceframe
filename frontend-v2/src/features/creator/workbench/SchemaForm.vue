<script setup lang="ts">
import { computed } from 'vue'
import type { FieldDef, ListFieldDef, SchemaDescriptor } from './schema'
import { appendArrayItem, applyField, cloneJson, getArray, getPath, removeArrayItem, setArrayItem, setPath } from './schema'

const props = defineProps<{ modelValue: Record<string, unknown>; descriptor: SchemaDescriptor; zh: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: Record<string, unknown>] }>()

const model = computed(() => props.modelValue || {})

function fieldValue(field: FieldDef): string {
  const value = getPath(model.value, field.path)
  if (value === undefined || value === null) return ''
  return field.format ? field.format(value) : String(value)
}
function selectValue(field: FieldDef): string { return fieldValue(field) }
function toggleValue(field: FieldDef): boolean { return getPath(model.value, field.path) === true }

function coerce(field: FieldDef, raw: string | boolean): unknown {
  if (field.type === 'number') return raw === '' ? undefined : Number(raw)
  if (field.type === 'toggle') return Boolean(raw)
  return field.parse ? field.parse(String(raw)) : raw
}
function onField(field: FieldDef, raw: string | boolean) {
  emit('update:modelValue', applyField(model.value, field.path, coerce(field, raw)))
}

function listRows(list: ListFieldDef): Record<string, unknown>[] { return getArray(model.value, list.path) }
function rowValue(list: ListFieldDef, index: number, field: FieldDef): string {
  const row = listRows(list)[index]
  const value = row ? getPath(row, field.path) : undefined
  if (value === undefined || value === null) return ''
  return field.format ? field.format(value) : String(value)
}
function onRowField(list: ListFieldDef, index: number, field: FieldDef, raw: string | boolean) {
  const row = cloneJson(listRows(list)[index] || {})
  setPath(row, field.path, coerce(field, raw))
  emit('update:modelValue', setArrayItem(model.value, list.path, index, row))
}
function addRow(list: ListFieldDef) {
  emit('update:modelValue', appendArrayItem(model.value, list.path, list.blank()))
}
function removeRow(list: ListFieldDef, index: number) {
  emit('update:modelValue', removeArrayItem(model.value, list.path, index))
}
</script>

<template>
  <div class="schema-form">
    <div v-if="descriptor.fields.length" class="schema-fields">
      <label v-for="field in descriptor.fields" :key="field.path" class="schema-field">
        <span class="schema-label">{{ field.label }}</span>
        <select v-if="field.type === 'select'" class="schema-control" :value="selectValue(field)" @change="onField(field, ($event.target as HTMLSelectElement).value)">
          <option v-for="opt in field.options || []" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
        </select>
        <label v-else-if="field.type === 'toggle'" class="schema-toggle">
          <input type="checkbox" :checked="toggleValue(field)" @change="onField(field, ($event.target as HTMLInputElement).checked)">
          <span>{{ toggleValue(field) ? (zh ? '开' : 'On') : (zh ? '关' : 'Off') }}</span>
        </label>
        <input
          v-else
          class="schema-control"
          :type="field.type === 'number' ? 'number' : 'text'"
          :value="fieldValue(field)"
          :min="field.min"
          :max="field.max"
          :placeholder="field.placeholder"
          @input="onField(field, ($event.target as HTMLInputElement).value)"
        >
      </label>
    </div>

    <div v-for="list in descriptor.lists" :key="list.path" class="schema-list">
      <div class="schema-list-head">
        <strong>{{ list.label }}</strong>
        <button type="button" class="schema-add" @click="addRow(list)">＋ {{ zh ? '添加' : 'Add' }}</button>
      </div>
      <table class="schema-table">
        <thead><tr><th v-for="field in list.fields" :key="field.path">{{ field.label }}</th><th></th></tr></thead>
        <tbody>
          <tr v-for="(row, index) in listRows(list)" :key="list.keyOf(row, index)">
            <td v-for="field in list.fields" :key="field.path">
              <select v-if="field.type === 'select'" class="schema-cell" :value="rowValue(list, index, field)" @change="onRowField(list, index, field, ($event.target as HTMLSelectElement).value)">
                <option v-for="opt in field.options || []" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
              </select>
              <input
                v-else
                class="schema-cell"
                :type="field.type === 'number' ? 'number' : 'text'"
                :value="rowValue(list, index, field)"
                :placeholder="field.placeholder"
                @input="onRowField(list, index, field, ($event.target as HTMLInputElement).value)"
              >
            </td>
            <td class="schema-row-remove"><button type="button" :aria-label="zh ? '删除' : 'Remove'" @click="removeRow(list, index)">×</button></td>
          </tr>
          <tr v-if="!listRows(list).length"><td :colspan="list.fields.length + 1" class="schema-empty">{{ zh ? '还没有条目。' : 'No entries yet.' }}</td></tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.schema-form { display: grid; gap: 14px; }
.schema-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; }
.schema-field { display: grid; gap: 4px; }
.schema-label { font-size: 11px; color: var(--df-text-muted); }
.schema-control { height: 32px; padding: 0 10px; border: 1px solid var(--df-border-soft); border-radius: 8px; background: var(--df-surface-2); color: var(--df-text); font: inherit; font-size: 13px; }
.schema-toggle { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--df-text-secondary); }
.schema-list { display: grid; gap: 6px; }
.schema-list-head { display: flex; align-items: center; justify-content: space-between; }
.schema-list-head strong { font-size: 13px; font-weight: 600; }
.schema-add { padding: 3px 10px; border: 1px dashed color-mix(in srgb, var(--df-interactive) 55%, var(--df-border-soft)); border-radius: 8px; background: transparent; color: var(--df-interactive-strong); font: inherit; font-size: 12px; cursor: pointer; }
.schema-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.schema-table th { text-align: left; font-weight: 600; color: var(--df-text-muted); font-size: 11px; padding: 6px 8px; border-bottom: 1px solid var(--df-border-soft); }
.schema-table td { padding: 5px 6px; border-bottom: 1px solid var(--df-border-soft); }
.schema-cell { width: 100%; box-sizing: border-box; height: 28px; padding: 0 8px; border: 1px solid var(--df-border-soft); border-radius: 6px; background: var(--df-surface-2); color: var(--df-text); font: inherit; font-size: 12px; }
.schema-row-remove button { width: 24px; height: 24px; border: 0; border-radius: 6px; background: transparent; color: var(--df-text-muted); cursor: pointer; }
.schema-row-remove button:hover { color: var(--df-danger-strong); background: color-mix(in srgb, var(--df-danger) 12%, transparent); }
.schema-empty { color: var(--df-text-muted); text-align: center; padding: 10px; }
</style>