<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RotateCcw } from 'lucide-vue-next'
import GameGlyph from '@/components/icons/GameGlyph.vue'
import { api, errorMessage } from '@/api/client'
import type { CharacterSheet, CharacterSkill, CharacterItem, CharacterPortrait, GeneratedCharacterResponse, RuleMeta, SkillSpec } from '@/api/types'
import { useToast } from '@/composables/useToast'
import { useLocale } from '@/composables/useLocale'
import SkillEditor from './SkillEditor.vue'
import ItemEditor from './ItemEditor.vue'
import PortraitPicker from './PortraitPicker.vue'
import VoicePicker from '@/components/common/VoicePicker.vue'
import {
  identitySchema, identityLabel, attrDisplayName, currencyLabel,
  isAutoHpRule, calcAutoHp, setIdentityUpdate, suggestedAttributes, skillPointCost, skillPointBudget, localizedField,
  type IdentityField, type RuleAttr,
} from '@/utils/ruleSchema'
import type { CurrencySystem } from '@/utils/currency'
import { currencyAmountToInputText, currencyEditableUnitLabel, currencyInputStep, parseCurrencyInput } from '@/utils/currency'

interface CharacterSubmit extends CharacterSheet { character_name: string }

type SheetUpdate = Partial<CharacterSheet> & { identity?: Record<string, string> }

const props = defineProps<{
  ruleMeta?: RuleMeta | null
  ruleAttrs: RuleAttr[]
  attrTotal: number
  skillPool?: Array<string | SkillSpec>
  ruleId?: string
  gameKey?: string
  language?: string
  initial?: CharacterSheet
}>()
const emit = defineEmits<{ submit: [character: CharacterSubmit]; cancel: [] }>()

const toast = useToast()
const { locale, t } = useLocale()
const step = ref<1 | 2 | 3 | 4>(1)

const characterName = ref('')
const portrait = ref<CharacterPortrait | null>()
const voiceProfile = ref('')
const identityValues = ref<Record<string, string>>({})
const identityFields = computed<IdentityField[]>(() =>
  identitySchema(props.ruleMeta).filter(f => f.key !== 'background')
)

const aiPrompt = ref('')
const generating = ref(false)

const attrs = ref<Record<string, number>>({})
const hasRuleAttrs = computed(() => props.ruleAttrs.length > 0)
// 空对象不等于"已加载的无属性规则"：CharactersView 初始值就是 {}，只有真正
// 拿到规则元数据后才算规则 schema 已就绪。
const hasRuleMeta = computed(() => Boolean(props.ruleMeta && Object.keys(props.ruleMeta).length))
const attrSum = computed(() =>
  hasRuleAttrs.value
    ? props.ruleAttrs.reduce((s, a) => s + (parseInt(String(attrs.value[a.key])) || 0), 0)
    : 0
)
const attrPoints = computed(() => Math.max(props.attrTotal, attrSum.value) - attrSum.value)
const overLimit = computed(() => hasRuleAttrs.value && attrSum.value > props.attrTotal)
const attrHint = computed(() => localizedField<string>(props.ruleMeta, 'attr_hint') || '')
const diceHint = computed(() =>
  props.ruleMeta?.mechanics === 'dnd5e_core'
    ? t('dndDiceHint')
    : ''
)
const damageDiceEnabled = computed(() => props.ruleMeta?.mechanics === 'dnd5e_core')

