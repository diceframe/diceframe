<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ImagePlus, Plus, Trash2, User } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import VoicePicker from '@/components/common/VoicePicker.vue'
import PortraitPickerModal from '@/pages/characters/PortraitPickerModal.vue'
import { api, errorMessage } from '@/api/client'
import { charactersApi } from '@/api/endpoints'
import type { CharacterPortrait } from '@/api/types'
import { builderContextErrorPayload, isBuilderContextStaleError } from '@/features/create/useCreationPreview'
import { withBuilderContextId } from '@/features/rulesets/builderHelper'
import { useAppLocale } from '@/lib/i18n'
import { stableRowKey } from '@/lib/stableKey'

interface AttributeSpec {
  key: string
  name: string
  options: number[]
}

interface SkillSpec {
  name: string
  value: number
}

interface BuilderChoicesPayload {
  attributes: AttributeSpec[]
  attribute_total: number
  classes: Array<string | { name?: string; id?: string }>
  class_levels_total: number
  skills?: { total?: number; max_per_skill?: number; max_count?: number }
}

const props = withDefaults(defineProps<{
  ruleId: string
  language?: string
  builderContextId?: string
}>(), { language: '', builderContextId: '' })

const emit = defineEmits<{
  submit: [character: Record<string, unknown>]
  cancel: []
  'context-stale': [payload: Record<string, unknown>]
}>()

const { locale, t } = useAppLocale()
const effectiveLang = computed(() => props.language || locale.value)

const loading = ref(true)
const busy = ref(false)
const errorText = ref('')
const choices = ref<BuilderChoicesPayload | null>(null)
const name = ref('')
const portrait = ref<CharacterPortrait | null>(null)
const portraitOpen = ref(false)
const voiceProfile = ref('')
const backgroundStory = ref('')
const attrs = ref<Record<string, number>>({})
const classLevels = ref<Record<string, number>>({})
const skills = ref<SkillSpec[]>([])
const skillNames = ref<string[]>([])
const extraClass = ref('')

const classNames = computed(() =>
  (choices.value?.classes || [])
    .map(entry => (typeof entry === 'string' ? entry : String(entry?.name || entry?.id || '')))
    .filter(Boolean),
)
const attrTotal = computed(() => Object.values(attrs.value).reduce((sum, v) => sum + Number(v || 0), 0))
const attrBudget = computed(() => Number(choices.value?.attribute_total || 0))
const attrLeft = computed(() => (attrBudget.value ? attrBudget.value - attrTotal.value : 0))
const classTotal = computed(() => Object.values(classLevels.value).reduce((sum, v) => sum + Number(v || 0), 0))
const classBudget = computed(() => Number(choices.value?.class_levels_total || 0))
const skillPoints = computed(() => skills.value.reduce((sum, row) => sum + Number(row.value || 0), 0))
const skillMax = computed(() => Number(choices.value?.skills?.max_per_skill || 0))
const skillCountMax = computed(() => Number(choices.value?.skills?.max_count || 0))
const skillBudget = computed(() => Number(choices.value?.skills?.total || 0))
const availableSkills = computed(() => skillNames.value.filter(item => !skills.value.some(row => row.name === item)))

function suggestAttrs(specs: AttributeSpec[], total: number): Record<string, number> {
  const result: Record<string, number> = {}
  const ladders: Record<string, number[]> = {}
  for (const spec of specs) {
    const opts = [...(spec.options || [10])].sort((a, b) => a - b)
    ladders[spec.key] = opts
    result[spec.key] = opts[0] ?? 0
  }
  if (!total) return result
  let left = total - Object.values(result).reduce((sum, v) => sum + v, 0)
  for (let guard = 0; left > 0 && guard < 500; guard += 1) {
    const candidates = [...specs].sort((a, b) => result[a.key] - result[b.key])
    let stepped = false
    for (const spec of candidates) {
      const next = (ladders[spec.key] || []).find(v => v > result[spec.key])
      if (next === undefined || next - result[spec.key] > left) continue
      left -= next - result[spec.key]
      result[spec.key] = next
      stepped = true
      break
    }
    if (!stepped) break
  }
  return result
}

