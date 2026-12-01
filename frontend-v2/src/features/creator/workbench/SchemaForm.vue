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

function tagValues(field: FieldDef): string[] {
  const value = getPath(model.value, field.path)
  return Array.isArray(value) ? value.map(String) : []
}
function addTag(field: FieldDef, text: string) {
  const tag = text.trim()
  if (!tag) return
  emit('update:modelValue', applyField(model.value, field.path, [...tagValues(field), tag]))
}
function removeTag(field: FieldDef, index: number) {
  emit('update:modelValue', applyField(model.value, field.path, tagValues(field).filter((_, i) => i !== index)))
}
function onTagKey(field: FieldDef, ev: KeyboardEvent) {
  const el = ev.target as HTMLInputElement
  if (ev.key === 'Enter') { ev.preventDefault(); addTag(field, el.value); el.value = '' }
  else if (ev.key === 'Backspace' && !el.value) { const tags = tagValues(field); if (tags.length) removeTag(field, tags.length - 1) }
}
function onTagBlur(field: FieldDef, ev: FocusEvent) {
  const el = ev.target as HTMLInputElement
  addTag(field, el.value)
  el.value = ''
}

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
function rowTagValues(list: ListFieldDef, index: number, field: FieldDef): string[] {
  const row = listRows(list)[index]
  const value = row ? getPath(row, field.path) : undefined
  return Array.isArray(value) ? value.map(String) : []
}
function setRowTags(list: ListFieldDef, index: number, field: FieldDef, tags: string[]) {
  const row = cloneJson(listRows(list)[index] || {})
  setPath(row, field.path, tags)
  emit('update:modelValue', setArrayItem(model.value, list.path, index, row))
}
function addRowTag(list: ListFieldDef, index: number, field: FieldDef, text: string) {
  const tag = text.trim()
  if (!tag) return
  setRowTags(list, index, field, [...rowTagValues(list, index, field), tag])
}
function removeRowTag(list: ListFieldDef, index: number, field: FieldDef, tagIndex: number) {
  setRowTags(list, index, field, rowTagValues(list, index, field).filter((_, i) => i !== tagIndex))
}
function onRowTagKey(list: ListFieldDef, index: number, field: FieldDef, ev: KeyboardEvent) {
  const el = ev.target as HTMLInputElement
  if (ev.key === 'Enter') { ev.preventDefault(); addRowTag(list, index, field, el.value); el.value = '' }
}
function onRowTagBlur(list: ListFieldDef, index: number, field: FieldDef, ev: FocusEvent) {
  const el = ev.target as HTMLInputElement
  addRowTag(list, index, field, el.value)
  el.value = ''
}
</script>

