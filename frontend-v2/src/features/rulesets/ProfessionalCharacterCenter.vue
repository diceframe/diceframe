<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { api, errorMessage } from '@/api/client'
import { useConfirm } from '@/composables/useConfirm'
import type {
  CharacterClassFeature,
  CharacterClassResource,
  CharacterPermanentModifier,
  CharacterPortrait,
  CharacterSheet,
  JsonObject,
  RestFreeCastSlot,
  RestOptions,
  RestSessionStatus,
  RestSpellOption,
  RoleplayProfile,
  RitualOption,
  RulesetSpellOption,
  SpellPreparationOptions,
} from '@/api/types'
import PortraitPicker from '@/components/admin/PortraitPicker.vue'
import RoleplayProfileEditor from '@/components/common/RoleplayProfileEditor.vue'
import BookOfShadowsField from './character-center/BookOfShadowsField.vue'
import CharacterHeroBanner from './character-center/CharacterHeroBanner.vue'
import CharacterOverviewTab, { type SaveRow, type SkillRow } from './character-center/CharacterOverviewTab.vue'
import CharacterSpellsTab from './character-center/CharacterSpellsTab.vue'
import {
  decideLiveRest,
  fetchLiveCharacterRestOptions,
  fetchLiveCharacterRitualOptions,
  fetchLiveCharacterSpellOptions,
  performLiveCharacterRitual,
  resolveLiveCharacterRest,
  type RestSubmissionOptions,
} from '@/api/rulesets'

const props = withDefaults(defineProps<{
  character: CharacterSheet
  target: 'game' | 'card'
  ruleId: string
  language?: string
  gameKey?: string
  userId?: string
  cardId?: string
  restSession?: RestSessionStatus | null
  initialFocus?: 'rest'
  /** GM 才能裁决队伍休息；缺省按玩家处理，绝不自行提权。 */
  isGm?: boolean
  gmTitle?: string
}>(), { language: 'zh-CN', gameKey: '', userId: '', cardId: '', isGm: false, gmTitle: 'DM' })
const emit = defineEmits<{
  saved: [character: CharacterSheet, reason?: 'profile' | 'rest']
  'rest-pending': []
  cancel: []
}>()

type Tab = 'overview' | 'profile' | 'build' | 'rest' | 'spells'
const activeTab = ref<Tab>('overview')
const restCenter = ref<HTMLElement | null>(null)
watch(() => props.initialFocus, focus => {
  if (focus !== 'rest' || props.target !== 'game') return
  activeTab.value = 'rest'
  void nextTick(() => restCenter.value?.scrollIntoView?.({ block: 'nearest' }))
}, { immediate: true })
const hostTitle = computed(() => props.gmTitle.trim() || 'DM')
const busy = ref(false)
const failure = ref('')
const zh = computed(() => props.language.toLowerCase().startsWith('zh'))
const text = (cn: string, en: string) => zh.value ? cn : en
const { confirm } = useConfirm()
const canonical = computed<JsonObject>(() => {
  const value = props.character.ruleset_character
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as JsonObject
    : {}
})
const identity = computed(() => (canonical.value.identity as JsonObject | undefined) || {})
const build = computed(() => (canonical.value.build as JsonObject | undefined) || {})
const abilities = computed(() => (canonical.value.abilities as JsonObject | undefined) || {})
const resources = computed(() => (canonical.value.resources as JsonObject | undefined) || {})
const derived = computed(() => (canonical.value.derived as JsonObject | undefined) || {})
const spellcasting = computed(() => (canonical.value.spellcasting as JsonObject | undefined) || {})
const classMagic = computed(() => (spellcasting.value.class as JsonObject | undefined) || {})
const progression = computed(() => (canonical.value.progression as JsonObject | undefined) || {})
const classLevels = computed(() => (build.value.class_levels as JsonObject[] | undefined) || [])
const hp = computed(() => Number(resources.value.hp || props.character.hp || 0))
const maxHp = computed(() => Number(resources.value.max_hp || props.character.max_hp || 0))
const restType = ref<'short' | 'long'>('short')
const restConfirmed = ref(false)
const restHitDice = reactive<Record<string, number>>({})
const hitDiceRows = computed(() => Object.entries(
  (resources.value.hit_dice as Record<string, number> | undefined) || {},
).map(([die, available]) => ({
  die,
  available: Number(available || 0),
  maximum: Number(classLevels.value[0]?.level || available || 0),
})))
const myRestStatus = computed(() => props.restSession?.participants?.find(row => row.user_id === props.userId)?.status || '')

// 长休换准备法术：容量、替换上限与合法性全部来自服务端策略，前端只负责选择与提示。
const spellOptions = ref<SpellPreparationOptions | null>(null)
const spellLoadError = ref('')
const spellDraft = reactive<{ prepared: string[]; cantrips: string[] }>({
  prepared: [],
  cantrips: [],
})
const spellPolicy = computed(() => spellOptions.value?.policy || null)
const canChangePrepared = computed(() => (
  restType.value === 'long'
  && !!spellPolicy.value
  && (
    spellPolicy.value.long_rest_replace === 'any'
    || Number(spellPolicy.value.long_rest_replace) > 0
  )
))
const canChangeCantrips = computed(() => (
  canChangePrepared.value && spellPolicy.value?.cantrip_swap_on === 'long_rest'
))
const spellLevelGroups = computed(() => {
  const groups = new Map<number, RulesetSpellOption[]>()
  for (const spell of spellOptions.value?.leveled_spells || []) {
    const list = groups.get(spell.level) || []
    list.push(spell)
    groups.set(spell.level, list)
  }
  return [...groups.entries()]
    .sort((left, right) => left[0] - right[0])
    .map(([level, spells]) => ({ level, spells }))
})
const preparedOld = computed(() => new Set(spellOptions.value?.prepared_spell_refs || []))
const cantripOld = computed(() => new Set(spellOptions.value?.cantrip_refs || []))
const preparedSwapLeft = computed(() => {
  const policy = spellPolicy.value
  if (!policy) return 0
  if (policy.long_rest_replace === 'any') return Number.POSITIVE_INFINITY
  const dropped = [...preparedOld.value]
    .filter(ref => !spellDraft.prepared.includes(ref)).length
  return Math.max(0, Number(policy.long_rest_replace) - dropped)
})
const cantripSwapLeft = computed(() => {
  if (!canChangeCantrips.value) return 0
  const dropped = [...cantripOld.value]
    .filter(ref => !spellDraft.cantrips.includes(ref)).length
  return Math.max(0, 1 - dropped)
})
const preparedReady = computed(() => (
  !canChangePrepared.value
  || spellDraft.prepared.length === Number(spellOptions.value?.prepared_capacity || 0)
))
const preparedChanged = computed(() => {
  if (!canChangePrepared.value) return false
  const same = (left: string[], right: string[]) => (
    [...left].sort().join('|') === [...right].sort().join('|')
  )
  return (
    !same(spellDraft.prepared, spellOptions.value?.prepared_spell_refs || [])
    || (
      canChangeCantrips.value
      && !same(spellDraft.cantrips, spellOptions.value?.cantrip_refs || [])
    )
  )
})
const preparedChangeHint = computed(() => {
  if (!canChangePrepared.value) return ''
  const capacity = Number(spellOptions.value?.prepared_capacity || 0)
  const swap = spellPolicy.value?.long_rest_replace
  if (spellDraft.prepared.length !== capacity) {
    return text(
      `已选 ${spellDraft.prepared.length} / ${capacity}，需要选满才能提交`,
      `${spellDraft.prepared.length} / ${capacity} selected; fill the capacity to submit`,
    )
  }
  if (swap !== 'any' && swap !== undefined && Number(swap) > 0) {
    return text(
      `本次最多替换 ${swap} 个旧法术`,
      `At most ${swap} old spell(s) may be replaced`,
    )
  }
  return text('可以自由重排准备列表', 'The list may be rearranged freely')
})

async function loadSpellOptions(): Promise<void> {
  if (props.target !== 'game' || !props.gameKey || !props.userId) return
  spellLoadError.value = ''
  try {
    const response = await fetchLiveCharacterSpellOptions(props.gameKey, props.userId)
    spellOptions.value = response.spells
    resetSpellDraft()
  } catch (cause: unknown) {
    spellLoadError.value = errorMessage(cause)
  }
}

function resetSpellDraft(): void {
  spellDraft.prepared = [...(spellOptions.value?.prepared_spell_refs || [])]
  spellDraft.cantrips = [...(spellOptions.value?.cantrip_refs || [])]
}

function togglePrepared(ref: string): void {
  const index = spellDraft.prepared.indexOf(ref)
  if (index >= 0) {
    // 未准备的旧法术只能在下手名额内换掉。
    if (preparedOld.value.has(ref) && preparedSwapLeft.value < 1) return
    spellDraft.prepared.splice(index, 1)
    return
  }
  if (spellDraft.prepared.length >= Number(spellOptions.value?.prepared_capacity || 0)) return
  spellDraft.prepared.push(ref)
}

function toggleCantrip(ref: string): void {
  const index = spellDraft.cantrips.indexOf(ref)
  if (index >= 0) {
    if (cantripOld.value.has(ref) && cantripSwapLeft.value < 1) return
    spellDraft.cantrips.splice(index, 1)
    return
  }
  const capacity = Number(spellOptions.value?.cantrip_capacity || 0)
    || spellDraft.cantrips.length
  if (spellDraft.cantrips.length >= capacity) return
  spellDraft.cantrips.push(ref)
}

