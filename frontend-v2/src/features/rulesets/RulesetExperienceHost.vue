<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { errorMessage } from '@/api/client'
import { fetchRulesetExperience } from '@/api/rulesets'
import type { CharacterSheet, RulesetExperienceResponse } from '@/api/types'
import { resolveRulesetAdvancementExtension, resolveRulesetExperience } from './registry'
import GenericCharacterBuilder from './GenericCharacterBuilder.vue'

const props = withDefaults(defineProps<{
  ruleId: string
  language?: string
  initial?: CharacterSheet
  embedded?: boolean
  /** false = the caller owns the levels after submission (card-library wizard). */
  chain?: boolean
}>(), { language: '', embedded: false, chain: true })
const emit = defineEmits<{
  submit: [character: CharacterSheet, options?: { targetLevel?: number }]
  cancel: []
}>()

const experience = ref<RulesetExperienceResponse | null>(null)
const loading = ref(false)
const error = ref('')
// The builder only ever produces a level-1 card.  A starting level above 1 is
// the same chain the advancement panel already runs, so the host keeps itself
// open and hands the finished character over once, at the target level.
const chaining = ref<{ character: CharacterSheet; targetLevel: number } | null>(null)
const runtimeId = computed(() => String(experience.value?.ruleset_runtime?.id || ''))
const advancement = computed(() => (
  chaining.value && runtimeId.value
    ? resolveRulesetAdvancementExtension(runtimeId.value)
    : null
))

function onBuilderSubmit(
  character: CharacterSheet,
  options?: { targetLevel?: number },
): void {
  const carried = withCarriedNarrative(character)
  const target = Math.floor(Number(options?.targetLevel || 0))
  if (props.chain && target > 1) {
    chaining.value = { character: carried, targetLevel: target }
    return
  }
  emit('submit', carried, options)
}

function onChainCompleted(character: CharacterSheet): void {
  chaining.value = null
  emit('submit', withCarriedNarrative(character))
}
// Mirrors PROFILE_FIELDS in src/webui/services/ruleset_characters.py; a
// rebuilt card must not smuggle unknown keys into the canonical profile bag.
const PROFILE_FIELDS = [
  'pronouns', 'appearance', 'personality', 'backstory', 'ideals', 'bonds', 'flaws', 'notes',
] as const

function profileFields(source: unknown): Record<string, string> {
  if (!source || typeof source !== 'object' || Array.isArray(source)) return {}
  const picked: Record<string, string> = {}
  for (const key of PROFILE_FIELDS) {
    const value = (source as Record<string, unknown>)[key]
    if (typeof value === 'string' && value.trim()) picked[key] = value
  }
  return picked
}

// 建卡器只重建机制：它拿到的是一份 draft，人物资料（ruleset_character.profile）
// 和头像都不在 draft 里，所以「用一张已写好的卡重新打开建卡器」默认会把设定清空。
// 这里把打开时的 profile 与建卡器新产出的 profile 合并（新值逐键优先），并把旧卡
// 顶层 backstory 叠回去；避免提交后角色卡退回初始状态或丢掉刚写好的故事。
function withCarriedNarrative(character: CharacterSheet): CharacterSheet {
  const initial = props.initial
  if (!initial) return character
  const next: CharacterSheet = { ...character }
  const source = initial.ruleset_character
  const target = next.ruleset_character
  const sourceProfile = (
    source && typeof source === 'object' && !Array.isArray(source)
      ? (source as Record<string, unknown>).profile
      : undefined
  )
  if (target && typeof target === 'object' && !Array.isArray(target)) {
    const targetRecord = target as Record<string, unknown>
    const merged = {
      ...profileFields(sourceProfile),
      ...profileFields(targetRecord.profile),
    }
    const topLevelStory = (next as Record<string, unknown>).backstory
    if (typeof topLevelStory === 'string' && topLevelStory.trim()) {
      merged.backstory = topLevelStory
    }
    if (Object.keys(merged).length > 0) {
      next.ruleset_character = { ...targetRecord, profile: merged } as unknown as CharacterSheet['ruleset_character']
    }
  }
  if (!next.portrait && initial.portrait && typeof initial.portrait === 'object') {
    next.portrait = { ...initial.portrait }
  }
  return next
}
let sequence = 0
const host = ref<HTMLElement | null>(null)
const returnFocus = typeof document !== 'undefined' && document.activeElement instanceof HTMLElement
  ? document.activeElement
  : null
const dialogLabel = computed(() => props.language.toLowerCase().startsWith('zh')
  ? '高级角色创建器'
  : 'Professional character builder')