const skills = ref<CharacterSkill[]>([])
const background = ref('')
// canonical 金额内部保存；输入框按展示单位编辑（0.25），提交前经 parser 换算。
const gold = ref(0)
const goldInput = ref('0')
const currencySystem = computed<CurrencySystem | null>(() => props.ruleMeta?.currency_system || null)
const goldInvalid = computed(() => parseCurrencyInput(goldInput.value, currencySystem.value, { allowZero: true }) === null)
const equipment = ref<CharacterItem[]>([])
const inventory = ref<CharacterItem[]>([])
const pool = computed(() => props.skillPool || [])
const skillHint = computed(() => localizedField<string>(props.ruleMeta, 'skill_hint') || '')
const maxSkills = computed(() => Number(props.ruleMeta?.max_skills || 0))
const skillPointTotal = computed(() => skillPointBudget(props.ruleMeta, attrs.value))
const maxSkillValue = computed(() => Number(props.ruleMeta?.max_skill_value || 0))
const skillSpent = computed(() => skills.value.reduce((sum, skill) => sum + skillPointCost(skill, props.ruleMeta, attrs.value), 0))
const skillOverLimit = computed(() =>
  Boolean((maxSkills.value && skills.value.filter(s => s.name?.trim()).length > maxSkills.value)
    || (skillPointTotal.value && skillSpent.value > skillPointTotal.value)
    || (maxSkillValue.value && skills.value.some(s => (Number(s.value || 0) || 0) > maxSkillValue.value)))
)

const autoHp = computed(() => isAutoHpRule(props.ruleMeta))
const autoHpValue = computed(() => calcAutoHp(attrs.value, props.ruleMeta))

watch(
  [() => props.ruleAttrs, hasRuleMeta],
  ([ras]) => {
    if (!ras.length) {
      // ruleAttrs 可能保持同一个空数组引用，但 ruleMeta 从 null 变成已加载
      // 的无属性规则时必须清掉暂存的导入属性。
      if (hasRuleMeta.value) attrs.value = {}
      return
    }
    const suggested = suggestedAttributes(ras, props.attrTotal)
    const next: Record<string, number> = {}
    for (const a of ras) {
      next[a.key] = attrs.value[a.key] !== undefined
        ? Number(attrs.value[a.key]) || 0
        : (suggested[a.key] ?? Math.floor((a.min + a.max) / 2))
    }
    attrs.value = next
  },
  { immediate: true }
)

watch(
  () => props.initial,
  (c) => { if (c) { resetFields(); applyCharacter(c) } },
  { immediate: true }
)

function resetFields() {
  characterName.value = ''
  portrait.value = null
  voiceProfile.value = ''
  identityValues.value = {}
  skills.value = []
  background.value = ''
  gold.value = 0
  goldInput.value = '0'
  equipment.value = []
  inventory.value = []
  step.value = 1
  attrs.value = suggestedAttributes(props.ruleAttrs, props.attrTotal)
}

function fillSuggested() {
  attrs.value = suggestedAttributes(props.ruleAttrs, props.attrTotal)
}
function resetAttrs() {
  const a: Record<string, number> = {}
  for (const r of props.ruleAttrs) a[r.key] = r.min
  attrs.value = a
}

function evalDiceFormula(formula: string): number | null {
  const clean = String(formula || '').replace(/\s+/g, '').toLowerCase()
  if (!clean) return null
  // 安全解析：支持 (2d6+6)*5、3d6*5、4d6kh3、2d6+6 等常见桌游公式，绝不使用 eval。
  const multMatch = clean.match(/^\(([^()]+)\)\*(\d+)$/) || clean.match(/^([^*]+)\*(\d+)$/)
  const multiplier = multMatch ? Number(multMatch[2]) : 1
  const core = multMatch ? multMatch[1] : clean
  const diceMatch = core.match(/^(\d+)d(\d+)(?:kh(\d+))?(?:([+-])(\d+))?$/)
  if (!diceMatch) return null
  const count = Math.min(20, Math.max(1, Number(diceMatch[1])))
  const sides = Math.min(1000, Math.max(2, Number(diceMatch[2])))
  const keepHigh = diceMatch[3] ? Math.min(count, Math.max(1, Number(diceMatch[3]))) : count
  const sign = diceMatch[4] === '-' ? -1 : 1
  const bonus = diceMatch[5] ? Number(diceMatch[5]) * sign : 0
  const rolls = Array.from({ length: count }, () => Math.floor(Math.random() * sides) + 1)
    .sort((a, b) => b - a)
    .slice(0, keepHigh)
  return (rolls.reduce((s, n) => s + n, 0) + bonus) * multiplier
}