// 队伍休息在全员申报后停在 awaiting_approval：游戏时间由 DM 的裁决推进，
// 玩家侧只显示「等待」，GM 侧才出现确认/拒绝。
const restAwaitingDecision = computed(() => props.restSession?.status === 'awaiting_approval')
const restDecisionBusy = ref(false)
const restDurationLabel = computed(() => {
  const minutes = Number(props.restSession?.duration_minutes || 0)
  if (!minutes) return ''
  return minutes % 60 === 0
    ? text(`${minutes / 60} 小时`, `${minutes / 60} h`)
    : text(`${minutes} 分钟`, `${minutes} min`)
})
async function decideRest(approve: boolean): Promise<void> {
  if (props.target !== 'game' || !props.gameKey || restDecisionBusy.value) return
  restDecisionBusy.value = true
  failure.value = ''
  try {
    const response = await decideLiveRest(props.gameKey, approve, operationId('rest-decision'))
    if (!response.ok) throw new Error(response.error || text('裁决失败', 'Could not record the decision'))
    restOptionsLoaded.value = false
    emit('rest-pending')
  } catch (cause: unknown) {
    failure.value = errorMessage(cause)
  } finally {
    restDecisionBusy.value = false
  }
}

// 长休的两类声明都来自服务端：地形选项与法术研究候选由规则运行时算好后下发，
// 前端只负责画出来与回填，不维护第二份合法表。
const restOptions = ref<RestOptions | null>(null)
const restOptionsFailure = ref('')
const restOptionsLoaded = ref(false)
// 这份选项是按哪个角色版本算出来的。队伍休息要由 DM 批准，批准时角色卡是被
// 别人推进的——不记版本的话面板会一直画着休息前的额度。
const restOptionsRevision = ref<number | null>(null)
const restTerrain = ref('')
const restStudySlot = ref('')
const restStudySpell = ref('')
// 短休恢复：按资源池记"每级买回几个"，点数池记"买回几点"。全部是玩家的选择，
// 预算与剩余槽数都来自服务端投影。
const restRecoverySlots = ref<Record<string, Record<number, number>>>({})
const restRecoveryPoints = ref<Record<string, number>>({})
// 书之魔契：影之书在短休或长休结束时可选重唤；两池都选满才整份提交，
// 不选或只选一部分都不改变现有影之书。
const restBookCantrips = ref<string[]>([])
const restBookRituals = ref<string[]>([])
const restBookField = computed(() => restOptions.value?.book_of_shadows || null)
const restBookComplete = computed(() => {
  const field = restBookField.value
  return !!field
    && restBookCantrips.value.length === field.cantrip_count
    && restBookRituals.value.length === field.ritual_count
})
const restTerrainOptions = computed(() => restOptions.value?.land_terrain?.options || [])
const restStudyRows = computed<RestFreeCastSlot[]>(() => restOptions.value?.free_cast || [])
const restStudyRow = computed<RestFreeCastSlot | null>(() => (
  restStudyRows.value.find(row => row.slot_id === restStudySlot.value) || null
))
// 当前研究的那一项不算"候选"：把它自己再选一遍是合法的空操作，但没有意义。
const restStudySpellOptions = computed<RestSpellOption[]>(() => (
  (restStudyRow.value?.options || []).filter(option => option.ref !== restStudyRow.value?.spell_ref)
))
const restChoicesReady = computed(() => {
  // 读不到选项时不要拦住休息：让服务端按既有语义处理（地形缺失会产事件）。
  if (!restOptions.value) return true
  if (restType.value === 'short') return restRecoveryValid.value
  if (restType.value !== 'long') return true
  if (restOptions.value.land_terrain?.required && !restTerrain.value) return false
  return !restStudySlot.value || Boolean(restStudySpell.value)
})
watch(restStudySlot, () => { restStudySpell.value = '' })

// 恢复数量只能是整数：服务端 `_plan_slot_recovery` / `_plan_point_recovery` 都
// 要求 int。`<input type="number" step="1">` 挡得住上下箭头，挡不住手输 1.5，
// 所以这边统一取整，让"显示的总数"与"真正提交的数"是同一个数。
function recoveryCount(value: unknown): number {
  const numeric = Number(value ?? 0)
  return Number.isFinite(numeric) ? Math.max(0, Math.trunc(numeric)) : 0
}
// 短休的恢复预算：预算、每级还空着的槽、当日还剩几次，全部由服务端算好下发。
// 前端只画数字并挡住"超过预算"，不重算 ceil(level/2)——那是规则事实。
const restRecoveryRows = computed(() => {
  const names = new Map(
    (Array.isArray(props.character.class_resources) ? props.character.class_resources : [])
      .map(row => [row.id, row.name] as const),
  )
  return (restOptions.value?.short_recovery || []).map(item => {
    const usesLeft = Number(item.uses_left || 0)
    const slots = (item.slots || []).filter(slot => Number(slot.expended) > 0)
    const picked = restRecoverySlots.value[item.resource_id] || {}
    const points = recoveryCount(restRecoveryPoints.value[item.resource_id])
    const total = item.mode === 'points'
      ? points
      : slots.reduce((sum, slot) => sum + slot.level * recoveryCount(picked[slot.level]), 0)
    const ceiling = item.mode === 'points'
      ? Math.min(Number(item.spent || 0), Number(item.budget || 0))
      : Number(item.budget || 0)
    // 每级还有自己的上限：买回的数不能超过这一级已消耗的数量。服务端会逐级
    // 拒绝（"cannot recover more level N slots than are expended"），但让玩家
    // 先点得动再报错是坏体验。
    const overPicked = slots.reduce(
      (worst, slot) => Math.max(worst, recoveryCount(picked[slot.level]) - Number(slot.expended)),
      0,
    )
    return {
      resourceId: item.resource_id,
      mode: item.mode,
      budget: Number(item.budget || 0),
      usesLeft,
      slots,
      total,
      ceiling,
      overPicked,
      label: names.get(item.resource_id) || item.resource_id,
    }
  }).filter(item => item.usesLeft > 0 && (item.mode === 'points'
    ? item.ceiling > 0
    : item.slots.length > 0))
})
const restRecoveryValid = computed(
  () => restRecoveryRows.value.every(
    item => item.total <= item.ceiling && item.overPicked <= 0,
  ),
)
async function loadRestOptions(): Promise<void> {
  if (props.target !== 'game' || !props.gameKey || !props.userId) return
  restOptionsFailure.value = ''
  try {
    const response = await fetchLiveCharacterRestOptions(props.gameKey, props.userId)
    if (!response.ok) {
      throw new Error(response.error || text('读取休息选项失败', 'Failed to read rest options'))
    }
    restOptions.value = response.rest_options || { land_terrain: null, free_cast: [] }
    restOptionsLoaded.value = true
    restOptionsRevision.value = Number(props.character.ruleset_revision || 0)
    restTerrain.value = restOptions.value.land_terrain?.current || ''
    restStudySlot.value = ''
    restStudySpell.value = ''
    restRecoverySlots.value = Object.fromEntries(
      (restOptions.value.short_recovery || []).map(item => [
        item.resource_id,
        Object.fromEntries((item.slots || []).map(slot => [slot.level, 0])),
      ]),
    )
    restRecoveryPoints.value = {}
    restBookCantrips.value = []
    restBookRituals.value = []
  } catch (cause: unknown) {
    // 选项读不到不等于不能休息：降级为旧行为，并把原因显示在面板上。
    restOptions.value = null
    restOptionsFailure.value = errorMessage(cause)
  }
}
// 只在真的打开休整页时才问服务端：两种休息现在都有声明（短休有恢复预算），
// 但没人点"休整与恢复"就一次请求都不该发。
watch([activeTab, restType], ([tab]) => {
  if (tab !== 'rest' || restOptionsLoaded.value) return
  void loadRestOptions()
}, { immediate: true })

// 角色卡被别人推进（DM 批准了队伍休息、队友结算、外部刷新）时，这份选项立刻
// 过期：额度、已消耗的槽、当日剩余次数全变了。只认版本号，避免自己刚写完
// 又被自己的 saved 触发一次重复拉取。
watch(() => Number(props.character.ruleset_revision || 0), revision => {
  if (restOptionsRevision.value === null || restOptionsRevision.value === revision) return
  restOptionsLoaded.value = false
  void loadRestOptions()
  void loadRitualOptions()
})

// 仪式（Magical Cunning / Eldritch Master）不是休息：它自己花掉 1 分钟再回槽。
// 选项与休息分开拉，因为它的失败不该影响休息面板，反之亦然。
const ritualOptions = ref<RitualOption[]>([])
const ritualFailure = ref('')
const ritualNote = ref('')
const ritualConfirmed = ref(false)
const ritualBusy = ref(false)
const ritualRows = computed(() => ritualOptions.value.filter(
  row => Number(row.uses_left) > 0 && Number(row.expended) > 0,
))
const ritualLabels = computed(() => new Map(
  (Array.isArray(props.character.class_resources) ? props.character.class_resources : [])
    .map(row => [row.id, row.name] as const),
))
function ritualLabel(row: RitualOption): string {
  return ritualLabels.value.get(row.resource_id) || row.resource_id
}
async function loadRitualOptions(): Promise<void> {
  if (props.target !== 'game' || !props.gameKey || !props.userId) return
  ritualFailure.value = ''
  try {
    const response = await fetchLiveCharacterRitualOptions(props.gameKey, props.userId)
    ritualOptions.value = response.ok ? (response.ritual_options || []) : []
    if (!response.ok) ritualFailure.value = response.error || ''
  } catch (cause: unknown) {
    // 读不到仪式不等于角色卡坏了：只在面板上说一声，不拦休息。
    ritualOptions.value = []
    ritualFailure.value = errorMessage(cause)
  }
}
watch(activeTab, tab => {
  if (tab === 'rest') void loadRitualOptions()
}, { immediate: true })