async function loadRuleSkillHints() {
  try {
    const detail = await api<{ rule?: Record<string, unknown> }>(
      `/rules/${encodeURIComponent(props.ruleId)}?language=${encodeURIComponent(effectiveLang.value)}`,
    )
    const table = detail?.rule?.skills
    if (!table || typeof table !== 'object') return
    skillNames.value = Array.from(new Set(
      Object.values(table as Record<string, unknown>)
        .map(row => (row && typeof row === 'object' ? String((row as Record<string, unknown>).name || '') : ''))
        .filter(Boolean),
    )).sort()
  } catch {
    skillNames.value = []
  }
}

async function loadChoices() {
  if (!props.ruleId) return
  loading.value = true
  errorText.value = ''
  try {
    const res = await charactersApi.builderChoices(
      props.ruleId,
      withBuilderContextId({}, props.builderContextId),
      effectiveLang.value,
    )
    const raw = (res.choices && typeof res.choices === 'object' ? res.choices : {}) as Record<string, unknown>
    const parsed: BuilderChoicesPayload = {
      attributes: Array.isArray(raw.attributes) ? (raw.attributes as AttributeSpec[]) : [],
      attribute_total: Number(raw.attribute_total || 0),
      classes: Array.isArray(raw.classes) ? (raw.classes as BuilderChoicesPayload['classes']) : [],
      class_levels_total: Number(raw.class_levels_total || 0),
      skills: raw.skills && typeof raw.skills === 'object' ? (raw.skills as BuilderChoicesPayload['skills']) : undefined,
    }
    choices.value = parsed
    attrs.value = suggestAttrs(parsed.attributes, parsed.attribute_total)
    const first = classNames.value[0]
    classLevels.value = first ? { [first]: Number(parsed.class_levels_total || 1) } : {}
    skills.value = []
    if (parsed.attributes.length) void loadRuleSkillHints()
  } catch (err) {
    if (isBuilderContextStaleError(err)) emit('context-stale', builderContextErrorPayload(err))
    errorText.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

function addClass() {
  const chosen = extraClass.value
  if (!chosen || classLevels.value[chosen] !== undefined) return
  classLevels.value = { ...classLevels.value, [chosen]: 0 }
  extraClass.value = ''
}

function dropClass(key: string) {
  const next = { ...classLevels.value }
  delete next[key]
  classLevels.value = next
}

function addSkill() {
  if (skillCountMax.value && skills.value.length >= skillCountMax.value) return
  skills.value = [...skills.value, { name: '', value: 1 }]
}

function dropSkill(idx: number) {
  skills.value = skills.value.filter((_, i) => i !== idx)
}

// Mirrors Vue's v-model.number: numeric strings become numbers, empty/invalid input stays a string.
function numberInput(raw: string | number): number {
  if (typeof raw === 'number') return raw
  const parsed = parseFloat(raw)
  return (Number.isNaN(parsed) ? raw : parsed) as unknown as number
}

async function submit() {
  if (busy.value) return
  if (!name.value.trim()) {
    errorText.value = t('genericBuilderNameRequired')
    return
  }
  busy.value = true
  errorText.value = ''
  try {
    const payload: Record<string, unknown> = withBuilderContextId({
      character_name: name.value.trim(),
      attributes: { ...attrs.value },
      class_levels: { ...classLevels.value },
      skills: skills.value
        .filter(row => row.name.trim())
        .map(row => ({ name: row.name.trim(), value: Number(row.value) || 1 })),
    }, props.builderContextId)
    const validation = await charactersApi.builderValidate(props.ruleId, payload, effectiveLang.value)
    if (validation.valid === false) {
      errorText.value = (validation.errors || []).join(' · ') || t('genericBuilderValidationFailed')
      return
    }
    const res = await charactersApi.builderFinalize(props.ruleId, payload, effectiveLang.value)
    if (!res.ok || !res.character) {
      errorText.value = res.error || t('genericBuilderValidationFailed')
      return
    }
    const character: Record<string, unknown> = {
      ...res.character,
      rule_id: props.ruleId,
      character_name: name.value.trim(),
      ...(portrait.value ? { portrait: { ...portrait.value } } : {}),
      ...(voiceProfile.value ? { voice_profile: voiceProfile.value } : {}),
      ...(backgroundStory.value.trim() ? { background: backgroundStory.value.trim() } : {}),
    }
    emit('submit', character)
  } catch (err) {
    if (isBuilderContextStaleError(err)) emit('context-stale', builderContextErrorPayload(err))
    errorText.value = errorMessage(err)
  } finally {
    busy.value = false
  }
}

watch(() => props.ruleId, () => { void loadChoices() })
onMounted(() => { void loadChoices() })
</script>

<template>
  <div class="space-y-4 text-xs">
    <p class="text-[11.5px] text-[var(--text-muted)]">{{ t('genericBuilderDesc') }}</p>

    <div v-if="loading" class="py-8 text-center text-[var(--text-muted)]">{{ t('loading') }}</div>

    <template v-else-if="choices">
      <div class="flex items-center gap-3">
        <div class="h-12 w-12 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] overflow-hidden grid place-items-center shrink-0">
          <img v-if="portrait?.url" :src="portrait.url" :alt="name" class="h-full w-full object-cover" />
          <User v-else class="h-5 w-5 text-[var(--text-muted)]" />
        </div>
        <DfButton size="xs" variant="outline" @click="portraitOpen = true">
          <ImagePlus class="h-3.5 w-3.5" /><span>{{ t('portraitPicker') }}</span>
        </DfButton>
      </div>

      <div class="space-y-1">
        <label class="font-medium text-[var(--text-secondary)]">{{ t('characterName') }}</label>
        <DfInput v-model="name" :placeholder="t('characterNamePlaceholder')" />
      </div>

      <VoicePicker v-model="voiceProfile" :language="effectiveLang" compact />

      <DfField for-id="generic-builder-background" :label="t('background')" class="space-y-1">
        <template #default="{ id }">
          <DfTextarea :id="id" v-model="backgroundStory" rows="2" class="rounded-lg p-2 text-xs" />
        </template>
      </DfField>

      <section v-if="choices.attributes.length" class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
        <div class="flex items-center justify-between">
          <strong class="text-[var(--text-primary)]">{{ t('cardStatsLabel') }}</strong>
          <span class="font-mono text-[11px]" :class="attrLeft < 0 ? 'text-[var(--danger)] font-semibold' : 'text-[var(--text-muted)]'">
            {{ t('genericBuilderTotal') }} {{ attrTotal }} / {{ attrBudget || '—' }}
          </span>
        </div>
        <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
          <DfField
            v-for="spec in choices.attributes"
            :key="spec.key"
            :for-id="`generic-builder-attr-${spec.key}`"
            class="space-y-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] p-2"
          >
            <template #default="{ id }">
              <label :for="id" class="block text-[11px] font-medium text-[var(--text-secondary)]">{{ spec.name }}</label>
              <DfSelect
                :id="id"
                size="xs"
                class="font-mono"
                :model-value="attrs[spec.key]"
                @update:model-value="attrs[spec.key] = Number($event)"
              >
                <option v-for="opt in spec.options" :key="opt" :value="opt">{{ opt }}</option>
              </DfSelect>
            </template>
          </DfField>
        </div>
      </section>

      <section class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
        <div class="flex items-center justify-between">
          <strong class="text-[var(--text-primary)]">{{ t('classRole') }}</strong>
          <span class="font-mono text-[11px]" :class="classBudget > 0 && classTotal !== classBudget ? 'text-[var(--danger)] font-semibold' : 'text-[var(--text-muted)]'">
            {{ t('genericBuilderLevels') }} {{ classTotal }} / {{ classBudget || '—' }}
          </span>
        </div>
        <div class="space-y-1.5">
          <div v-for="(_, key) in classLevels" :key="key" class="flex items-center gap-2">
            <span class="flex-1 font-medium text-[var(--text-primary)]">{{ key }}</span>
            <DfInput
              :model-value="classLevels[String(key)]"
              type="number"
              min="0"
              max="20"
              :aria-label="String(key)"
              class="h-8 w-20 rounded-lg px-2 font-mono text-xs"
              @update:model-value="classLevels[String(key)] = numberInput($event)"
            />
            <button type="button" class="text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" :aria-label="t('genericBuilderRemoveClass')" @click="dropClass(String(key))">
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
        <div v-if="classNames.length" class="flex gap-2">
          <div class="flex-1 min-w-0">
            <DfSelect
              :model-value="extraClass"
              size="xs"
              :aria-label="t('genericBuilderPickClass')"
              class="h-8 rounded-lg text-xs"
              @update:model-value="extraClass = String($event)"
            >
              <option value="">{{ t('genericBuilderPickClass') }}</option>
              <option v-for="cls in classNames" :key="cls" :value="cls" :disabled="Boolean(classLevels[cls])">{{ cls }}</option>
            </DfSelect>
          </div>
          <DfButton size="xs" variant="outline" :disabled="!extraClass" @click="addClass">
            <Plus class="h-3 w-3" /><span>{{ t('add') }}</span>
          </DfButton>
        </div>
      </section>

      <section class="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
        <div class="flex items-center justify-between">
          <strong class="text-[var(--text-primary)]">{{ t('skills') }}</strong>
          <span class="font-mono text-[11px]" :class="skillBudget > 0 && skillPoints > skillBudget ? 'text-[var(--danger)] font-semibold' : 'text-[var(--text-muted)]'">
            {{ t('genericBuilderPoints') }} {{ skillPoints }} / {{ skillBudget || '—' }}
          </span>
        </div>
        <div class="space-y-1.5 max-h-40 overflow-y-auto">
          <div v-for="(row, idx) in skills" :key="stableRowKey(row, 'skill')" class="flex items-center gap-2">
            <DfInput
              v-model="row.name"
              list="v3-generic-builder-skills"
              :aria-label="t('cardSkillPlaceholder')"
              :placeholder="t('cardSkillPlaceholder')"
              class="h-8 flex-1 min-w-0 w-auto rounded-lg px-2.5 text-xs"
            />
            <DfInput
              :model-value="row.value"
              type="number"
              :min="1"
              :max="skillMax || 9"
              :aria-label="t('skills')"
              class="h-8 w-20 rounded-lg px-2 font-mono text-xs"
              @update:model-value="row.value = numberInput($event)"
            />
            <button type="button" class="text-[var(--text-muted)] hover:text-[var(--danger)] cursor-pointer" :aria-label="t('deleteSkill')" @click="dropSkill(idx)">
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
        <datalist id="v3-generic-builder-skills">
          <option v-for="item in availableSkills" :key="item" :value="item" />
        </datalist>
        <DfButton size="xs" variant="outline" :disabled="Boolean(skillCountMax) && skills.length >= skillCountMax" @click="addSkill">
          <Plus class="h-3 w-3" /><span>{{ t('genericBuilderAddSkill') }}</span>
        </DfButton>
      </section>

      <p v-if="errorText" class="rounded-lg border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-2.5 text-[var(--danger)]">
        {{ errorText }}
      </p>

      <div class="flex justify-end gap-2 pt-2 border-t border-[var(--border-subtle)]">
        <DfButton size="sm" variant="ghost" @click="emit('cancel')">{{ t('cancel') }}</DfButton>
        <DfButton size="sm" variant="primary" :loading="busy" :disabled="attrLeft < 0" @click="submit">
          {{ t('genericBuilderFinish') }}
        </DfButton>
      </div>
    </template>

    <p v-else-if="errorText" class="rounded-lg border border-[var(--danger)]/40 bg-[var(--danger-soft)] p-2.5 text-[var(--danger)]">
      {{ errorText }}
    </p>

    <PortraitPickerModal
      :open="portraitOpen"
      :character-name="name"
      @close="portraitOpen = false"
      @select="(p) => { portrait = p }"
    />
  </div>
</template>