const hasRollFormulas = computed(() => props.ruleAttrs.some(attr => Boolean((attr as Record<string, unknown>).roll)))

function rollSingleAttr(attr: RuleAttr) {
  const formula = String((attr as Record<string, unknown>).roll || '').trim()
  const rolled = formula ? evalDiceFormula(formula) : null
  if (rolled !== null) {
    attrs.value[attr.key] = Math.min(attr.max, Math.max(attr.min, rolled))
    return
  }
  const span = Math.max(1, attr.max - attr.min + 1)
  attrs.value[attr.key] = attr.min + Math.floor(Math.random() * span)
}

function rollAllAttrs() {
  if (!props.ruleAttrs.length) return
  if (hasRollFormulas.value) {
    const nextAttrs: Record<string, number> = {}
    for (const a of props.ruleAttrs) {
      const formula = String((a as Record<string, unknown>).roll || '').trim()
      const rolled = formula ? evalDiceFormula(formula) : null
      nextAttrs[a.key] = rolled !== null
        ? Math.min(a.max, Math.max(a.min, rolled))
        : (attrs.value[a.key] ?? a.min)
    }
    attrs.value = nextAttrs
    return
  }
  // 无掷骰公式时，在总点数预算内随机合法分配
  const nextAttrs: Record<string, number> = {}
  let remaining = props.attrTotal
  for (const a of props.ruleAttrs) {
    nextAttrs[a.key] = a.min
    remaining -= a.min
  }
  const keys = props.ruleAttrs.map(a => a.key)
  const maxMap = Object.fromEntries(props.ruleAttrs.map(a => [a.key, a.max]))
  let guard = 0
  while (remaining > 0 && keys.length && guard < 2000) {
    guard += 1
    const key = keys[Math.floor(Math.random() * keys.length)]
    if (nextAttrs[key] < maxMap[key]) {
      nextAttrs[key] += 1
      remaining -= 1
    } else if (keys.every(k => nextAttrs[k] >= maxMap[k])) {
      break
    }
  }
  attrs.value = nextAttrs
}

async function generateByAI() {
  if (!aiPrompt.value.trim()) { toast.error(t('enterCharacterPrompt')); return }
  generating.value = true
  try {
    const body: Record<string, unknown> = { prompt: aiPrompt.value }
    if (props.gameKey) body.game_key = props.gameKey
    else if (props.ruleId) body.rule_id = props.ruleId
    body.language = props.language || locale.value
    const r = await api<GeneratedCharacterResponse>('/generate-character', { method: 'POST', body: JSON.stringify(body) })
    if (!r.ok || !r.character) throw new Error(r.error || t('generationFailed'))
    applyCharacter(r.character)
    toast.success(t('aiGeneratedCharacterToast'))
  } catch (e: unknown) { toast.error(errorMessage(e)) } finally { generating.value = false }
}

function skillToDraft(skill: string | CharacterSkill): CharacterSkill {
  if (typeof skill === 'string') return { name: skill, value: 20 }
  const row: CharacterSkill = { name: skill.name || '', value: skill.value || 20 }
  const effect = String(skill.effect || '').trim()
  if (effect) row.effect = effect
  return row
}

/** 提交侧技能投影；effect 只做长度收口，不改机械字段。 */
function skillToPayload(skill: CharacterSkill): CharacterSkill {
  const row: CharacterSkill = { name: String(skill.name).trim(), value: Number(skill.value) || 0 }
  const effect = String(skill.effect || '').trim().slice(0, 500)
  if (effect) row.effect = effect
  return row
}