async function performRitual(row: RitualOption): Promise<void> {
  if (!ritualConfirmed.value || ritualBusy.value) return
  ritualBusy.value = true
  ritualNote.value = ''
  try {
    const response = await performLiveCharacterRitual(props.gameKey, props.userId, {
      resource_id: row.resource_id,
      expected_revision: Number(props.character.ruleset_revision || 0),
      operation_id: operationId('ritual'),
    })
    if (!response.ok) {
      ritualNote.value = response.error || text('仪式未能完成', 'The rite could not be completed')
      return
    }
    ritualConfirmed.value = false
    // 时间已经推进、槽已经回来：把角色卡交回给外层刷新，再重读剩余次数。
    if (response.character) emit('saved', response.character as CharacterSheet)
    await loadRitualOptions()
  } catch (cause: unknown) {
    ritualNote.value = errorMessage(cause)
  } finally {
    ritualBusy.value = false
  }
}

// 职业能力与职业资源完全来自服务端投影：前端不判断职业等级、不算武艺骰、
// 不算资源上限，只渲染 name / current / maximum。
const classFeatures = computed<CharacterClassFeature[]>(() => (
  Array.isArray(props.character.class_features) ? props.character.class_features : []
))
const classResourceRows = computed(() => (
  (Array.isArray(props.character.class_resources) ? props.character.class_resources : [])
    .filter(row => Number(row.maximum) > 0)
))
// 永久修正（研读手册/宝典）也是服务端投影：这里只渲染来源名与效果，不重算属性。
const permanentModifiers = computed<CharacterPermanentModifier[]>(() => (
  Array.isArray(props.character.permanent_modifiers) ? props.character.permanent_modifiers : []
))
function featureValueText(feature: CharacterClassFeature): string {
  const values = (feature.values || {}) as Record<string, unknown>
  const parts: string[] = []
  const die = values.unarmed_damage_die
  if (typeof die === 'string' && die) parts.push(`${text('武艺骰', 'Martial Arts die')} ${die}`)
  const abilities = values.unarmed_ability_choice
  if (Array.isArray(abilities) && abilities.length) {
    parts.push(`${text('攻击属性', 'Attack ability')} ${abilities.map(item => abilityName(String(item))).join(' / ')}`)
  }
  return parts.join(' · ')
}
function resourcePercent(resource: CharacterClassResource): number {
  const maximum = Number(resource.maximum || 0)
  if (maximum <= 0) return 0
  return Math.min(100, Math.max(0, Number(resource.current || 0) / maximum * 100))
}

const form = reactive<{
  character_name: string
  portrait: CharacterPortrait | null
  profile: Record<string, string>
  roleplay_profile: RoleplayProfile | null
}>({
  character_name: '',
  portrait: null,
  profile: {},
  roleplay_profile: null,
})

const initialProfileSnapshot = ref('')
const loadedRoleplayProfile = ref('')
function profileSnapshot(): string {
  return JSON.stringify({
    character_name: form.character_name,
    portrait: form.portrait,
    profile: form.profile,
    roleplay_profile: form.roleplay_profile,
  })
}
const profileDirty = computed(() => Boolean(initialProfileSnapshot.value) && profileSnapshot() !== initialProfileSnapshot.value)

const loadedSubjectKey = ref('')
const subjectKey = computed(() => `${props.target}:${props.cardId}:${props.gameKey}:${props.userId}`)

watch(
  () => [subjectKey.value, props.character] as const,
  ([key, character]) => {
    const switchedSubject = key !== loadedSubjectKey.value
    if (!switchedSubject && profileDirty.value) return
    loadedSubjectKey.value = key
    const nested = character.ruleset_character as JsonObject | undefined
    const nestedIdentity = (nested?.identity as JsonObject | undefined) || {}
    const profile = (nested?.profile as JsonObject | undefined) || {}
    form.character_name = String(nestedIdentity.name || character.character_name || '')
    form.portrait = character.portrait?.kind ? { ...character.portrait } : null
    form.profile = Object.fromEntries(
      ['pronouns', 'appearance', 'personality', 'backstory', 'ideals', 'bonds', 'flaws', 'notes']
        .map(k => [k, String(profile[k] || '')]),
    )
    form.roleplay_profile = character.roleplay_profile
      ? JSON.parse(JSON.stringify(character.roleplay_profile)) as RoleplayProfile
      : null
    loadedRoleplayProfile.value = JSON.stringify(form.roleplay_profile)
    initialProfileSnapshot.value = profileSnapshot()
  },
  { immediate: true, deep: true },
)
watch(
  () => [props.restSession?.active, props.restSession?.rest] as const,
  ([active, rest]) => {
    if (active && (rest === 'short' || rest === 'long')) {
      restType.value = rest
      activeTab.value = 'rest'
    }
  },
  { immediate: true },
)

function restoreProfileSnapshot(): void {
  try {
    const saved = JSON.parse(initialProfileSnapshot.value) as { character_name: string; portrait: CharacterPortrait | null; profile: Record<string, string>; roleplay_profile: RoleplayProfile | null }
    form.character_name = saved.character_name
    form.portrait = saved.portrait
    form.profile = { ...saved.profile }
    form.roleplay_profile = saved.roleplay_profile ? { ...saved.roleplay_profile } : null
  } catch { /* ignore */ }
}

async function confirmDiscard(): Promise<boolean> {
  if (!profileDirty.value) return true
  if (!(await confirm({ content: text('人物资料有未保存的修改，确定关闭并放弃修改？', 'You have unsaved profile changes. Close without saving?') }))) {
    return false
  }
  restoreProfileSnapshot()
  return true
}

async function switchTab(next: Tab): Promise<void> {
  if (next === activeTab.value) return
  if (activeTab.value === 'profile' && profileDirty.value) {
    if (!(await confirm({ content: text('人物资料有未保存的修改，确定离开并放弃修改？', 'You have unsaved profile changes. Leave without saving?') }))) return
    restoreProfileSnapshot()
  }
  activeTab.value = next
}

async function handleCancel(): Promise<void> {
  if (!(await confirmDiscard())) return
  emit('cancel')
}

defineExpose({ confirmDiscard })
// 准备法术候选只在玩家真的切到长休时拉一次；短休不需要，也不必每次开卡都多打一次请求。
watch(restType, value => {
  if (value !== 'long' || spellOptions.value || spellLoadError.value) return
  void loadSpellOptions()
}, { immediate: true })

const abilityLabels: Record<string, [string, string]> = {
  str: ['力量', 'Strength'], dex: ['敏捷', 'Dexterity'], con: ['体质', 'Constitution'],
  int: ['智力', 'Intelligence'], wis: ['感知', 'Wisdom'], cha: ['魅力', 'Charisma'],
}
const alignmentLabels: Record<string, [string, string]> = {
  lawful_good: ['守序善良', 'Lawful Good'], neutral_good: ['中立善良', 'Neutral Good'],
  chaotic_good: ['混乱善良', 'Chaotic Good'], lawful_neutral: ['守序中立', 'Lawful Neutral'],
  true_neutral: ['绝对中立', 'True Neutral'], neutral: ['中立', 'Neutral'],
  chaotic_neutral: ['混乱中立', 'Chaotic Neutral'], lawful_evil: ['守序邪恶', 'Lawful Evil'],
  neutral_evil: ['中立邪恶', 'Neutral Evil'], chaotic_evil: ['混乱邪恶', 'Chaotic Evil'],
}
const referenceLabels: Record<string, [string, string]> = {
  human: ['人类', 'Human'], dwarf: ['矮人', 'Dwarf'], elf: ['精灵', 'Elf'], halfling: ['半身人', 'Halfling'],
  dragonborn: ['龙裔', 'Dragonborn'], gnome: ['侏儒', 'Gnome'], goliath: ['歌利亚', 'Goliath'], orc: ['兽人', 'Orc'], tiefling: ['提夫林', 'Tiefling'],
  soldier: ['士兵', 'Soldier'], acolyte: ['侍僧', 'Acolyte'], artisan: ['工匠', 'Artisan'], charlatan: ['江湖骗子', 'Charlatan'],
  criminal: ['罪犯', 'Criminal'], entertainer: ['艺人', 'Entertainer'], farmer: ['农夫', 'Farmer'], guard: ['卫兵', 'Guard'],
  guide: ['向导', 'Guide'], hermit: ['隐士', 'Hermit'], merchant: ['商人', 'Merchant'], noble: ['贵族', 'Noble'], sage: ['智者', 'Sage'], sailor: ['水手', 'Sailor'], scribe: ['抄写员', 'Scribe'], wayfarer: ['漂泊者', 'Wayfarer'],
  small: ['小型', 'Small'], medium: ['中型', 'Medium'],
  barbarian: ['野蛮人', 'Barbarian'], bard: ['吟游诗人', 'Bard'], cleric: ['牧师', 'Cleric'], druid: ['德鲁伊', 'Druid'],
  fighter: ['战士', 'Fighter'], monk: ['武僧', 'Monk'], paladin: ['圣武士', 'Paladin'], ranger: ['游侠', 'Ranger'],
  rogue: ['游荡者', 'Rogue'], sorcerer: ['术士', 'Sorcerer'], warlock: ['魔契师', 'Warlock'], wizard: ['法师', 'Wizard'],
  single_class: ['单职业', 'Single class'], multiclass: ['多职业', 'Multiclass'],
  acrobatics: ['体操', 'Acrobatics'], animal_handling: ['驯兽', 'Animal Handling'], arcana: ['奥秘', 'Arcana'], athletics: ['运动', 'Athletics'],
  deception: ['欺瞒', 'Deception'], history: ['历史', 'History'], insight: ['洞悉', 'Insight'], intimidation: ['威吓', 'Intimidation'],
  investigation: ['调查', 'Investigation'], medicine: ['医药', 'Medicine'], nature: ['自然', 'Nature'], perception: ['察觉', 'Perception'],
  performance: ['表演', 'Performance'], persuasion: ['游说', 'Persuasion'], religion: ['宗教', 'Religion'], sleight_of_hand: ['巧手', 'Sleight of Hand'],
  stealth: ['隐匿', 'Stealth'], survival: ['求生', 'Survival'],
}
function refName(value: unknown): string {
  const key = String(value || '').split(':').at(-1) || ''
  if (!key) return '—'
  const label = referenceLabels[key]
  return label ? (zh.value ? label[0] : label[1]) : key.replaceAll('_', ' ')
}
function alignmentName(value: unknown): string {
  const key = String(value || '')
  const label = alignmentLabels[key]
  return label ? (zh.value ? `${label[0]}（${label[1]}）` : label[1]) : refName(value)
}
function abilityName(key: string): string {
  const label = abilityLabels[key]
  return label ? (zh.value ? `${label[0]}（${key.toUpperCase()}）` : label[1]) : key.toUpperCase()
}
function modifier(score: unknown): string {
  const value = Math.floor((Number(score || 10) - 10) / 2)
  return value >= 0 ? `+${value}` : String(value)
}
function spellRefs(key: string): string[] {
  return ((classMagic.value[key] as string[] | undefined) || []).map(refName)
}
// 起源专长（魔法学徒）授予的戏法与 1 环法术：独立于职业法术，按所选施法属性施放。
const featSpellRows = computed(() => {
  const rows = (spellcasting.value.magic_initiate as JsonObject[] | undefined) || []
  return rows.map(row => ({
    feat: refName(row.feat_ref),
    ability: abilityName(String(row.spellcasting_ability || '')),
    cantrips: ((row.cantrip_ids as string[] | undefined) || []).map(refName),
    spell: row.level_1_spell_id ? refName(row.level_1_spell_id) : '',
    freeCastUsed: Boolean(row.free_cast_used),
  }))
})