function onDialogKey(event: KeyboardEvent): void {
  if (props.embedded) return
  if (event.key === 'Escape') {
    event.preventDefault()
    emit('cancel')
    return
  }
  if (event.key !== 'Tab' || !host.value) return
  const focusable = Array.from(host.value.querySelectorAll<HTMLElement>(
    'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), summary, [href], [tabindex]:not([tabindex="-1"])',
  )).filter(item => item.getClientRects().length > 0)
  if (!focusable.length) {
    event.preventDefault()
    host.value.focus()
    return
  }
  const first = focusable[0]
  const last = focusable[focusable.length - 1]
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault()
    last?.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first?.focus()
  }
}

onMounted(() => {
  if (!props.embedded) void nextTick(() => host.value?.focus())
})
onBeforeUnmount(() => returnFocus?.focus())

const component = computed(() => {
  if (!experience.value) return null
  // 专门为本规则写的建卡器优先；没有时，只要运行时声明自己是专业建卡（会实现
  // builder_choices / validate / finalize），就走规则驱动的通用建卡器——新插件
  // 不必再让平台为它补一个 Vue 组件。
  const bespoke = resolveRulesetExperience(experience.value.experience.profile)
  if (bespoke) return bespoke
  const builder = experience.value.ruleset_runtime?.capabilities?.character_builder
  return builder === 'professional' ? GenericCharacterBuilder : null
})

watch(
  () => [props.ruleId, props.language] as const,
  async ([ruleId, language]) => {
    const current = ++sequence
    loading.value = true
    error.value = ''
    experience.value = null
    chaining.value = null
    try {
      const result = await fetchRulesetExperience(ruleId, language)
      if (current !== sequence) return
      experience.value = result
      const hasBespoke = Boolean(resolveRulesetExperience(result.experience.profile))
      const professional = result.ruleset_runtime?.capabilities?.character_builder === 'professional'
      if (!hasBespoke && !professional) {
        error.value = `Unsupported ruleset experience: ${result.experience.profile}`
      }
    } catch (cause: unknown) {
      if (current === sequence) error.value = errorMessage(cause)
    } finally {
      if (current === sequence) loading.value = false
    }
  },
  { immediate: true },
)
</script>

<template>
  <div
    ref="host"
    :class="['ruleset-experience-host', { embedded }]"
    :role="embedded ? 'region' : 'dialog'"
    :aria-label="dialogLabel"
    :aria-modal="embedded ? undefined : true"
    :tabindex="embedded ? undefined : -1"
    @keydown="onDialogKey"
  >
    <div v-if="loading" class="ruleset-host-state" role="status">正在读取高级规则数据…</div>
    <div v-else-if="error" class="ruleset-host-state error-banner" role="alert">
      <p>{{ error }}</p>
      <button @click="emit('cancel')">返回</button>
    </div>
    <component
      :is="advancement.component"
      v-else-if="advancement && chaining"
      :rule-id="ruleId"
      :character="chaining.character"
      :language="language"
      :target-level="chaining.targetLevel"
      @applied="onChainCompleted"
      @chain-completed="onChainCompleted"
      @cancel="emit('cancel')"
    />
    <div v-else-if="chaining" class="ruleset-host-state error-banner" role="alert">
      <p>{{ language.toLowerCase().startsWith('zh') ? '当前规则尚未注册升级界面。' : 'This ruleset has no registered advancement interface.' }}</p>
      <button @click="emit('cancel')">{{ language.toLowerCase().startsWith('zh') ? '返回' : 'Back' }}</button>
    </div>
    <component
      :is="component"
      v-else-if="component && experience"
      :rule-id="ruleId"
      :language="language"
      :initial="initial"
      :embedded="embedded"
      :experience="experience.experience"
      @submit="onBuilderSubmit"
      @cancel="emit('cancel')"
    />
  </div>
</template>

<style scoped>
.ruleset-experience-host:not(.embedded) {
  position: fixed;
  inset: 0;
  z-index: 1200;
  display: grid;
  place-items: center;
  padding: 18px;
  background: rgb(8 12 18 / 76%);
  backdrop-filter: blur(10px);
}
.ruleset-experience-host.embedded { width: 100%; }
.ruleset-host-state {
  width: min(560px, 100%);
  padding: 28px;
  border: 1px solid var(--border-color, #425064);
  border-radius: 18px;
  background: var(--card-bg, #151c27);
  text-align: center;
}
.ruleset-host-state button { min-height: 44px; }
.ruleset-host-state button:focus-visible { outline: 3px solid var(--df-interactive-strong, #64d7cf); outline-offset: 2px; }
@media (max-width: 640px) {
  .ruleset-experience-host:not(.embedded) { padding: 0; place-items: stretch; }
}
@media (prefers-reduced-motion: reduce) {
  .ruleset-experience-host:not(.embedded) { backdrop-filter: none; }
}
</style>