<template>
  <div class="schema-form">
    <div v-if="descriptor.fields.length" class="schema-fields">
      <label v-for="field in descriptor.fields" :key="field.path" class="schema-field">
        <span class="schema-label">{{ field.label }}</span>
        <input v-if="field.type === 'readonly'" class="schema-control schema-readonly" :value="fieldValue(field)" disabled>
        <textarea v-else-if="field.type === 'textarea'" class="schema-control schema-textarea" rows="3" :value="fieldValue(field)" :placeholder="field.placeholder" @input="onField(field, ($event.target as HTMLTextAreaElement).value)" />
        <div v-else-if="field.type === 'tags'" class="schema-tags">
          <span v-for="(tag, i) in tagValues(field)" :key="tag + i" class="schema-tag">{{ tag }}<button type="button" class="schema-tag-x" :aria-label="zh ? '移除' : 'Remove'" @click="removeTag(field, i)">×</button></span>
          <input class="schema-taginput" :placeholder="field.placeholder || (zh ? '输入后回车添加' : 'Type and press Enter')" @keydown="onTagKey(field, $event)" @blur="onTagBlur(field, $event)">
        </div>
        <select v-else-if="field.type === 'select'" class="schema-control" :value="selectValue(field)" @change="onField(field, ($event.target as HTMLSelectElement).value)">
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
              <input v-if="field.type === 'readonly'" class="schema-cell schema-readonly" :value="rowValue(list, index, field)" disabled>
              <textarea v-else-if="field.type === 'textarea'" class="schema-cell schema-cell-area" rows="2" :value="rowValue(list, index, field)" :placeholder="field.placeholder" @input="onRowField(list, index, field, ($event.target as HTMLTextAreaElement).value)" />
              <div v-else-if="field.type === 'tags'" class="schema-tags schema-tags-cell">
                <span v-for="(tag, ti) in rowTagValues(list, index, field)" :key="tag + ti" class="schema-tag">{{ tag }}<button type="button" class="schema-tag-x" :aria-label="zh ? '移除' : 'Remove'" @click="removeRowTag(list, index, field, ti)">×</button></span>
                <input class="schema-taginput" :placeholder="field.placeholder || (zh ? '回车添加' : 'Enter to add')" @keydown="onRowTagKey(list, index, field, $event)" @blur="onRowTagBlur(list, index, field, $event)">
              </div>
              <select v-else-if="field.type === 'select'" class="schema-cell" :value="rowValue(list, index, field)" @change="onRowField(list, index, field, ($event.target as HTMLSelectElement).value)">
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
.schema-textarea { height: auto; min-height: 72px; padding: 8px 10px; line-height: 1.6; resize: vertical; }
.schema-readonly { color: var(--df-text-muted); background: var(--df-surface-1); cursor: default; }
.schema-tags { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; min-height: 32px; padding: 4px 6px; border: 1px solid var(--df-border-soft); border-radius: 8px; background: var(--df-surface-2); }
.schema-tag { display: inline-flex; align-items: center; gap: 3px; padding: 2px 6px 2px 8px; border-radius: 999px; background: color-mix(in srgb, var(--df-interactive) 14%, var(--df-surface-1)); color: var(--df-text); font-size: 12px; }
.schema-tag-x { width: 16px; height: 16px; display: grid; place-items: center; border: 0; border-radius: 50%; background: transparent; color: var(--df-text-muted); cursor: pointer; font-size: 12px; line-height: 1; }
.schema-tag-x:hover { color: var(--df-danger-strong); }
.schema-taginput { flex: 1; min-width: 90px; height: 24px; border: 0; background: transparent; color: var(--df-text); font: inherit; font-size: 12px; outline: none; }
.schema-toggle { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--df-text-secondary); }
.schema-list { display: grid; gap: 6px; }
.schema-list-head { display: flex; align-items: center; justify-content: space-between; }
.schema-list-head strong { font-size: 13px; font-weight: 600; }
.schema-add { padding: 3px 10px; border: 1px dashed color-mix(in srgb, var(--df-interactive) 55%, var(--df-border-soft)); border-radius: 8px; background: transparent; color: var(--df-interactive-strong); font: inherit; font-size: 12px; cursor: pointer; }
.schema-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.schema-table th { text-align: left; font-weight: 600; color: var(--df-text-muted); font-size: 11px; padding: 6px 8px; border-bottom: 1px solid var(--df-border-soft); }
.schema-table td { padding: 5px 6px; border-bottom: 1px solid var(--df-border-soft); }
.schema-cell { width: 100%; box-sizing: border-box; height: 28px; padding: 0 8px; border: 1px solid var(--df-border-soft); border-radius: 6px; background: var(--df-surface-2); color: var(--df-text); font: inherit; font-size: 12px; }
.schema-cell-area { height: auto; min-height: 54px; padding: 6px 8px; line-height: 1.5; resize: vertical; }
.schema-tags-cell { min-height: 28px; padding: 2px 4px; }
.schema-row-remove button { width: 24px; height: 24px; border: 0; border-radius: 6px; background: transparent; color: var(--df-text-muted); cursor: pointer; }
.schema-row-remove button:hover { color: var(--df-danger-strong); background: color-mix(in srgb, var(--df-danger) 12%, transparent); }
.schema-empty { color: var(--df-text-muted); text-align: center; padding: 10px; }
</style>