const spellSlotRows = computed(() => {
  const current = (classMagic.value.slots_current as Record<string, unknown> | undefined) || {}
  const maximum = (classMagic.value.slots_max as Record<string, unknown> | undefined) || {}
  const levels = [...new Set([...Object.keys(current), ...Object.keys(maximum)])]
    .filter(level => /^\d+$/.test(level))
    .sort((a, b) => Number(a) - Number(b))
  return levels.map(level => ({
    level,
    current: Number(current[level] || 0),
    maximum: Number(maximum[level] || 0),
  }))
})

const hasSpellcasting = computed(() => Boolean(
  classMagic.value.ability
  || spellSlotRows.value.length > 0
  || spellRefs('cantrip_refs').length > 0
  || spellRefs('prepared_spell_refs').length > 0
  || featSpellRows.value.length > 0,
))
watch(hasSpellcasting, ok => {
  if (!ok && activeTab.value === 'spells') activeTab.value = 'overview'
})

const ruleDisplayLabel = computed(() => {
  const binding = (canonical.value.rule_binding as JsonObject | undefined) || {}
  const version = String(binding.content_version || '').trim()
  const runtimeId = String(binding.runtime_id || props.ruleId || '').trim()
  if (runtimeId === 'core:dnd2024' || props.ruleId === 'dnd2024_srd') {
    return version ? `5E 2024 · ${version}` : '5E 2024 SRD'
  }
  return runtimeId || props.ruleId
})

const abilityRows = computed(() => Object.entries(abilities.value).map(([key, score]) => ({
  key,
  label: abilityName(key),
  score: Number(score || 10),
  modifier: modifier(score),
})))

const proficiencyBonus = computed(() => Number(derived.value.proficiency_bonus || 0))
const skillAbilityMap: Record<string, string> = {
  acrobatics: 'dex', animal_handling: 'wis', arcana: 'int', athletics: 'str',
  deception: 'cha', history: 'int', insight: 'wis', intimidation: 'cha',
  investigation: 'int', medicine: 'wis', nature: 'int', perception: 'wis',
  performance: 'cha', persuasion: 'cha', religion: 'int', sleight_of_hand: 'dex',
  stealth: 'dex', survival: 'wis',
}
const saveRows = computed<SaveRow[]>(() => {
  const profs = (canonical.value.proficiencies as JsonObject | undefined) || {}
  const saveRefs = new Set(((profs.saving_throw_refs as string[] | undefined) || []).map(r => r.split(':').at(-1) || r))
  const derivedSaves = (derived.value.saving_throws as Record<string, unknown> | undefined) || {}
  return (['str', 'dex', 'con', 'int', 'wis', 'cha'] as const).map(key => {
    const proficient = saveRefs.has(key)
    const mod = Math.floor((Number(abilities.value[key] || 10) - 10) / 2)
    const raw = typeof derivedSaves[key] === 'number'
      ? Number(derivedSaves[key])
      : mod + (proficient ? proficiencyBonus.value : 0)
    const labelEntry = abilityLabels[key]
    return {
      key,
      label: labelEntry ? text(labelEntry[0], labelEntry[1]) : key.toUpperCase(),
      bonus: raw >= 0 ? `+${raw}` : String(raw),
      proficient,
    }
  })
})

const skillRows = computed<SkillRow[]>(() => {
  const profs = (canonical.value.proficiencies as JsonObject | undefined) || {}
  const skillSet = new Set(((profs.skill_refs as string[] | undefined) || []).map(r => r.split(':').at(-1) || r))
  const skillValues = (profs.skill_values as Record<string, unknown> | undefined) || {}
  const skillParts = (profs.skill_parts as Record<string, JsonObject | undefined> | undefined) || {}
  return Object.entries(skillAbilityMap).map(([key, ab]) => {
    const part = skillParts[key]
    const contribution = typeof part?.contribution === 'number' ? Number(part.contribution) : null
    const pb = proficiencyBonus.value
    const expertise = contribution !== null && pb > 0 && contribution >= pb * 2
    const proficient = expertise || skillSet.has(key) || (contribution !== null && pb > 0 && contribution >= pb)
    const mod = typeof part?.ability_modifier === 'number'
      ? Number(part.ability_modifier)
      : Math.floor((Number(abilities.value[ab] || 10) - 10) / 2)
    const raw = typeof skillValues[key] === 'number'
      ? Number(skillValues[key])
      : contribution !== null
        ? mod + contribution
        : mod + (proficient ? pb : 0)
    return {
      key,
      label: refName(key),
      ability: String(part?.ability || ab).toUpperCase(),
      bonus: raw >= 0 ? `+${raw}` : String(raw),
      proficient,
      expertise,
    }
  })
})

const initiativeLabel = computed(() => {
  const raw = typeof derived.value.initiative === 'number'
    ? Number(derived.value.initiative)
    : Math.floor((Number(abilities.value.dex || 10) - 10) / 2)
  return raw >= 0 ? `+${raw}` : String(raw)
})

const speedLabel = computed(() => {
  const speeds = derived.value.speeds as JsonObject | undefined
  const raw = typeof derived.value.speed === 'number'
    ? Number(derived.value.speed)
    : typeof speeds?.walk === 'number'
      ? Number(speeds.walk)
      : 30
  return text(`${raw} 尺`, `${raw} ft`)
})

const passivePerceptionValue = computed(() => {
  if (typeof derived.value.passive_perception === 'number') return Number(derived.value.passive_perception)
  const perception = skillRows.value.find(s => s.key === 'perception')
  return 10 + Number(perception?.bonus || 0)
})

const equipmentItems = computed<string[]>(() => {
  const liveEquipment: unknown[] = Array.isArray(props.character.equipment) ? props.character.equipment : []
  if (liveEquipment.length > 0) {
    return liveEquipment
      .map(item => {
        if (typeof item === 'string') return item.trim()
        if (!item || typeof item !== 'object') return ''
        const rec = item as Record<string, unknown>
        const named = String(rec.name || '').trim()
        if (named) return named
        return rec.item_ref ? refName(rec.item_ref) : ''
      })
      .filter(name => name && name !== '—')
  }
  const equipment = (canonical.value.equipment as JsonObject | undefined) || {}
  const refs = (equipment.item_refs as string[] | undefined) || []
  return refs.map(refName).filter(name => name && name !== '—')
})

function stepHitDie(die: string, max: number, delta: number): void {
  const current = recoveryCount(restHitDice[die])
  restHitDice[die] = Math.max(0, Math.min(max, current + delta))
}

function stepRecoverySlot(resourceId: string, level: number, max: number, delta: number): void {
  if (!restRecoverySlots.value[resourceId]) restRecoverySlots.value[resourceId] = {}
  const current = recoveryCount(restRecoverySlots.value[resourceId][level])
  restRecoverySlots.value[resourceId][level] = Math.max(0, Math.min(max, current + delta))
}

function stepRecoveryPoints(resourceId: string, max: number, delta: number): void {
  const current = recoveryCount(restRecoveryPoints.value[resourceId])
  restRecoveryPoints.value[resourceId] = Math.max(0, Math.min(max, current + delta))
}

async function save(): Promise<void> {
  busy.value = true
  failure.value = ''
  try {
    const path = props.target === 'card'
      ? `/character-cards/${encodeURIComponent(props.cardId)}/profile`
      : `/games/${encodeURIComponent(props.gameKey)}/character/${encodeURIComponent(props.userId)}/profile`
    const response = await api<{ ok: boolean; character?: CharacterSheet; card?: CharacterSheet; error?: string; error_code?: string }>(path, {
      method: 'PATCH',
      body: JSON.stringify({
        character_name: form.character_name,
        portrait: form.portrait,
        profile: form.profile,
        ...(JSON.stringify(form.roleplay_profile) !== loadedRoleplayProfile.value
          ? { roleplay_profile: form.roleplay_profile }
          : {}),
      }),
    })
    if (!response.ok) {
      if (response.error_code === 'PROFESSIONAL_CHARACTER_BLUEPRINT_REQUIRED') {
        throw new Error(text(
          '这个专业角色缺少规则数据，请重新打开当前规则的专业建卡器完成后再保存。',
          'This professional character is missing its rules data. Reopen the current professional character builder and finish it before saving.',
        ))
      }
      throw new Error(response.error || text('保存失败', 'Save failed'))
    }
    initialProfileSnapshot.value = profileSnapshot()
    loadedRoleplayProfile.value = JSON.stringify(form.roleplay_profile)
    emit('saved', response.character || response.card || props.character, 'profile')
  } catch (cause: unknown) {
    failure.value = errorMessage(cause)
  } finally { busy.value = false }
}