function applyCharacter(c: CharacterSheet) {
  const record = c as Record<string, unknown>
  if (c.character_name) characterName.value = c.character_name
  portrait.value = c.portrait ? { ...c.portrait } : undefined
  voiceProfile.value = String(record.voice_profile || '')
  const fields = identitySchema(props.ruleMeta)
  for (const f of fields) {
    const v = c.identity?.[f.key] ?? (f.legacy_field ? record[f.legacy_field] : '') ?? ''
    if (v) identityValues.value[f.key] = String(v)
  }
  if (c.attributes) {
    const targetKeys = new Set(props.ruleAttrs.map(attr => attr.key))
    if (targetKeys.size) {
      const next: Record<string, number> = { ...suggestedAttributes(props.ruleAttrs, props.attrTotal) }
      for (const [k, v] of Object.entries(c.attributes)) {
        if (targetKeys.has(k)) next[k] = Number(v) || 0
      }
      attrs.value = next
    } else if (!hasRuleMeta.value) {
      const staged: Record<string, number> = {}
      for (const [k, v] of Object.entries(c.attributes)) staged[k] = Number(v) || 0
      attrs.value = staged
    } else {
      attrs.value = {}
    }
  }
  if (Array.isArray(c.skills) && c.skills.length) skills.value = c.skills.map(skillToDraft)
  if (Array.isArray(c.equipment)) equipment.value = c.equipment.map(it => ({ ...it }))
  if (Array.isArray(c.inventory)) inventory.value = c.inventory.map(it => ({ ...it }))
  if (c.background) background.value = c.background
  if (c.currency?.amount !== undefined) gold.value = Number(c.currency.amount) || 0
  else if (c.gold !== undefined) gold.value = Number(c.gold) || 0
  goldInput.value = currencyAmountToInputText(gold.value, currencySystem.value)
}

watch(goldInput, (text) => {
  const parsed = parseCurrencyInput(text, currencySystem.value, { allowZero: true })
  if (parsed !== null) gold.value = parsed
})

function isStepValid(s: 1 | 2 | 3 | 4): boolean {
  if (s === 1) return characterName.value.trim().length > 0
  if (s === 2) return !overLimit.value
  if (s === 3) return !skillOverLimit.value && !goldInvalid.value
  return true
}
function canNext() {
  return isStepValid(step.value)
}
function jumpStep(target: 1 | 2 | 3 | 4) {
  if (target === step.value) return
  if (target < step.value) {
    step.value = target
    return
  }
  for (let s = step.value; s < target; s += 1) {
    if (!isStepValid(s as 1 | 2 | 3 | 4)) return
  }
  step.value = target
}
function next() { if (canNext() && step.value < 4) step.value = (step.value + 1) as 1 | 2 | 3 | 4 }
function prev() { if (step.value > 1) step.value = (step.value - 1) as 1 | 2 | 3 | 4 }

function finish() {
  if (!characterName.value.trim() || overLimit.value || skillOverLimit.value) {
    toast.error(t('operationFailed'))
    return
  }
  const parsedGold = parseCurrencyInput(goldInput.value, currencySystem.value, { allowZero: true })
  if (parsedGold === null) { toast.error(t('invalidAmount')); return }
  gold.value = parsedGold

  const fields = identitySchema(props.ruleMeta)
  const updates: SheetUpdate = {}
  for (const f of fields) setIdentityUpdate(updates, f, identityValues.value[f.key] || '')
  const identity = updates.identity || {}
  identity.background = background.value

  const character: CharacterSubmit = {
    character_name: characterName.value.trim(),
    portrait: portrait.value ? { ...portrait.value } : null,
    ...(voiceProfile.value ? { voice_profile: voiceProfile.value } : {}),
    identity,
    // 规则详情没到（或加载失败）不等于"规则没有属性"：watcher 用 ruleMeta 区分这两种
    // 状态，提交时要用同一个判据，否则导入角色的属性会被静默清空。
    attributes: hasRuleAttrs.value || !hasRuleMeta.value ? { ...attrs.value } : {},
    skills: skills.value.filter(s => s.name?.trim()).map(skillToPayload),
    equipment: equipment.value.filter(it => String(it.name || '').trim()).map(it => ({
      name: String(it.name).trim(), type: it.type || 'weapon', damage: Number(it.damage) || 0,
      ...(damageDiceEnabled.value && String(it.damage_dice || '').trim() ? { damage_dice: String(it.damage_dice).trim() } : {}),
      slot: it.slot || 'main_hand', quality: it.quality || 'common',
    })),
    inventory: inventory.value.filter(it => String(it.name || '').trim()).map(it => ({ name: String(it.name).trim(), qty: Number(it.qty) || 1, effect: it.effect || '' })),
    background: background.value,
    gold: gold.value,
    currency: { amount: gold.value },
  }
  Object.assign(character, updates)
  emit('submit', character)
}
</script>