function operationId(prefix: string): string {
  return typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

async function completeRest(): Promise<void> {
  if (props.target !== 'game' || !props.gameKey || !props.userId || !restConfirmed.value) return
  if (!restChoicesReady.value) return
  busy.value = true
  failure.value = ''
  try {
    const spend = Object.fromEntries(
      hitDiceRows.value.map(({ die, available }) => [
        die,
        Math.max(0, Math.min(available, Number(restHitDice[die] || 0))),
      ]),
    )
    // 没有改动就整块不发：服务端会拒绝「换了个寂寞」的提交。长休的声明只在
    // 长休提交，短休一个字都不带——服务端对错配的入口是硬拒绝，与其靠它拦，
    // 不如从源头不发。
    const longRest = restType.value === 'long'
    const freeCast: Record<string, string> = {}
    if (longRest && restStudySlot.value && restStudySpell.value) {
      freeCast[restStudySlot.value] = restStudySpell.value
    }
    // 短休的恢复预算：只在短休提交，只发真的选了的那几格。长休由服务端按
    // 自己的规则回满，带 recovery 过去会被硬拒。
    const recovery: Record<string, { slots?: Record<string, number>; points?: number }> = {}
    if (!longRest) {
      for (const item of restRecoveryRows.value) {
        if (item.mode === 'points') {
          const points = recoveryCount(restRecoveryPoints.value[item.resourceId])
          if (points > 0) recovery[item.resourceId] = { points }
          continue
        }
        const picked = restRecoverySlots.value[item.resourceId] || {}
        const slots: Record<string, number> = {}
        for (const slot of item.slots) {
          const count = recoveryCount(picked[slot.level])
          if (count > 0) slots[String(slot.level)] = count
        }
        if (Object.keys(slots).length) recovery[item.resourceId] = { slots }
      }
    }
    const options: RestSubmissionOptions | null = (
      preparedChanged.value || longRest || Object.keys(recovery).length > 0
      || restBookComplete.value
    )
      ? {
          ...(preparedChanged.value
            ? {
                preparedSpells: {
                  prepared_spell_refs: [...spellDraft.prepared],
                  ...(canChangeCantrips.value
                    ? { cantrip_refs: [...spellDraft.cantrips] }
                    : {}),
                },
              }
            : {}),
          landTerrain: longRest ? restTerrain.value || undefined : undefined,
          freeCast: longRest ? freeCast : undefined,
          recovery: Object.keys(recovery).length ? recovery : undefined,
          bookOfShadows: restBookComplete.value
            ? {
                cantrips: [...restBookCantrips.value],
                rituals: [...restBookRituals.value],
              }
            : undefined,
        }
      : null
    const response = await resolveLiveCharacterRest(
      props.gameKey,
      props.userId,
      restType.value,
      spend,
      Number(props.character.ruleset_revision || 0),
      operationId('rest'),
      options,
    )
    if (response.pending && !response.resolved) {
      restConfirmed.value = false
      emit('rest-pending')
      return
    }
    emit('saved', response.character as CharacterSheet, 'rest')
    // 结算后旧候选已经过期；重拉一次，草稿跟着新的准备列表重置。
    void loadSpellOptions()
    // 休息之后"当前研究"可能已经变了，重新问一次；短休的恢复次数也少了一次，
    // 两种休息都要重拉，否则下一次还会画着上一次的剩余额度。
    restOptionsLoaded.value = false
    void loadRestOptions()
  } catch (cause: unknown) {
    failure.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="professional-character-center">
    <CharacterHeroBanner
      :name="form.character_name"
      :rule-label="ruleDisplayLabel"
      :class-summary="classLevels.map(row => refName(row.class_ref)).join(' / ') || refName(props.character.class)"
      :level="Number(build.level || props.character.level || 1)"
      :hp="hp"
      :max-hp="maxHp"
      :armor-class="Number(derived.armor_class || 0) || '—'"
      :initiative="initiativeLabel"
      :speed="speedLabel"
      :passive-perception="passivePerceptionValue"
      :portrait="form.portrait"
      :show-quick-rest="target === 'game' && activeTab !== 'rest'"
      :zh="zh"
      @go-rest="switchTab('rest')"
    />

    <nav class="center-tabs" :class="{ 'has-five-tabs': hasSpellcasting }" :aria-label="text('角色资料分类', 'Character sections')">
      <button type="button" data-tab="overview" :class="{ active: activeTab === 'overview' }" @click="switchTab('overview')">{{ text('基础信息', 'Basic information') }}</button>
      <button type="button" data-tab="profile" :class="{ active: activeTab === 'profile' }" @click="switchTab('profile')">
        {{ text('人物资料', 'Profile') }}<span v-if="profileDirty" class="tab-dirty-dot" data-testid="profile-dirty-dot" aria-hidden="true">●</span>
      </button>
      <button type="button" data-tab="build" :class="{ active: activeTab === 'build' }" @click="switchTab('build')">{{ text('构筑与成长', 'Build & growth') }}</button>
      <button type="button" data-tab="rest" :class="{ active: activeTab === 'rest' }" @click="switchTab('rest')">{{ text('休整与恢复', 'Rest & recovery') }}</button>
      <button v-if="hasSpellcasting" type="button" data-tab="spells" :class="{ active: activeTab === 'spells' }" @click="switchTab('spells')">{{ text('法术', 'Spells') }}</button>
    </nav>

    <div class="center-scroll-region">
      <CharacterOverviewTab
        v-if="activeTab === 'overview'"
        :level="Number(build.level || props.character.level || 1)"
        :class-label="refName(classLevels[0]?.class_ref || props.character.class)"
        :hp="hp"
        :max-hp="maxHp"
        :armor-class="Number(derived.armor_class || 0) || '—'"
        :proficiency-bonus="proficiencyBonus"
        :abilities="abilityRows"
        :saves="saveRows"
        :skills="skillRows"
        :equipment-items="equipmentItems"
        :class-features="classFeatures"
        :permanent-modifiers="permanentModifiers"
        :feature-value-text="featureValueText"
        :zh="zh"
      />

      <form v-else-if="activeTab === 'profile'" class="center-panel profile-panel" @submit.prevent="save">
      <p class="safe-edit-note">{{ text('以下都是叙事资料，可随时修改；不会重算属性、装备、生命值或法术。', 'Everything here is narrative profile data and never recalculates abilities, equipment, HP, or spells.') }}</p>
      <label>{{ text('角色名', 'Character name') }}<input v-model="form.character_name" maxlength="120" required></label>
      <PortraitPicker v-model="form.portrait" :rule-id="ruleId" :seed="cardId || userId || form.character_name" :name="form.character_name" />
      <div class="profile-grid">
        <label>{{ text('称谓 / 代词', 'Pronouns') }}<input v-model="form.profile.pronouns" :placeholder="text('例如：她 / he / they', 'For example: she / he / they')"></label>
        <label>{{ text('外貌特征', 'Appearance') }}<textarea v-model="form.profile.appearance" rows="3" :placeholder="text('别人第一眼会注意到什么？', 'What do people notice first?')"></textarea></label>
        <label class="profile-wide">{{ text('性格与习惯', 'Personality') }}<textarea v-model="form.profile.personality" rows="3" :placeholder="text('紧张时、开心时会怎么做？', 'How do they act when nervous or happy?')"></textarea></label>
        <label class="profile-wide">{{ text('人物经历', 'Backstory') }}<textarea v-model="form.profile.backstory" rows="5" :placeholder="text('从哪里来？为什么踏上冒险？', 'Where did they come from, and why do they adventure?')"></textarea></label>
        <label>{{ text('理想', 'Ideals') }}<textarea v-model="form.profile.ideals" rows="2" :placeholder="text('最相信什么？', 'What do they believe in most?')"></textarea></label>
        <label>{{ text('牵绊', 'Bonds') }}<textarea v-model="form.profile.bonds" rows="2" :placeholder="text('最在意的人、地点或承诺', 'A person, place, or promise that matters')"></textarea></label>
        <label>{{ text('弱点', 'Flaws') }}<textarea v-model="form.profile.flaws" rows="2" :placeholder="text('什么会让他做出不理智的选择？', 'What leads them into bad decisions?')"></textarea></label>
        <label>{{ text('仅供自己记录', 'Personal notes') }}<textarea v-model="form.profile.notes" rows="2"></textarea></label>
      </div>
      <RoleplayProfileEditor v-model="form.roleplay_profile" compact />
      </form>

      <div v-else-if="activeTab === 'build'" class="center-panel read-only-panel">
      <p class="locked-note">{{ text('这些字段共同决定角色规则能力。为避免角色失效，此处只读；升级请使用“职业升级”。', 'These fields determine the legal build and are read-only here. Use Class advancement to level up safely.') }}</p>
      <dl>
        <div><dt>{{ text('物种', 'Species') }}</dt><dd>{{ refName(identity.species_ref) }}</dd></div>
        <div><dt>{{ text('背景', 'Background') }}</dt><dd>{{ refName(identity.background_ref) }}</dd></div>
        <div><dt>{{ text('阵营', 'Alignment') }}</dt><dd>{{ alignmentName(identity.alignment) }}</dd></div>
        <div><dt>{{ text('体型', 'Size') }}</dt><dd>{{ refName(identity.size) }}</dd></div>
        <div><dt>{{ text('职业', 'Class') }}</dt><dd>{{ classLevels.map(row => `${refName(row.class_ref)} Lv.${row.level}`).join(' / ') || '—' }}</dd></div>
        <div><dt>{{ text('升级方式', 'Progression') }}</dt><dd>{{ refName(progression.mode) }}</dd></div>
      </dl>
      <h3>{{ text('熟练项', 'Proficiencies') }}</h3>
      <div class="tag-list"><span v-for="skill in ((canonical.proficiencies as JsonObject)?.skill_refs as string[]) || []" :key="skill">{{ refName(skill) }}</span></div>
      <h3>{{ text('语言', 'Languages') }}</h3>
      <!-- 语言不参与任何判定，它是给玩家与 GM 的权威参考：这个角色懂什么语言、
           怪物说的是什么语言。所以它只出现在角色卡这一处，不进战斗 actor 视图。 -->
      <div v-if="((canonical.proficiencies as JsonObject)?.language_refs as string[])?.length" class="tag-list">
        <span v-for="language in ((canonical.proficiencies as JsonObject)?.language_refs as string[])" :key="language">{{ refName(language) }}</span>
      </div>
      <p v-else class="locked-note">{{ text('尚未记录语言。', 'No languages recorded yet.') }}</p>
      <h3>{{ text('规则来源', 'Rules source') }}</h3>
      <code>{{ (canonical.rule_binding as JsonObject)?.content_version || '—' }}</code>
      </div>

      <CharacterSpellsTab
        v-else-if="activeTab === 'spells' && hasSpellcasting"
        :ability-label="classMagic.ability ? abilityName(String(classMagic.ability)) : '—'"
        :spell-attack-bonus="Number(derived.spell_attack_bonus || 0)"
        :spell-save-dc="Number(derived.spell_save_dc || 0) || '—'"
        :spell-slot-rows="spellSlotRows"
        :cantrips="spellRefs('cantrip_refs')"
        :prepared-spells="spellRefs('prepared_spell_refs')"
        :feat-spell-rows="featSpellRows"
        :zh="zh"
      />

      <div v-else class="center-panel read-only-panel magic-panel rest-panel">
      <p class="locked-note">{{ text('职业资源、生命骰与休整结果由规则引擎权威结算，不需要手工计算。', 'Class resources, Hit Dice, and rest recovery are resolved automatically by the rules engine.') }}</p>
      <section v-if="classResourceRows.length" class="resource-section class-resource-section">
        <div class="section-heading"><h3>{{ text('职业资源', 'Class resources') }}</h3><span>{{ text('当前 / 上限', 'Current / max') }}</span></div>
        <div class="spell-slot-grid">
          <article v-for="resource in classResourceRows" :key="resource.id" class="spell-slot-card">
            <small>{{ resource.name }}</small>
            <strong>{{ resource.current }} <span>/ {{ resource.maximum }}</span></strong>
            <div class="slot-meter" aria-hidden="true"><i :style="{ width: `${resourcePercent(resource)}%` }"></i></div>
          </article>
        </div>
      </section>
      <section class="resource-section hit-dice-resource">
        <div class="section-heading"><h3>{{ text('生命骰', 'Hit Dice') }}</h3><span>{{ text('短休可用于恢复生命值', 'Used to recover HP during a short rest') }}</span></div>
        <div v-if="hitDiceRows.length" class="spell-slot-grid">
          <article v-for="row in hitDiceRows" :key="row.die" class="spell-slot-card">
            <small>{{ row.die }}</small>
            <strong>{{ row.available }} <span>/ {{ row.maximum }}</span></strong>
            <div class="slot-meter" aria-hidden="true"><i :style="{ width: `${row.maximum ? Math.min(100, Math.max(0, row.available / row.maximum * 100)) : 0}%` }"></i></div>
          </article>
        </div>
        <p v-else class="empty-resource">{{ text('当前没有生命骰数据。', 'No Hit Dice data at this level.') }}</p>
      </section>
      <section v-if="target === 'game'" ref="restCenter" class="rest-center">
        <div><h3>{{ text('需要恢复？在这里完成休息', 'Need to recover? Complete a rest here') }}</h3><p>{{ text('你只选择休息类型和要花几颗生命骰；实际骰点、生命值、法术位和职业资源都由服务端计算。', 'Choose the rest type and how many Hit Dice to spend. The server rolls and updates HP, spell slots, and class resources.') }}</p></div>
        <div v-if="restSession?.active || restSession?.status === 'completed' || restSession?.status === 'rejected'" class="party-rest-status" role="status">
          <strong>{{ restSession.status === 'completed' ? text('队伍休息已完成', 'Party rest completed') : restSession.status === 'rejected' ? text(`${hostTitle} 拒绝了这次休息`, `The ${hostTitle} rejected this rest`) : restSession.status === 'awaiting_approval' ? text(`全员已提交，等待 ${hostTitle} 裁决`, `Everyone is ready; waiting for the ${hostTitle}`) : text(`队伍${restSession.rest === 'short' ? '短休' : '长休'}准备：${restSession.ready_count}/${restSession.active_count}`, `Party ${restSession.rest === 'short' ? 'short' : 'long'} rest: ${restSession.ready_count}/${restSession.active_count} ready`) }}</strong>
          <span v-for="row in restSession.participants" :key="row.user_id" :class="row.status">{{ row.character_name }} · {{ row.status === 'submitted' ? text('已准备', 'Ready') : text('等待', 'Waiting') }}</span>
        </div>
        <div v-if="isGm && restAwaitingDecision" class="rest-decision" role="group" aria-label="rest decision">
          <p class="rest-options-help">{{ text(`批准后游戏时间将推进${restDurationLabel || '规则声明的时长'}；拒绝则角色与时序都不变。`, `Approving advances game time by ${restDurationLabel || 'the ruleset duration'}; rejecting leaves characters and the clock untouched.`) }}</p>
          <div class="rest-decision-actions">
            <button type="button" class="primary" data-testid="rest-approve" :disabled="restDecisionBusy" @click="decideRest(true)">{{ text('确认休息', 'Approve rest') }}</button>
            <button type="button" data-testid="rest-reject" :disabled="restDecisionBusy" @click="decideRest(false)">{{ text('拒绝', 'Reject') }}</button>
          </div>
        </div>
        <div class="rest-types">
          <label class="rest-type-option" :class="{ selected: restType === 'short' }"><input v-model="restType" type="radio" value="short" :disabled="restSession?.active"> <span><b>{{ text('短休', 'Short Rest') }}</b><small>{{ text('花生命骰回血，并恢复部分职业资源', 'Spend Hit Dice and recover some class resources') }}</small></span></label>
          <label class="rest-type-option" :class="{ selected: restType === 'long' }"><input v-model="restType" type="radio" value="long" :disabled="restSession?.active"> <span><b>{{ text('长休', 'Long Rest') }}</b><small>{{ text('回满生命值、生命骰、法术位与大部分资源', 'Restore HP, Hit Dice, spell slots, and most resources') }}</small></span></label>
        </div>
        <div v-if="restType === 'short' && hitDiceRows.length" class="hit-dice-grid">
          <label v-for="row in hitDiceRows" :key="row.die">
            <span>{{ row.die }} · {{ text(`可用 ${row.available}`, `${row.available} available`) }}</span>
            <div class="stepper-control">
              <button type="button" class="stepper-btn" :data-testid="`hit-die-dec-${row.die}`" :disabled="recoveryCount(restHitDice[row.die]) <= 0" @click.prevent="stepHitDie(row.die, row.available, -1)">−</button>
              <input v-model.number="restHitDice[row.die]" type="number" min="0" :max="row.available">
              <button type="button" class="stepper-btn" :data-testid="`hit-die-inc-${row.die}`" :disabled="recoveryCount(restHitDice[row.die]) >= row.available" @click.prevent="stepHitDie(row.die, row.available, 1)">+</button>
            </div>
          </label>
        </div>
        <p v-if="restType === 'short'" class="server-roll-note">{{ text('不用自己填骰点：DiceFrame 会在服务端掷生命骰，刷新或重试也不会重复结算。', 'Do not enter roll results: DiceFrame rolls on the server, and retries cannot apply the rest twice.') }}</p>
        <fieldset v-if="restType === 'short' && restRecoveryRows.length" class="rest-recovery">
          <legend>{{ text('短休恢复（可选）', 'Short Rest recovery (optional)') }}</legend>
          <p class="rest-options-help">{{ text('预算由规则决定：每级最多买回这一级已消耗的数量，合计环阶不能超过预算；不填就是这一项不恢复。', 'The rules set the budget: each level can buy back at most its expended slots, the combined levels may not exceed it, and leaving it empty recovers nothing.') }}</p>
          <div v-for="item in restRecoveryRows" :key="item.resourceId" class="rest-recovery-row">
            <div class="rest-recovery-head">
              <b>{{ item.label }}</b>
              <span>{{ item.mode === 'points' ? text(`预算 ${item.ceiling} 点`, `${item.ceiling} points`) : text(`预算 ${item.budget} 环`, `${item.budget} combined levels`) }} · {{ text(`今日剩余 ${item.usesLeft} 次`, `${item.usesLeft} left today`) }}</span>
            </div>
            <label v-if="item.mode === 'points'" class="rest-recovery-field">
              <span>{{ text('买回点数', 'Points to regain') }}</span>
              <div class="stepper-control">
                <button type="button" class="stepper-btn" :disabled="recoveryCount(restRecoveryPoints[item.resourceId]) <= 0" @click.prevent="stepRecoveryPoints(item.resourceId, item.ceiling, -1)">−</button>
                <input v-model.number="restRecoveryPoints[item.resourceId]" type="number" min="0" step="1" :max="item.ceiling">
                <button type="button" class="stepper-btn" :disabled="recoveryCount(restRecoveryPoints[item.resourceId]) >= item.ceiling" @click.prevent="stepRecoveryPoints(item.resourceId, item.ceiling, 1)">+</button>
              </div>
            </label>
            <template v-else>
              <label v-for="slot in item.slots" :key="slot.level" class="rest-recovery-field">
                <span>{{ text(`${slot.level} 环（已用 ${slot.expended}）`, `Level ${slot.level} (${slot.expended} expended)`) }}</span>
                <div class="stepper-control">
                  <button type="button" class="stepper-btn" :disabled="recoveryCount(restRecoverySlots[item.resourceId]?.[slot.level]) <= 0" @click.prevent="stepRecoverySlot(item.resourceId, slot.level, Math.min(slot.expended, item.budget), -1)">−</button>
                  <input v-model.number="restRecoverySlots[item.resourceId][slot.level]" type="number" min="0" step="1" :max="Math.min(slot.expended, item.budget)">
                  <button type="button" class="stepper-btn" :disabled="recoveryCount(restRecoverySlots[item.resourceId]?.[slot.level]) >= Math.min(slot.expended, item.budget)" @click.prevent="stepRecoverySlot(item.resourceId, slot.level, Math.min(slot.expended, item.budget), 1)">+</button>
                </div>
              </label>
            </template>
            <p v-if="item.overPicked > 0" class="rest-options-error" role="alert">{{ text(`有一级买回得比已消耗还多 ${item.overPicked} 个。`, `${item.overPicked} more than were expended at some level.`) }}</p>
            <p v-if="item.total > item.ceiling" class="rest-options-error" role="alert">{{ text(`超出预算：已选 ${item.total}，最多 ${item.ceiling}。`, `Over budget: ${item.total} chosen, at most ${item.ceiling}.`) }}</p>
          </div>
        </fieldset>
        <section v-if="canChangePrepared" class="rest-preparation">
          <div class="section-heading">
            <h3>{{ text('长休结束时的法术准备', 'Spell preparation after this long rest') }}</h3>
            <span>{{ text(`准备位 ${spellDraft.prepared.length} / ${spellOptions?.prepared_capacity || 0}`, `${spellDraft.prepared.length} / ${spellOptions?.prepared_capacity || 0} prepared`) }}</span>
          </div>
          <p class="server-roll-note">{{ preparedChangeHint }}</p>
          <p v-if="spellLoadError" class="center-error" role="alert">{{ spellLoadError }}</p>
          <div v-if="canChangeCantrips" class="spell-pick-group">
            <h4>{{ text('戏法', 'Cantrips') }}<small>{{ text('长休可替换 1 个', 'One may be replaced after this rest') }}</small></h4>
            <div class="spell-chip-grid">
              <button v-for="spell in spellOptions?.cantrips || []" :key="spell.ref" type="button" class="spell-chip" :class="{ selected: spellDraft.cantrips.includes(spell.ref) }" @click="toggleCantrip(spell.ref)">{{ spell.name }}</button>
            </div>
          </div>
          <div v-for="group in spellLevelGroups" :key="group.level" class="spell-pick-group">
            <h4>{{ text(`${group.level} 环法术`, `Level ${group.level} spells`) }}</h4>
            <div class="spell-chip-grid">
              <button v-for="spell in group.spells" :key="spell.ref" type="button" class="spell-chip" :class="{ selected: spellDraft.prepared.includes(spell.ref) }" @click="togglePrepared(spell.ref)">{{ spell.name }}</button>
            </div>
          </div>
          <button type="button" class="spell-undo" :disabled="!preparedChanged" @click="resetSpellDraft">{{ text('撤销法术改动', 'Undo spell changes') }}</button>
        </section>
        <p v-if="restType === 'long' && restOptionsFailure" class="rest-options-error" role="alert">{{ restOptionsFailure }}</p>
        <p v-if="restType === 'short' && restOptionsFailure" class="rest-options-error" role="alert">{{ text('恢复选项没能读到，这次短休不会恢复法术位。', 'The recovery options could not be read, so this Short Rest gives no spell slots back.') }} {{ restOptionsFailure }}</p>

        <fieldset v-if="restType === 'long' && restTerrainOptions.length" class="rest-terrain">
          <legend>{{ text('选择地形', 'Land terrain') }}</legend>
          <p class="rest-options-help">{{ text('大地结社每次长休都要确认地形；确认同一个地形不产生变化。', 'Circle of the Land confirms a terrain on every long rest; repeating the same one changes nothing.') }}</p>
          <label v-for="option in restTerrainOptions" :key="option" class="rest-terrain-option" :class="{ selected: restTerrain === option }">
            <input v-model="restTerrain" type="radio" :value="option"> {{ option }}
          </label>
        </fieldset>
        <fieldset v-if="restType === 'long' && restStudyRows.length" class="rest-study">
          <legend>{{ text('研究法术书（可选）', 'Study the spellbook (optional)') }}</legend>
          <p class="rest-options-help">{{ text('每次长休最多替换一项已研究的法术；不选则两格都保持不变。', 'At most one studied spell may be replaced per long rest; leave it alone to keep both.') }}</p>
          <label class="rest-study-row">
            <span>{{ text('要替换的一格', 'Slot to replace') }}</span>
            <select v-model="restStudySlot">
              <option value="">{{ text('不替换', 'No change') }}</option>
              <option v-for="row in restStudyRows" :key="row.slot_id" :value="row.slot_id">
                {{ row.spell_name || row.slot_id }} · {{ text(`${row.spell_level} 环`, `level ${row.spell_level}`) }}
              </option>
            </select>
          </label>
          <label v-if="restStudySlot" class="rest-study-row">
            <span>{{ text('替换为', 'Replace with') }}</span>
            <select v-model="restStudySpell" :disabled="!restStudySpellOptions.length">
              <option value="">{{ restStudySpellOptions.length ? text('请选择法术', 'Choose a spell') : text('没有合法候选', 'No legal spell') }}</option>
              <option v-for="spell in restStudySpellOptions" :key="spell.ref" :value="spell.ref">{{ spell.name }}</option>
            </select>
          </label>
          <p v-if="restStudySlot && !restStudySpellOptions.length" class="rest-options-help">{{ text('法术书里没有另一项同环阶、施法时间为动作的法术。', 'No other spell of the same level with an Action casting time is in the spellbook.') }}</p>
        </fieldset>
        <BookOfShadowsField
          v-if="restBookField"
          :field="restBookField"
          :cantrips="restBookCantrips"
          :rituals="restBookRituals"
          @update:cantrips="restBookCantrips = $event"
          @update:rituals="restBookRituals = $event"
        />
        <div class="rest-actions">
          <label class="rest-confirm"><input v-model="restConfirmed" type="checkbox"><span>{{ text('我确认游戏内时间会随本次休息推进', 'I understand that in-game time advances during this rest') }}</span></label>
        </div>
        <button type="button" class="primary rest-submit" :disabled="busy || ritualBusy || !restConfirmed || !preparedReady || !restChoicesReady || myRestStatus === 'submitted' || restSession?.status === 'resolving'" @click="completeRest">{{ busy ? text('结算中…', 'Resolving…') : restAwaitingDecision ? text(`已提交，等待 ${hostTitle} 裁决`, `Submitted; waiting for the ${hostTitle}`) : myRestStatus === 'submitted' ? text('已提交，等待队伍', 'Submitted, waiting for party') : restSession?.status === 'resolving' ? text('队伍结算中…', 'Resolving party rest…') : restType === 'short' ? text('确认短休 · +1 小时', 'Confirm Short Rest · +1h') : text('确认长休 · +8 小时', 'Confirm Long Rest · +8h') }}</button>
      </section>
      <section v-if="target === 'game' && (ritualRows.length || ritualFailure)" class="ritual-center">
        <div class="section-heading">
          <h3>{{ text('仪式', 'Timed ritual') }}</h3>
          <span v-if="ritualRows.length">{{ text('结束时推进游戏时间', 'Advances game time when it ends') }}</span>
        </div>
        <p v-if="ritualFailure" class="center-error" role="alert">{{ ritualFailure }}</p>
        <p v-if="ritualRows.length" class="rest-options-help">{{ text('仪式会真的花掉这段时间：结束时才回槽，期间不进入等待状态。', 'The rite really spends its minutes: the slots return when it ends, and nothing is left pending in between.') }}</p>
        <div v-for="row in ritualRows" :key="row.resource_id" class="ritual-row">
          <div class="rest-recovery-head">
            <b>{{ ritualLabel(row) }}</b>
            <span>{{ text(`${row.minutes} 分钟 · 恢复 ${row.regain} 个 ${row.slot_level} 环 Pact 槽（已用 ${row.expended}/${row.maximum}）`, `${row.minutes} min · regain ${row.regain} level ${row.slot_level} Pact slots (${row.expended}/${row.maximum} expended)`) }}</span>
          </div>
          <p class="rest-options-help">{{ text(`今日剩余 ${row.uses_left} 次`, `${row.uses_left} left today`) }}<template v-if="row.full_budget"> · {{ text('已按全部已消耗恢复', 'regains every expended slot') }}</template></p>
          <button type="button" class="primary ritual-submit" :disabled="ritualBusy || busy || !ritualConfirmed" @click="performRitual(row)">{{ ritualBusy ? text('举行中…', 'Performing…') : text(`举行仪式（${row.minutes} 分钟）`, `Perform the rite (${row.minutes} min)`) }}</button>
        </div>
        <label v-if="ritualRows.length" class="rest-confirm"><input v-model="ritualConfirmed" type="checkbox"><span>{{ text('我确认仪式会推进游戏内时间', 'I understand the rite advances in-game time') }}</span></label>
        <p v-if="ritualNote" class="rest-options-error" role="alert">{{ ritualNote }}</p>
      </section>
      </div>

      <p v-if="failure" class="center-error" role="alert">{{ failure }}</p>
    </div>
    <footer>
      <button type="button" @click="handleCancel">{{ text('关闭', 'Close') }}</button>
      <button v-if="activeTab === 'profile'" type="button" class="primary" :disabled="busy || !form.character_name.trim()" @click="save">{{ busy ? text('保存中…', 'Saving…') : text('保存人物资料', 'Save profile') }}</button>
    </footer>
  </section>
</template>

<style scoped>
.professional-character-center { display: grid; grid-template-rows: auto auto minmax(0, 1fr) auto; gap: 12px; width: 100%; min-width: 0; min-height: 0; overflow: hidden; color: var(--df-text); }
.center-tabs { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; z-index: 2; padding: 6px; border-radius: 14px; background: color-mix(in srgb, var(--df-surface-1) 92%, transparent); backdrop-filter: blur(12px); }
.center-tabs.has-five-tabs { grid-template-columns: repeat(5, 1fr); }
.tab-dirty-dot { margin-left: 4px; color: var(--df-warning, #e0a34a); font-size: 10px; }
.stepper-control { display: inline-flex; align-items: center; gap: 4px; }
.stepper-control input { width: 58px; text-align: center; }
.stepper-btn { width: 32px; min-width: 32px; height: 32px; min-height: 32px; display: inline-grid; place-items: center; padding: 0; border: 1px solid var(--df-border-soft); border-radius: 8px; background: var(--df-surface-2); color: var(--df-text); font-weight: 700; cursor: pointer; }
.stepper-btn:hover:not(:disabled) { border-color: var(--df-accent); color: var(--df-accent-strong); }
.stepper-btn:disabled { opacity: .4; cursor: not-allowed; }
.center-tabs button.active { border-color: var(--df-accent); background: color-mix(in srgb, var(--df-accent) 16%, transparent); color: var(--df-accent-strong); }
.center-scroll-region { min-width: 0; min-height: 0; padding: 2px 8px 12px 2px; overflow-x: hidden; overflow-y: auto; overscroll-behavior: contain; scrollbar-gutter: stable; }
.center-panel { display: grid; gap: 16px; min-height: 320px; }
.safe-edit-note, .locked-note { padding: 14px 16px; border-left: 4px solid var(--df-interactive); border-radius: 8px; background: color-mix(in srgb, var(--df-interactive) 11%, transparent); }
.profile-panel label { display: grid; gap: 6px; min-width: 0; }.profile-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }.profile-grid .profile-wide { grid-column: 1 / -1; }
.profile-panel input, .profile-panel textarea { width: 100%; min-width: 0; box-sizing: border-box; }.profile-panel textarea { min-height: 74px; resize: vertical; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.55; }
.read-only-panel dl { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 0; }.read-only-panel dl div { padding: 12px; border: 1px solid var(--df-border-soft); border-radius: 10px; }.read-only-panel dt { color: var(--df-text-muted); }.read-only-panel dd { margin: 4px 0 0; font-weight: 700; }
.tag-list { display: flex; flex-wrap: wrap; gap: 8px; min-width: 0; }.tag-list span { max-width: 100%; padding: 5px 9px; border: 1px solid var(--df-border-soft); border-radius: 999px; overflow-wrap: anywhere; }.tag-list i { color: var(--df-text-muted); }
.magic-panel { gap: 12px; }.magic-panel h3 { margin: 4px 0 0; }
.class-resource-section .spell-slot-card strong { color: var(--df-accent-strong); }
.resource-section { display: grid; gap: 10px; padding: 14px; border: 1px solid var(--df-border-soft); border-radius: 12px; background: color-mix(in srgb, var(--df-surface-1) 92%, var(--df-accent) 4%); }.section-heading { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }.section-heading h3 { margin: 0; }.section-heading span { color: var(--df-text-muted); font-size: 12px; }.spell-slot-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 8px; }.spell-slot-card { display: grid; gap: 6px; padding: 10px; border: 1px solid var(--df-border-soft); border-radius: 9px; background: color-mix(in srgb, var(--df-control-bg) 72%, transparent); }.spell-slot-card small { color: var(--df-text-muted); }.spell-slot-card strong { font-size: 20px; }.spell-slot-card strong span { color: var(--df-text-muted); font-size: 14px; font-weight: 400; }.slot-meter { height: 4px; overflow: hidden; border-radius: 99px; background: color-mix(in srgb, var(--df-text) 12%, transparent); }.slot-meter i { display: block; height: 100%; border-radius: inherit; background: var(--df-accent); }.empty-resource { margin: 0; color: var(--df-text-muted); }
.rest-center { display: grid; gap: 10px; margin-top: 8px; padding: 13px; border: 1px solid color-mix(in srgb, var(--df-accent) 58%, var(--df-border-soft)); border-radius: 12px; background: color-mix(in srgb, var(--df-accent) 8%, transparent); }.rest-center h3, .rest-center p { margin: 0; }.rest-center p { color: var(--df-text-muted); }.rest-types { display: grid; grid-template-columns: repeat(2, minmax(0, 300px)); justify-content: start; gap: 8px; }.rest-type-option { display: grid; grid-template-columns: 16px minmax(0, 1fr); align-items: start; gap: 8px; min-height: 52px; padding: 8px 10px; box-sizing: border-box; border: 1px solid var(--df-border-soft); border-radius: 8px; cursor: pointer; transition: border-color .16s ease, background-color .16s ease; }.rest-type-option:hover { border-color: var(--df-accent); }.rest-type-option.selected { border-color: var(--df-accent); background: color-mix(in srgb, var(--df-accent) 12%, transparent); }.rest-type-option input[type="radio"] { flex: 0 0 16px; width: 16px; height: 16px; min-width: 16px; margin: 2px 0 0; accent-color: var(--df-accent); cursor: pointer; }.rest-type-option span { display: grid; gap: 1px; min-width: 0; text-align: left; }.rest-type-option b { line-height: 1.35; }.rest-type-option small { color: var(--df-text-muted); line-height: 1.35; }.party-rest-status { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; padding: 9px 10px; border: 1px solid color-mix(in srgb, var(--df-accent) 45%, transparent); border-radius: 8px; background: color-mix(in srgb, var(--df-accent) 10%, transparent); }.party-rest-status strong { flex-basis: 100%; }.party-rest-status span { color: var(--df-text-muted); font-size: 12px; }.party-rest-status span.submitted { color: var(--df-accent-strong); }.hit-dice-grid { display: flex; flex-wrap: wrap; gap: 9px; }.hit-dice-grid label { display: grid; gap: 5px; }.hit-dice-grid input { width: 92px; max-width: 100%; }.server-roll-note { font-size: 12px; }.rest-actions { display: block; padding-top: 4px; }.rest-submit { justify-self: end; }.rest-confirm { display: grid; grid-template-columns: 18px minmax(0, 1fr); align-items: start; gap: 9px; min-width: 0; }.rest-confirm input { width: 18px; height: 18px; margin: 1px 0 0; }.rest-confirm span { line-height: 1.45; }.rest-options-help { font-size: 12px; }.rest-options-error { margin: 0; padding: 8px 10px; border-radius: 8px; background: color-mix(in srgb, var(--df-danger) 16%, transparent); color: var(--df-danger-strong); font-size: 12px; }.rest-terrain, .rest-study { display: grid; gap: 7px; margin: 0; padding: 9px 10px; border: 1px solid var(--df-border-soft); border-radius: 8px; }.rest-terrain legend, .rest-study legend { padding: 0 5px; color: var(--df-text-muted); font-size: 12px; }.rest-terrain-option { display: flex; align-items: center; gap: 7px; padding: 5px 7px; border: 1px solid transparent; border-radius: 6px; cursor: pointer; }.rest-terrain-option:hover { border-color: var(--df-accent); }.rest-terrain-option.selected { border-color: var(--df-accent); background: color-mix(in srgb, var(--df-accent) 10%, transparent); }.rest-terrain-option input { accent-color: var(--df-accent); cursor: pointer; }.rest-study-row { display: grid; grid-template-columns: minmax(0, 130px) minmax(0, 1fr); align-items: center; gap: 9px; }.rest-study-row span { color: var(--df-text-muted); font-size: 12px; }.rest-study-row select { min-width: 0; width: 100%; max-width: 320px; }.rest-decision { display: grid; gap: 8px; padding: 9px 10px; border: 1px dashed color-mix(in srgb, var(--df-accent) 55%, transparent); border-radius: 8px; }.rest-decision-actions { display: flex; flex-wrap: wrap; gap: 8px; }.rest-decision-actions button { min-height: 32px; }
.center-error { margin: 12px 0 0; padding: 10px; border-radius: 8px; background: color-mix(in srgb, var(--df-danger) 16%, transparent); color: var(--df-danger-strong); }.professional-character-center footer { display: flex; flex: 0 0 auto; justify-content: flex-end; gap: 10px; margin: 0; padding: 12px 2px 2px; border-top: 1px solid var(--df-border-soft); background: var(--df-surface-1); }
.rest-preparation { display: grid; gap: 9px; padding: 10px; border: 1px solid var(--df-border-soft); border-radius: 10px; background: color-mix(in srgb, var(--df-control-bg) 72%, transparent); }.spell-pick-group { display: grid; gap: 6px; }.spell-pick-group h4 { display: flex; align-items: baseline; gap: 8px; margin: 0; font-size: 13px; }.spell-pick-group h4 small { color: var(--df-text-muted); font-weight: 400; }.spell-chip-grid { display: flex; flex-wrap: wrap; gap: 6px; }.spell-chip { padding: 5px 10px; border: 1px solid var(--df-border-soft); border-radius: 999px; background: transparent; color: var(--df-text); font-size: 12px; cursor: pointer; }.spell-chip:hover { border-color: var(--df-accent); }.spell-chip.selected { border-color: var(--df-accent); background: color-mix(in srgb, var(--df-accent) 18%, transparent); color: var(--df-accent-strong); }.spell-undo { justify-self: start; padding: 5px 10px; font-size: 12px; }
@media (max-width: 720px) { .professional-character-center { width: 100%; gap: 9px; }.center-tabs, .center-tabs.has-five-tabs { grid-template-columns: 1fr 1fr; }.center-scroll-region { padding-right: 3px; }.profile-grid, .read-only-panel dl { grid-template-columns: 1fr; }.profile-grid .profile-wide { grid-column: auto; }.rest-submit { width: 100%; }.professional-character-center footer button { min-height: 40px; } }
@media (max-width: 520px) { .rest-types { grid-template-columns: 1fr; } }
</style>