<template>
  <div class="wizard">
    <section class="wizard-inner">
      <div class="wizard-steps">
      <button
        v-for="n in ([1, 2, 3, 4] as const)"
        :key="n"
        type="button"
        :class="['wizard-step', { active: step === n, done: step > n }]"
        @click="jumpStep(n)"
      >
        <GameGlyph :name="n === 1 ? 'silhouette' : n === 2 ? 'd20' : n === 3 ? 'sparkle' : 'backpack'" :size="14" />
        <span>{{ n === 1 ? t('identityStep') : n === 2 ? t('attributes') : n === 3 ? t('skillsBackgroundStep') : t('equipment') }}</span>
      </button>
    </div>

    <div v-if="step === 1" class="wizard-pane">
      <div class="ai-block ai-block-featured df-ornate-card">
        <strong class="wizard-ai-heading"><GameGlyph name="sparkle" :size="15" /><span>{{ t('aiGenerateCharacter') }}</span></strong>
        <textarea v-model="aiPrompt" rows="2" :placeholder="t('aiCharacterPromptPlaceholder')"></textarea>
        <button type="button" class="primary wizard-icon-btn" :disabled="generating" @click="generateByAI"><GameGlyph name="sparkle" :size="14" /><span>{{ generating ? t('generatingEllipsis') : t('aiGenerate') }}</span></button>
      </div>
      <label>{{ t('characterName') }}<input v-model="characterName" :placeholder="t('nameCharacterPlaceholder')"></label>
      <PortraitPicker v-model="portrait" :rule-id="ruleId" :seed="characterName" :name="characterName" />
      <VoicePicker v-model="voiceProfile" :language="language" compact />
      <label v-for="f in identityFields" :key="f.key">{{ identityLabel(f) }}<input v-model="identityValues[f.key]"></label>
    </div>

    <div v-else-if="step === 2" class="wizard-pane">
      <p v-if="attrHint" class="form-hint">{{ attrHint }}</p>
      <p v-if="diceHint" class="form-hint">{{ diceHint }}</p>
      <template v-if="hasRuleAttrs">
        <p class="attr-points" :class="{ over: overLimit }">
          <GameGlyph name="d20" :size="15" />
          <span>{{ t('attrTotalRemaining', { sum: attrSum, total: attrTotal, remaining: attrPoints }) }}</span>
          <span v-if="overLimit" class="warn">{{ t('overLimit') }}</span>
        </p>
        <div class="attr-actions">
          <button type="button" class="primary wizard-icon-btn" data-testid="wizard-roll-attrs" @click="rollAllAttrs"><GameGlyph name="d20" :size="15" /><span>{{ hasRollFormulas ? t('wizardRollByRule') : t('wizardRandomAttrs') }}</span></button>
          <button type="button" class="wizard-icon-btn" @click="fillSuggested"><GameGlyph name="sparkle" :size="14" /><span>{{ t('fillSuggestedValues') }}</span></button>
          <button type="button" class="wizard-icon-btn" @click="resetAttrs"><RotateCcw :size="13" aria-hidden="true" /><span>{{ t('reset') }}</span></button>
        </div>
        <div class="attr-sliders">
          <div v-for="a in ruleAttrs" :key="a.key" class="attr-row">
            <span class="attr-name">{{ attrDisplayName(a) }}</span>
            <input type="range" :min="a.min" :max="a.max" v-model.number="attrs[a.key]">
            <input type="number" class="attr-val" :min="a.min" v-model.number="attrs[a.key]">
            <button v-if="(a as Record<string, unknown>).roll" type="button" class="attr-roll-btn" :title="String((a as Record<string, unknown>).roll)" @click="rollSingleAttr(a)"><GameGlyph name="d20" :size="15" /></button>
          </div>
        </div>
      </template>
      <p v-if="autoHp && autoHpValue" class="form-hint wizard-hp-hint"><GameGlyph name="heart" :size="14" /><span>{{ t('ruleSuggestedHp') }}: <strong>{{ autoHpValue }}</strong></span></p>
    </div>

    <div v-else-if="step === 3" class="wizard-pane">
      <label>{{ t('skills') }}</label>
      <p v-if="skillHint" class="form-hint">{{ skillHint }}</p>
      <p class="form-hint" :class="{ warn: skillOverLimit }">
        <span v-if="maxSkills">{{ t('skillCount', { count: skills.filter(s => s.name?.trim()).length, max: maxSkills }) }}</span>
        <span v-if="skillPointTotal"> · {{ t('skillPointsSpent', { spent: skillSpent, total: skillPointTotal }) }}</span>
        <span v-if="maxSkillValue"> · {{ t('maxSingleSkill', { max: maxSkillValue }) }}</span>
      </p>
      <SkillEditor v-model="skills" :pool="pool" />
      <label>{{ t('backgroundStory') }}<textarea v-model="background" rows="4" :placeholder="t('backgroundPlaceholder')"></textarea></label>
      <label>{{ currencyEditableUnitLabel(currencySystem, currencyLabel(ruleMeta)) }}<input type="text" inputmode="decimal" v-model="goldInput" :step="currencyInputStep(currencySystem)" :class="{ invalid: goldInvalid }"></label>
    </div>

    <div v-else-if="step === 4" class="wizard-pane">
      <p class="form-hint">{{ t('itemsStepHint') }}</p>
      <ItemEditor v-model:equipment="equipment" v-model:inventory="inventory" :damage-dice-enabled="damageDiceEnabled" />
      <aside class="wizard-review-card df-ornate-card" data-testid="wizard-review-card">
        <strong class="wizard-review-head"><GameGlyph name="scroll" :size="15" /><span>{{ t('wizardSummaryTitle') }}</span></strong>
        <p>{{ characterName || '—' }}<span v-if="autoHp && autoHpValue"> · HP {{ autoHpValue }}</span> · {{ t('skills') }} {{ skills.filter(s => s.name?.trim()).length }}</p>
        <div v-if="hasRuleAttrs" class="wizard-review-attrs">
          <span v-for="a in ruleAttrs" :key="a.key">{{ attrDisplayName(a) }} <b>{{ attrs[a.key] ?? a.min }}</b></span>
        </div>
      </aside>
    </div>

    <div class="wizard-actions">
      <button @click="emit('cancel')">{{ t('cancel') }}</button>
      <button v-if="step > 1" @click="prev">{{ t('previous') }}</button>
      <button v-if="step < 4" class="primary" :disabled="!canNext()" @click="next">{{ t('next') }}</button>
      <button v-else class="primary" @click="finish">{{ t('finish') }}</button>
    </div>
  </section>
  </div>
</template>

<style scoped>
.wizard-step,
.wizard-icon-btn,
.wizard-ai-heading,
.wizard-review-head,
.wizard-hp-hint {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
}
.wizard-ai-heading,
.wizard-review-head,
.wizard-hp-hint {
  justify-content: flex-start;
}
.attr-points {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.attr-roll-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--df-accent-strong);
}
</style>
