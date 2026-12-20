<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { NIcon } from 'naive-ui'
import {
  FlashOutline,
  FootstepsOutline,
  PlayForwardOutline,
  RibbonOutline,
  ShieldOutline,
  SparklesOutline,
} from '@vicons/ionicons5'
import {
  fetchRulesetAvailableActions,
  previewRulesetCast,
  resolveRulesetDecision,
  submitRulesetIntent,
} from '@/features/rulesets/dnd2024/api'
import type {
  CharacterClassResource,
  JsonObject,
  RulesetActivatableItem,
  RulesetCombatAction,
  RulesetCombatSpell,
  RulesetCombatTarget,
  RulesetCombatWeapon,
  RulesetGameplayResponse,
  RulesetPendingDecision,
} from '@/api/types'
import { ApiError } from '@/api/client'
import { useLocale } from '@/composables/useLocale'
import { useScheduledPoll } from '@/composables/usePollScheduler'
import CombatLiveBar from '@/components/play/CombatLiveBar.vue'
import ActionDock, { type DockTab } from './hud/ActionDock.vue'
import ActionTile from './hud/ActionTile.vue'
import Battlefield from './hud/Battlefield.vue'
import UnarmedStrikeOptions from './UnarmedStrikeOptions.vue'
import ItemTargetSelect from './ItemTargetSelect.vue'
import ItemSpellSelect from './ItemSpellSelect.vue'
import CombatDecisionBanner from './CombatDecisionBanner.vue'
import CombatTreasurePanel from './CombatTreasurePanel.vue'
import MoveDock from './hud/MoveDock.vue'
import SpellPlacement from './hud/SpellPlacement.vue'
import CastOriginSelect from './hud/CastOriginSelect.vue'
import { battleDistance, buildBattleTokens, tokenAnchor, UNTURNED_AREA_SHAPES, type GridCell } from './hud/battleView'
import { useGridCombat, type PlaceableArea } from './hud/useGridCombat'
import { useTeleportCast } from './hud/useTeleportCast'
import TeleportControls from './hud/TeleportControls.vue'
import { buildCastPayload, castRangeScope, fallbackAnchorName, type CastOriginOption } from './hud/spellPayload'
import { aimDegrees } from './hud/spellAim'
import { useSpellPreview } from './hud/useSpellPreview'
import { useCapabilityDock } from './useCapabilityDock'
import { useCombatPortraits } from './useCombatPortraits'
import ConditionAdjudicator, { type AdjudicableCondition } from './hud/ConditionAdjudicator.vue'
import InitiativeBar from './hud/InitiativeBar.vue'
import type { BattlefieldLabels } from './hud/labels'
import TargetCard from './hud/TargetCard.vue'
import { useFeedback } from './hud/useFeedback'
import { combatCopy } from './combatCopy'
import { cleaveIntent, lightExtraIntent, lightRowsForTab, remainingAttacks } from './grantedAttacks'
import {
  friendlyCombatError as friendlyCombatErrorFor, intentId, itemActivationPayload,
  itemDockRef, itemReadyToStage, itemSpellFor, itemSpellKey, itemSpells, itemTargetsFor, itemTakesTarget,
  localizedTerm as localizedTermFor,
} from './combatSupport'
import EncounterPrep from './EncounterPrep.vue'
import SpellAvailability from './SpellAvailability.vue'
import { spellCopy } from './spellCopy'

const props = defineProps<{
  gameKey: string
  actorId: string
  isGm: boolean
  refreshKey?: number
}>()
const emit = defineEmits<{
  refresh: []
  navigate: [target: 'campaign']
}>()
const { locale, t } = useLocale()
const spellText = computed(() => spellCopy(locale.value))

const data = ref<RulesetGameplayResponse | null>(null)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const selectedWeaponId = ref('')
const selectedSpellRef = ref('')
const castOriginId = ref('')
const selectedSlot = ref(0)
const selectedTargetId = ref('')
// 施法目标按"目标条目"维护：单目标仍是 1 条；升环或多射线时由 projection
// 声明上限，前端只做条目编排，合法性仍由服务端判定。
const selectedSpellTargets = ref<string[]>([''])
const selectedSpellTargetCount = ref(1)
const selectedResistType = ref('')
const movementDistance = ref(5)
const declareAttackLuck = ref(false)
const declareTwoHanded = ref(false)
// 徒手打击的三个选项共用一次攻击检定：damage 是默认，擒抱/推撞命中后
// 只是让目标开始豁免，不造成伤害。
const unarmedOption = ref<'damage' | 'grapple' | 'shove'>('damage')
const shoveEffect = ref<'push' | 'prone'>('push')
// 诡诈打击选中的效果 id。代价不随选择提交：服务端按内容表定价。
const cunningEffects = ref<string[]>([])
const declareSpellLuck = ref(false)
const declareMaximize = ref(false)
const declareDeathSaveLuck = ref(false)
const staged = ref<JsonObject | null>(null)
const confirmCard = ref<HTMLElement | null>(null)
let returnFocus: HTMLElement | null = null
let loadSequence = 0

const copy = computed(() => combatCopy(locale.value))
const localizedTerm = (value: unknown): string => localizedTermFor(value, locale.value)
const friendlyCombatError = (cause: unknown): string => friendlyCombatErrorFor(cause, locale.value)

const gameplay = computed(() => data.value?.gameplay)
const combat = computed(() => gameplay.value?.combat)
// G16：GM 才能拿到这份目录（服务端只在 viewer_is_gm 时下发）；玩家侧是空数组。
const conditionCatalog = computed<AdjudicableCondition[]>(
  () => (combat.value?.condition_catalog as AdjudicableCondition[] | undefined) ?? [],
)
const adjudicationTargets = computed(() => (combat.value?.actors ?? []).map(actor => ({
  id: String(actor.actor_id),
  name: String(actor.name || actor.actor_id),
})))
const actions = computed(() => data.value?.available_actions || [])
const action = (type: string) => actions.value.find(item => item.type === type)
const currentActor = computed(() => combat.value?.actors.find(
  actor => actor.actor_id === combat.value?.current_actor_id,
))
const combatMode = computed(() => String(combat.value?.mode || ''))
const adventureActive = computed(() => String(
  gameplay.value?.campaign?.tutorial?.status || '',
) === 'active')
// 回退提示放在规则生效的地方，否则玩家只能在"我开了夹击却没优势"里打转。
const degradedRules = computed(() => (gameplay.value?.campaign?.rules_options ?? []).filter(option => option.degraded))
const attackAction = computed(() => action('attack'))
// Light 追加攻击是服务端给的一张独立动作行（`type: light_attack`）：规则决定
// 它花不花附赠动作（Nick 不花），面板只负责把它画出来并按成本分页。
const lightAttackActions = computed<RulesetCombatAction[]>(() => (
  actions.value.filter(item => item.type === 'light_attack')
))
const lightAttackRowsForDockTab = computed(
  () => lightRowsForTab(lightAttackActions.value, dockTab.value),
)
const attacksRemaining = computed(() => remainingAttacks(combat.value))

const cleaveAction = computed(() => actions.value.find(item => item.type === 'cleave'))

function stageCleave(): void {
  const action = cleaveAction.value
  const payload = action && cleaveIntent(action, selectedTargetId.value)
  if (payload) stage(payload)
}

function stageLightExtra(row: RulesetCombatAction): void {
  const payload = lightExtraIntent(row, selectedTargetId.value)
  if (payload) stage(payload)
}
// 职业特性提供的战斗能力：服务端只返回当前真实可用的 capability。载荷、
// 目标与坐标的选取都在 useCapabilityDock 里（面板本身体积已到棘轮线）。
const {
  capabilityActions,
  selectedCapabilityId,
  selectedCapability,
  capabilityTargets,
  capabilityTargetId,
  capabilityPayloadChoice,
  capabilityOrigin,
  capabilityCostLabel,
  capabilityPayloadOptions,
  capabilityPayloadLabel,
  syncCapabilityPayload,
  stageCapability,
  formAssumeAction,
  formRevertAction,
  formMode,
  formAction,
  formChoices,
  selectedFormRef,
  syncFormChoice,
  stageForm,
} = useCapabilityDock({
  actions: computed(() => actions.value.filter(item => item.type === 'class_capability')),
  currentActor,
  stage: payload => stage(payload),
})
const spellAction = computed(() => action('cast_spell'))
const spellOrigins = computed<CastOriginOption[]>(() => (spellAction.value?.origins as CastOriginOption[] | undefined) || [])
const spellActor = computed(() => combat.value?.actors?.find(actor => actor.actor_id === (spellAction.value?.actor_id || `player:${props.actorId}`)))
// 只有服务端投影出的数组才渲染：老存档 / 敌人 actor / 缺失投影一律退化为「没有
// 职业资源」，绝不能让一个不是数组的值把整块战斗面板渲染炸掉。
const currentClassResources = computed<CharacterClassResource[]>(() => {
  const rows = currentActor.value?.class_resources
  return Array.isArray(rows) ? rows.filter(row => Number(row.maximum) > 0) : []
})
// 非战斗施法（§35.3）：仅当 server available_intents 提供 exploration.cast_spell
// 时渲染入口，不永久硬编码按钮。
const explorationAction = computed(() => action('exploration.cast_spell'))
const explorationSpellRef = ref('')
const explorationSlot = ref(0)
const explorationTargetId = ref('')
const explorationSpell = computed(() => (
  (explorationAction.value?.spells || []).find(item => item.spell_ref === explorationSpellRef.value) || null
))
const explorationSlotValid = computed(() => Boolean(
  explorationSpell.value
  && explorationSpell.value.available_slot_levels.includes(explorationSlot.value)
))
const itemAction = computed(() => action('activate_item'))
const explorationItemAction = computed(() => action('exploration.activate_item'))
// D4：服务端只向 GM 投影 exploration.roll_treasure；前端只提交表引用，
// 骰值、嵌套层级与结果全部由服务端事件返回。
const treasureAction = computed(() => action('exploration.roll_treasure'))
const treasureTables = computed(() => treasureAction.value?.tables || [])
const treasureTableRef = ref('')
const treasureResult = ref('')
const selectedItemKey = ref('')
const selectedItemTargetId = ref('')
const selectedItemSpellRef = ref('')
const explorationItemKey = ref('')
const explorationItemTargetId = ref('')  // 与法术的 explorationTargetId 是两件事
const itemChoices = computed(() => {
  if (dockTab.value !== 'action' && dockTab.value !== 'bonus') return []
  return (itemAction.value?.items || []).filter(item => (
    dockTab.value === 'bonus' ? item.cost === 'bonus_action' : item.cost === 'action'
  ))
})
const selectedItem = computed(() => (itemAction.value?.items || []).find(
  item => itemDockRef(item) === selectedItemKey.value,
))
const explorationItem = computed(() => (explorationItemAction.value?.items || []).find(
  item => itemDockRef(item) === explorationItemKey.value,
))
const moveAction = computed(() => action('move'))
const pendingDecision = computed(() => (
  action('decision.resolve')?.decisions?.[0]
  || combat.value?.pending_decisions?.find(item => item.assigned_to === props.actorId)
))
const selectedWeapon = computed(() => attackAction.value?.weapons?.find(
  item => (item.weapon_ref || item.id) === selectedWeaponId.value,
))
// 诡诈打击：服务端给出"这一级解锁哪些效果、每项几颗骰、一击最多几项、
// 池里有多少颗"，面板只负责选择与预算提示。偷袭是否成立、目标体型、
// 制毒工具这些前提仍由服务端判定——这里挡住的只是明显超额的组合。
const cunningMenu = computed(() => attackAction.value?.cunning_strike)
const cunningSpent = computed(() => cunningEffects.value.reduce(
  (total, effect) => total + Number(cunningMenu.value?.costs?.[effect] ?? 0), 0,
))
const cunningTooMany = computed(
  () => cunningEffects.value.length > Number(cunningMenu.value?.count ?? 1),
)
const cunningOverBudget = computed(
  () => cunningSpent.value > Number(cunningMenu.value?.dice ?? 0),
)
const cunningValid = computed(() => !cunningTooMany.value && !cunningOverBudget.value)
// 效果名优先用服务端随投影下发的名字（bundle 自己的 locale 表），前端文案
// 只做兜底：两处都能显示，但只有一处是"权威"，改名时不会两边不一致。
function cunningEffectName(effect: string): string {
  const fromServer = cunningMenu.value?.names?.[effect]
  if (fromServer) return fromServer
  const names = copy.value.cunningStrikeEffects as Record<string, string>
  return names[effect] || effect
}
const attackDistance = computed(() => distanceTo(selectedTargetId.value))
const selectedWeaponRange = computed(() => selectedWeapon.value
  ? weaponRangeState(selectedWeapon.value, selectedTargetId.value)
  : null)
const hasUsableWeapon = computed(() => (attackAction.value?.weapons || []).some(
  weapon => weaponRangeState(weapon, selectedTargetId.value).usable,
))
const selectedSpell = computed(() => spellAction.value?.spells?.find(
  item => item.spell_ref === selectedSpellRef.value,
))
// 前端只按 projection 计算"可选择条目上限"（升环加目标/射线条数），
// 不计算伤害、临时 HP 或任何结算结果。
const spellTargetLimit = computed(() => {
  const spell = selectedSpell.value
  const base = Math.max(1, Number(spell?.target_count ?? 1))
  const upcast = Math.max(0, Number(spell?.upcast_target_count ?? 0))
  const slot = Number(selectedSlot.value)
  const level = Number(spell?.level ?? 0)
  return base + upcast * Math.max(0, slot - level)
})
// 区域法术能不能自己选落点：服务端用 `area_aim` 说这一次点棋盘是"选落点"还是
// "选朝向"。会转的形状（锥 / 线 / 贴面立方）源点在施法者身上，点棋盘给的是角度；
// 不转的形状要求源点居中，且必须是几何认识的形状（锥线不在那张表里）。
const gridSpellPlaceable = computed<PlaceableArea | null>(() => {
  const spell = selectedSpell.value
  if (!spell || spell.mode !== 'area') return null
  const aim = spell.area_aim ?? 'point'
  const shape = String(spell.shape || '')
  if (aim !== 'angle' && (spell.origin_mode ?? 'center') !== 'center') return null
  if (aim !== 'angle' && !UNTURNED_AREA_SHAPES.has(shape)) return null
  return { ...spell,
    shape, size_ft: Number(spell.size_ft || 0), length_ft: Number(spell.length_ft || 0),
    width_ft: Number(spell.width_ft || 0), origin_mode: spell.origin_mode, area_aim: aim,
    range_scope: castRangeScope(spell, castOriginId.value),
  }
})
const latestEvents = computed(() => {
  const batches = data.value?.result?.resolved_event_batches
  if (Array.isArray(batches)) {
    return batches.flatMap(batch => (
      Array.isArray(batch.events) ? batch.events as JsonObject[] : []
    )).filter(event => event.type !== 'intent.submitted')
  }
  const batch = data.value?.result?.event_batch
  return Array.isArray(batch?.events) ? batch.events as JsonObject[] : []
})
const waitingText = computed(() => {
  const current = String(combat.value?.current_actor_id || '')
  if (!current) return copy.value.waiting
  if (current.startsWith('enemy:')) return copy.value.enemyActing
  if (current.startsWith('companion:')) {
    // §35.1：队友回合显示"米拉正在行动…"，而不是"等待队友点击"。
    return `${targetName(current)}（AI 队友）正在行动…`
  }
  if (current === `player:${props.actorId}`) return copy.value.waitingForAction
  return `${copy.value.waitingForTeammate}：${targetName(current)}`
})
const selectedDestination = computed(() => (
  currentActor.value ? Number(currentActor.value.position || 0) + Number(movementDistance.value || 0) : null
))
const currentTurnLabel = computed(() => {
  const actorId = String(combat.value?.current_actor_id || '')
  if (actorId === `player:${props.actorId}`) return copy.value.yourTurn
  if (actorId.startsWith('enemy:')) return copy.value.enemyTurn
  if (actorId.startsWith('companion:')) return copy.value.companionTurn
  return copy.value.partyTurn
})
const stagedSummary = computed(() => {
  const payload = staged.value
  if (!payload) return ''
  const type = String(payload.type || '')
  const target = targetName(String(payload.target_id || ''))
  if (type === 'attack') {
    const ref = String(payload.weapon_ref || payload.attack_id || '')
    const weapon = attackAction.value?.weapons?.find(item => (item.weapon_ref || item.id) === ref)
    return `${copy.value.attack} · ${weapon?.name || weapon?.id || ref} → ${target}`
  }
  if (type === 'cast_spell') return `${copy.value.cast} · ${selectedSpell.value?.name || payload.spell_ref} → ${target}`
  if (type === 'activate_item' || type === 'exploration.activate_item') {
    const item = (itemAction.value?.items || explorationItemAction.value?.items || []).find(
      entry => itemDockRef(entry) === String(payload.item_ref || ''),
    )
    const aimed = payload.target_id ? ` → ${target}` : ''
    return `${copy.value.activateItem} · ${item?.name || payload.item_ref}${aimed}`
  }
  if (type === 'move') return grid.moveSummary(payload) || `${copy.value.move} · ${Number(payload.distance || 0)} ${copy.value.feet}`
  if (type === 'class_capability') {
    const capability = capabilityActions.value.find(
      item => item.capability_id === payload.capability_id,
    )
    const label = capability?.label || String(payload.capability_id || '')
    const cost = capability ? capabilityCostLabel(capability) : ''
    const aimed = capability?.requires_target ? ` → ${target}` : ''
    return [label, cost].filter(Boolean).join(' · ') + aimed
  }
  return localizedTerm(type)
})

function canReachPosition(position: number): boolean {
  if (!moveAction.value || !currentActor.value) return false
  const distance = position - Number(currentActor.value.position || 0)
  return distance !== 0 && Math.abs(distance) <= Number(moveAction.value.movement_remaining || 0)
}

function chooseTrackPosition(position: number): void {
  if (!canReachPosition(position) || !currentActor.value) return
  movementDistance.value = position - Number(currentActor.value.position || 0)
  selectDockTab('move')
}

const { portraitForActor, loadCombatPortraits, reset: resetCombatPortraits } = useCombatPortraits(
  computed(() => props.gameKey),
)

const battleTokens = computed(() => buildBattleTokens(
  combat.value?.actors || [],
  String(combat.value?.current_actor_id || ''),
  props.actorId,
  portraitForActor,
))
const battlefieldLabels = computed<BattlefieldLabels>(() => ({
  hp: copy.value.hp,
  feet: copy.value.feet,
  position: copy.value.position,
  condition: localizedTerm,
  selectTarget: name => `${copy.value.target}: ${name}`,
}))
const { floaters, play: playFeedback, clear: clearFeedback } = useFeedback(() => ({
  miss: copy.value.feedbackMiss,
  hit: copy.value.feedbackHit,
  saveOk: copy.value.saveOk,
  saveFail: copy.value.saveFail,
  blocked: copy.value.healBlocked,
  condition: localizedTerm,
}))

type DockMode = '' | 'attack' | 'form' | 'spell' | 'item' | 'capability' | 'explore' | 'explore_item' | 'move'
const dockTab = ref<'action' | 'bonus' | 'move' | 'reaction'>('action')
const dockMode = ref<DockMode>('')
const inspectedId = ref('')

const castingKey = (spell: RulesetCombatSpell) => String(spell.casting_time || '').trim().toLowerCase().replace(/[\s-]+/g, '_')
const isBonusSpell = (spell: RulesetCombatSpell) => castingKey(spell) === 'bonus_action'
const isReactionSpell = (spell: RulesetCombatSpell) => castingKey(spell) === 'reaction'
// Spells split by the turn resource they spend; reaction spells are answered
// through the server's decision prompt instead of being picked here.
const spellChoices = computed(() => (spellAction.value?.spells || []).filter(spell => (
  !isReactionSpell(spell) && (dockTab.value === 'bonus' ? isBonusSpell(spell) : !isBonusSpell(spell))
)))
const showSpellTile = computed(() => {
  if (dockTab.value === 'bonus') return spellChoices.value.length > 0
  if (dockTab.value !== 'action') return false
  return spellChoices.value.length > 0 || Boolean(spellActor.value?.spells?.length)
})
const showItemTile = computed(() => itemChoices.value.length > 0)
const visibleTileCount = computed(() => {
  if (dockTab.value === 'move') return moveAction.value ? 1 : 0
  if (dockTab.value === 'reaction') return 0
  const spell = showSpellTile.value ? 1 : 0
  const item = showItemTile.value ? 1 : 0
  if (dockTab.value === 'bonus') return spell + item + (formAction.value ? 1 : 0)
  return spell + item + (attackAction.value ? 1 : 0) + (explorationAction.value ? 1 : 0)
    + (explorationItemAction.value ? 1 : 0) + simpleActions.value.length
    + (capabilityActions.value.length || currentClassResources.value.length ? 1 : 0)
})
const simpleActions = computed(() => (['dash', 'dodge', 'disengage', 'hide', 'death_save'] as const).filter(type => action(type)))
const simpleLabel = (type: string) => ({
  dash: copy.value.dash, dodge: copy.value.dodge, disengage: copy.value.disengage, hide: copy.value.hide,
  death_save: copy.value.deathSave,
}[type] || type)
const battleTokenIds = computed(() => battleTokens.value.map(token => token.id))
const targetCardLabels = computed(() => ({
  hp: copy.value.hp, ac: copy.value.ac, distance: copy.value.distance, feet: copy.value.feet,
  status: copy.value.status, none: copy.value.none, sideAlly: copy.value.sideAlly,
  sideEnemy: copy.value.sideEnemy, empty: copy.value.pickTarget, listSeparator: t('listSeparator'),
  condition: localizedTerm,
}))
// The unit the open action would be sent at; empty while no aimed action is open.
const aimedTargetId = computed(() => {
  switch (dockMode.value) {
    case 'attack': return selectedTargetId.value
    case 'spell': return selectedSpellTargets.value[0] || ''
    case 'capability': return selectedCapability.value?.requires_target ? capabilityTargetId.value : ''
    case 'item': return itemTakesTarget(selectedItem.value) ? selectedItemTargetId.value : ''
    case 'explore': return explorationTargetId.value
    case 'explore_item': return itemTakesTarget(explorationItem.value) ? explorationItemTargetId.value : ''
    default: return ''
  }
})
// The battlefield marks what will actually be hit; the side card shows whatever
// the player clicked last, which may be a unit the open action cannot reach.
const focusId = computed(() => aimedTargetId.value || inspectedId.value)
const cardToken = computed(() => (
  battleTokens.value.find(token => token.id === (inspectedId.value || focusId.value)) || null
))
const currentToken = computed(() => battleTokens.value.find(token => token.isCurrent) || null)
const cardDistance = computed(() => (
  currentToken.value && cardToken.value ? battleDistance(currentToken.value.coord, cardToken.value.coord, grid.cellSize) : null
))
const initiativeTokens = computed(() => (combat.value?.initiative || [])
  .map(id => battleTokens.value.find(token => token.id === id))
  .filter((token): token is NonNullable<typeof token> => Boolean(token)))
const ownToken = computed(() => battleTokens.value.find(token => token.isOwn) || currentToken.value)
// `combat.economy` belongs to whoever is acting, so the dock only opens on the
// viewer's own turn; everyone else keeps the read-only waiting state.
const isOwnTurn = computed(() => combat.value?.current_actor_id === `player:${props.actorId}`)
const hasTurnActions = computed(() => actions.value.some(
  entry => entry.actor_id === combat.value?.current_actor_id,
))
const dockTabs = computed<DockTab[]>(() => {
  const economy = combat.value?.economy || {}
  const movement = Number(economy.movement ?? 0)
  // Reactions are tracked per actor, not in the turn economy.
  const reaction = Number(combat.value?.reactions?.[`player:${props.actorId}`] ?? 0) > 0
  const spent = copy.value.spent
  return [
    { id: 'action', label: copy.value.tabAction, available: Boolean(economy.action), note: economy.action ? '' : spent },
    { id: 'bonus', label: copy.value.tabBonus, available: Boolean(economy.bonus_action), note: economy.bonus_action ? '' : spent },
    { id: 'move', label: copy.value.tabMove, available: movement > 0, note: `${movement} ${copy.value.feet}` },
    { id: 'reaction', label: copy.value.tabReaction, available: reaction, note: reaction ? '' : spent },
  ]
})
const dockTargetToken = computed(() => battleTokens.value.find(token => token.id === aimedTargetId.value) || null)
const dockTargetDistance = computed(() => (
  currentToken.value && dockTargetToken.value ? battleDistance(currentToken.value.coord, dockTargetToken.value.coord, grid.cellSize) : null
))

const grid = useGridCombat({
  combat, moveAction, tokens: battleTokens, currentToken, isOwnTurn, selectDockTab, stage, copy,
  placeable: gridSpellPlaceable,
  originToken: computed(() => battleTokens.value.find(token => token.id === castOriginId.value) || null),
  t: (key, params) => t(key as never, params as never),
})
const teleport = useTeleportCast({ spell: selectedSpell, originActorId: castOriginId, grid: computed(() => grid.isGrid), rangeBase: computed(() => Number(selectedSpell.value?.range_base ?? selectedSpell.value?.range ?? 0)) })

// 区域法术有落点之后还要不要点名？`chosen_subject`（睡眠术的 "of your choice"）
// 要；火球不要，点名反而会把球锚到那个人脚下。没有落点时才回落到旧写法
// （G4-4：以第一个被选者所在格为锚点）。会转的区域（S0-GEO5）要的是朝向：棋盘上
// 点一格就够了，一维战场仍要点一个生物当准星（那里没有格可点）。
const spellNeedsTargets = computed(() => {
  const spell = selectedSpell.value
  if (!spell) return false
  if (spell.mode !== 'area') return true
  if (spell.chosen_subject) return true
  if (spell.area_aim === 'angle') return !grid.isGrid
  return !grid.originPoint
})
/**
 * 朝向（S0-GEO5）：会转的区域要一个角度。两种给法归一到这里——棋盘上点一格
 * （可以朝空地，这是唯一不受生物位置限制的瞄法），或点一个生物（贴面立方一直
 * 这么用）。一维战场没有坐标、规则也不要角度，返回 0 让载荷保持一种形状。
 * `null` = 这次瞄准给不出角度，调用方不得提交也不得预览。
 */
const spellAimDegrees = computed<number | null>(() => {
  if (selectedSpell.value?.area_aim !== 'angle') return null
  const aimId = selectedSpellTargets.value.find(Boolean) || ''
  const aimed = battleTokens.value.find(token => token.id === aimId) || null
  const degrees = aimDegrees(grid.aimFrom, grid.originPoint ?? tokenAnchor(aimed))
  if (degrees !== null) return degrees
  // 没有坐标可量（一维战场）：区域按距离判覆盖，规则不要朝向。给 0 让载荷保持
  // 一种形状；已经有施法者坐标却量不出角度，说明这次瞄准不成立，返回 null。
  return grid.aimFrom === null ? 0 : null
})
const spellTargetsValid = computed(() => {
  const spell = selectedSpell.value
  if (!spell) return false
  const ids = selectedSpellTargets.value.filter(Boolean)
  if (ids.length > spellTargetLimit.value) return false
  if (!spell.repeat_targets && new Set(ids).size !== ids.length) return false
  if (spellNeedsTargets.value && !ids.length) return false
  if (spell.area_aim === 'angle' && spell.chosen_subject) return false
  if (spell.area_aim === 'angle' && spellAimDegrees.value === null) return false
  if (spell.resist_choice?.length && !selectedResistType.value) return false
  if (spell.mode === 'teleport' && !teleport.valid) return false
  return true
})

function togglePlacement(): void {
  if (grid.placingOrigin) grid.clearPlacement()
  else grid.beginPlacement()
}

// 这张卡"如果现在提交，会发出去的那个意图"。落点、目标、升环、法术任一变化都会
// 重算，预览与提交因此永远是同一个载荷；不是可提交的施法时是 null。
const spellCastPayload = computed<JsonObject | null>(() => {
  const spell = selectedSpell.value
  const action = spellAction.value
  if (dockMode.value !== 'spell' || !spell || !action || !spellTargetsValid.value) return null
  const ids = selectedSpellTargets.value.filter(Boolean)
  return buildCastPayload({
    actorId: String(action.actor_id || ''),
    spell,
    slotLevel: selectedSlot.value,
    targets: ids,
    origin: grid.originPoint,
    degrees: spellAimDegrees.value,
    resistType: selectedResistType.value,
    teleportDistance: teleport.distance, grid: grid.isGrid,
    teleportCell: teleport.usableCell, teleportPassengers: teleport.usablePassengers,
    spendLuck: declareSpellLuck.value,
    overchannel: declareMaximize.value,
    originActorId: castOriginId.value,
  })
})

// 步 3：选完落点后问一次"会罩住谁"。名单由服务端从它自己的批次里读，面板只高亮。
// 步 4：没有落点时回落把区域放在第一个被选者身上，那同样是一次可发的施放，所以
// "有落点，或能选落点且点了目标"就问；两者都没有等于"球在自己脚下"，那是另一件事。
const spellPreview = useSpellPreview({
  gameKey: computed(() => props.gameKey),
  payload: computed(() => ((selectedSpell.value?.mode === 'teleport' || grid.originPoint || (grid.canPlace && selectedSpellTargets.value.some(Boolean))) ? spellCastPayload.value : null)),
  version: computed(() => Number(gameplay.value?.state_version || 0)),
  enabled: computed(() => !busy.value),
  send: (gameKey, intent) => previewRulesetCast(gameKey, intent),
  describeError: cause => friendlyCombatError(cause),
})
const previewNames = computed(() => spellPreview.affected.map(id => targetName(id)))

// 换法术就是换一个形状，旧落点不再代表这次施法；离开卡面同理——移动与落点
// 共用同一格，不能带着一个已经看不见的落点回去施法（§6 的同一条理由）。
watch(selectedSpellRef, () => { grid.clearPlacement(); castOriginId.value = ''; teleport.reset() })
watch(dockMode, mode => { if (mode !== 'spell') { grid.clearPlacement(); castOriginId.value = ''; teleport.reset() } })
watch([() => Boolean(selectedSpell.value), () => grid.isGrid], () => teleport.reset()); watch(castOriginId, () => { grid.clearPlacement(); teleport.clearCell() })
const dockCost = computed(() => {
  if (dockMode.value === 'attack') return copy.value.action
  if (dockMode.value === 'form') return copy.value.bonus
  if (dockMode.value === 'spell' || dockMode.value === 'explore') {
    const spell = dockMode.value === 'spell' ? selectedSpell.value : explorationSpell.value
    if (!spell) return ''
    return localizedTerm(spell.casting_time)
  }
  if (dockMode.value === 'capability') return selectedCapability.value ? capabilityCostLabel(selectedCapability.value) : ''
  if (dockMode.value === 'item') {
    if (!selectedItem.value) return ''
    return selectedItem.value.cost === 'bonus_action' ? copy.value.bonus : copy.value.action
  }
  if (dockMode.value === 'explore_item') return ''
  if (dockMode.value === 'move') return grid.isGrid ? grid.dockCost : `${Math.abs(Number(movementDistance.value || 0))} ${copy.value.feet}`
  return ''
})
const dockNeedsTarget = computed(() => dockMode.value === 'attack'
  || (dockMode.value === 'spell' && spellChoices.value.length > 0 && spellNeedsTargets.value)
  || (dockMode.value === 'capability' && Boolean(selectedCapability.value?.requires_target))
  || (dockMode.value === 'item' && itemTakesTarget(selectedItem.value)))
const canStageDock = computed(() => {
  if (busy.value) return false
  switch (dockMode.value) {
    case 'attack': return Boolean(selectedWeapon.value && selectedTargetId.value && selectedWeaponRange.value?.usable)
    case 'form': return Boolean(
      formAction.value
      && (formAction.value.payload?.kind !== 'form' || selectedFormRef.value),
    )
    // Only a spell listed under the open tab may be sent from it.
    case 'spell': return Boolean(spellTargetsValid.value
      && spellChoices.value.some(item => item.spell_ref === selectedSpellRef.value))
    case 'capability': return Boolean(selectedCapability.value
      && (!selectedCapability.value.requires_target || capabilityTargetId.value)
      && (!selectedCapability.value.payload || capabilityPayloadChoice.value !== ''))
    case 'item': return itemReadyToStage(selectedItem.value, selectedItemTargetId.value, selectedItemSpellRef.value)
    case 'explore': return Boolean(explorationSpellRef.value && explorationSlotValid.value)
    case 'explore_item': return itemReadyToStage(explorationItem.value, explorationItemTargetId.value, null)
    case 'move': return grid.isGrid ? Boolean(grid.selectedCell) : Boolean(movementDistance.value)
    default: return false
  }
})

function openDockMode(mode: DockMode, keepOpen = false): void {
  dockMode.value = !keepOpen && dockMode.value === mode ? '' : mode
  if (dockMode.value === 'spell') {
    const choices = spellChoices.value
    if (choices.length && !choices.some(item => item.spell_ref === selectedSpellRef.value)) {
      selectedSpellRef.value = choices[0]!.spell_ref
    }
  }
  if (dockMode.value === 'form') syncFormChoice()
  if (dockMode.value === 'capability' && !selectedCapability.value) {
    selectedCapabilityId.value = capabilityActions.value[0]?.capability_id || ''
  }
  if (dockMode.value === 'capability') syncCapabilityPayload()
  if (dockMode.value === 'explore' && !explorationSpellRef.value) {
    explorationSpellRef.value = explorationAction.value?.spells?.[0]?.spell_ref || ''
  }
  if (dockMode.value === 'item' && !itemChoices.value.some(
    item => itemDockRef(item) === selectedItemKey.value,
  )) {
    selectedItemKey.value = itemDockRef(itemChoices.value[0])
  }
  if (dockMode.value === 'explore_item' && !explorationItem.value) {
    explorationItemKey.value = itemDockRef(explorationItemAction.value?.items?.[0])
  }
}

function stageDock(): void {
  if (!canStageDock.value) return
  if (dockMode.value === 'attack') stageAttack()
  else if (dockMode.value === 'form') stageForm()
  else if (dockMode.value === 'spell') stageSpell()
  else if (dockMode.value === 'item') stageItemAction('activate_item', itemAction.value,
    selectedItem.value, selectedItemTargetId.value,
    itemSpellFor(selectedItem.value, selectedItemSpellRef.value))
  else if (dockMode.value === 'capability' && selectedCapability.value) stageCapability(selectedCapability.value)
  else if (dockMode.value === 'explore') stageExplorationSpell()
  else if (dockMode.value === 'explore_item') stageItemAction('exploration.activate_item',
    explorationItemAction.value, explorationItem.value, explorationItemTargetId.value)
  else if (dockMode.value === 'move') stageMove()
}

function selectDockTab(tab: string): void {
  dockTab.value = tab as typeof dockTab.value
  dockMode.value = tab === 'move' && moveAction.value ? 'move' : ''
}

// Clicking a unit aims every action that can legally reach it, so the choice
// carries over when the player switches between attack, spell and ability.
function pickBattleTarget(actorId: string): void {
  inspectedId.value = actorId
  if (attackAction.value?.targets?.some(item => item.actor_id === actorId)) selectedTargetId.value = actorId
  if (targetsFor(selectedSpell.value).some(item => item.actor_id === actorId)) {
    const targets = selectedSpellTargets.value.slice()
    if (!targets.includes(actorId)) {
      const empty = targets.findIndex(id => !id)
      targets[empty < 0 ? 0 : empty] = actorId
      selectedSpellTargets.value = targets
    }
  }
  if (capabilityTargets.value.some(item => item.actor_id === actorId)) capabilityTargetId.value = actorId
  if (itemAction.value?.targets?.some(item => item.actor_id === actorId)) selectedItemTargetId.value = actorId
  if (explorationAction.value?.targets?.some(item => item.actor_id === actorId)) explorationTargetId.value = actorId
}

function targetName(actorId: string): string {
  return combat.value?.actors.find(actor => actor.actor_id === actorId)?.name || actorId || copy.value.none
}

function distanceTo(targetId: string): number {
  if (!currentActor.value || !targetId) return 0
  const target = combat.value?.actors.find(actor => actor.actor_id === targetId)
    || attackAction.value?.targets?.find(actor => actor.actor_id === targetId)
  return Math.abs(Number(currentActor.value.position || 0) - Number(target?.position || 0))
}

function weaponRangeState(weapon: RulesetCombatWeapon, targetId: string) {
  const distance = distanceTo(targetId)
  const normal = Number(weapon.thrown_range ?? weapon.range ?? 5)
  const maximum = Number(weapon.long_range ?? normal)
  return {
    distance,
    normal,
    maximum,
    usable: distance <= maximum,
    disadvantage: distance > normal && distance <= maximum,
  }
}

function weaponRangeLabel(weapon: RulesetCombatWeapon): string {
  const state = weaponRangeState(weapon, selectedTargetId.value)
  const status = !state.usable ? copy.value.tooFar : state.disadvantage ? copy.value.longRange : copy.value.inRange
  const limit = state.disadvantage ? state.maximum : state.normal
  return `${status}（${state.distance}/${limit} ${copy.value.feet}）`
}

function chooseUsableWeapon(): void {
  const weapons = attackAction.value?.weapons || []
  if (!weapons.length || !selectedTargetId.value) {
    selectedWeaponId.value = weapons[0]?.weapon_ref || weapons[0]?.id || ''
    return
  }
  const current = weapons.find(item => (item.weapon_ref || item.id) === selectedWeaponId.value)
  if (current && weaponRangeState(current, selectedTargetId.value).usable) return
  const best = [...weapons].sort((left, right) => {
    const leftState = weaponRangeState(left, selectedTargetId.value)
    const rightState = weaponRangeState(right, selectedTargetId.value)
    const score = (state: ReturnType<typeof weaponRangeState>) => !state.usable ? 2 : state.disadvantage ? 1 : 0
    return score(leftState) - score(rightState)
  })[0]
  selectedWeaponId.value = best?.weapon_ref || best?.id || ''
}

function targetsFor(spell?: RulesetCombatSpell): RulesetCombatTarget[] {
  const targets = spellAction.value?.targets || attackAction.value?.targets || []
  if (!spell || !currentActor.value) return targets
  if (spell.target_scope === 'self') {
    return targets.filter(target => target.actor_id === currentActor.value?.actor_id)
  }
  const allied = (target: RulesetCombatTarget): boolean => (
    target.side ? target.side === 'party' : target.kind === currentActor.value?.kind
  )
  if (spell.mode === 'revive') {
    // 死亡状态由服务端投影；只有明确 is_dead 的 player 盟友才可复活，
    // 0 HP 仍在死亡豁免中的角色不算 dead。服务端 Revivify 只接受 player，
    // 因此死亡 companion 不能作为合法候选出现。
    return targets.filter(target => allied(target) && target.kind === 'player' && target.is_dead === true)
  }
  if (spell.target_side === 'ally') return targets.filter(allied)
  if (spell.target_side === 'enemy') return targets.filter(target => !allied(target))
  if (spell.target_side === 'any') return targets
  // 旧服务端没有 target_side：保持原有 mode 语义作为兼容边界。
  const beneficial = spell.mode === 'healing' || spell.mode === 'buff' || spell.mode === 'stabilize'
  return targets.filter(target => beneficial ? allied(target) : !allied(target))
}

function onBoardPick(cell: GridCell, atIntersection: boolean): void { if (!teleport.pick(cell)) grid.chooseOrigin(cell, atIntersection) }

function spellTargetOptions(): string[] {
  return targetsFor(selectedSpell.value).map(target => target.actor_id)
}

function resizeSpellTargets(count: number): void {
  const next = Math.max(1, Math.min(Number(count) || 1, spellTargetLimit.value))
  const current = selectedSpellTargets.value.slice(0, next)
  const options = spellTargetOptions()
  while (current.length < next) {
    const distinct = options.find(id => !current.includes(id))
    current.push(distinct ?? options[0] ?? '')
  }
  selectedSpellTargets.value = current
  selectedSpellTargetCount.value = next
}

function syncSpellTargets(): void {
  const spell = selectedSpell.value
  selectedSpellTargetCount.value = 1
  selectedSpellTargets.value = [targetsFor(spell)[0]?.actor_id || '']
  selectedResistType.value = spell?.resist_choice?.[0] || ''
}

// A refresh (the 30 s poll, a teammate's turn) must not throw away what the
// player already picked: every choice survives while it is still legal.
function resetSelections(): void {
  const keepOrFirst = (current: string, legal: RulesetCombatTarget[]) => (
    legal.some(item => item.actor_id === current) ? current : legal[0]?.actor_id || ''
  )
  const keepSlot = (current: number, levels: number[] | undefined) => (
    levels?.includes(current) ? current : levels?.[0] ?? 0
  )

  const exploring = explorationAction.value?.spells?.find(item => item.spell_ref === explorationSpellRef.value)
  explorationSpellRef.value = exploring?.spell_ref || ''
  explorationSlot.value = exploring ? keepSlot(explorationSlot.value, exploring.available_slot_levels) : 0
  if (!explorationAction.value?.targets?.some(item => item.actor_id === explorationTargetId.value)) {
    explorationTargetId.value = ''
  }

  const spells = spellAction.value?.spells || []
  const spell = spells.find(item => item.spell_ref === selectedSpellRef.value) || spellChoices.value[0] || spells[0]
  selectedSpellRef.value = spell?.spell_ref || ''
  selectedSlot.value = keepSlot(selectedSlot.value, spell?.available_slot_levels)
  // 刷新时保留仍然合法的施法目标；目标数量与上限由投影重新收敛。
  const legalSpellTargets = targetsFor(spell)
  const keptSpellTargets = selectedSpellTargets.value.filter(id => (
    id && legalSpellTargets.some(item => item.actor_id === id)
  ))
  const targetCount = Math.max(1, Math.min(keptSpellTargets.length || 1, spellTargetLimit.value))
  const nextSpellTargets = keptSpellTargets.slice(0, targetCount)
  while (nextSpellTargets.length < targetCount) {
    const distinct = legalSpellTargets.find(item => !nextSpellTargets.includes(item.actor_id))
    nextSpellTargets.push(distinct?.actor_id || legalSpellTargets[0]?.actor_id || '')
  }
  selectedSpellTargets.value = nextSpellTargets
  selectedSpellTargetCount.value = targetCount
  if (spell?.resist_choice?.length) {
    if (!spell.resist_choice.includes(selectedResistType.value)) {
      selectedResistType.value = spell.resist_choice[0] || ''
    }
  } else {
    selectedResistType.value = ''
  }
  selectedTargetId.value = keepOrFirst(selectedTargetId.value, attackAction.value?.targets || [])
  capabilityTargetId.value = keepOrFirst(capabilityTargetId.value, capabilityTargets.value)
  selectedItemTargetId.value = keepOrFirst(
    selectedItemTargetId.value, itemAction.value?.targets || [],
  )
  explorationItemTargetId.value = keepOrFirst(
    explorationItemTargetId.value, explorationItemAction.value?.targets || [],
  )
  if (!itemChoices.value.some(item => itemDockRef(item) === selectedItemKey.value)) {
    selectedItemKey.value = itemDockRef(itemChoices.value[0])
  }
  if (!itemSpellFor(selectedItem.value, selectedItemSpellRef.value)) {
    selectedItemSpellRef.value = itemSpells(selectedItem.value).map(itemSpellKey)[0] || ''
  }
  if (!explorationItemAction.value?.items?.some(
    item => itemDockRef(item) === explorationItemKey.value,
  )) {
    explorationItemKey.value = itemDockRef(explorationItemAction.value?.items?.[0])
  }
  syncFormChoice()
  // 恢复原形入口消失后（已经变回来了），下次打开卡片从「变形」开始。
  if (!formRevertAction.value) formMode.value = 'assume'
  if (!treasureTables.value.some(
    table => table.table_ref === treasureTableRef.value,
  )) {
    treasureTableRef.value = treasureTables.value[0]?.table_ref || ''
  }
  chooseUsableWeapon()
  if (!currentActor.value || !canReachPosition(Number(currentActor.value.position || 0) + Number(movementDistance.value || 0))) {
    movementDistance.value = Math.min(5, Number(moveAction.value?.movement_remaining || 5))
  }
  if (!capabilityActions.value.some(item => item.capability_id === selectedCapabilityId.value)) {
    selectedCapabilityId.value = capabilityActions.value[0]?.capability_id || ''
  }
  declareAttackLuck.value = false
  declareTwoHanded.value = false
  cunningEffects.value = []
  declareSpellLuck.value = false
  declareMaximize.value = false
  declareDeathSaveLuck.value = false
}

// Back to a clean dock once an intent lands or the turn passes on.
function resetDock(): void {
  dockTab.value = 'action'
  dockMode.value = ''
  inspectedId.value = ''
}
// The first load is not a turn change, so it must not undo a decision prompt.
watch(
  () => (combat.value ? `${combat.value.round}:${combat.value.current_actor_id}` : ''),
  (_next, previous) => { if (previous) resetDock() },
)

function clearGameScopedState(): void {
  clearFeedback()
  resetCombatPortraits()
  data.value = null
  busy.value = false
  error.value = ''
  notice.value = ''
  selectedWeaponId.value = ''
  selectedSpellRef.value = ''
  selectedItemKey.value = ''
  selectedItemTargetId.value = ''
  explorationItemTargetId.value = ''
  selectedFormRef.value = ''
  formMode.value = 'assume'
  explorationItemKey.value = ''
  treasureTableRef.value = ''
  treasureResult.value = ''
  selectedSlot.value = 0
  selectedTargetId.value = ''
  selectedSpellTargets.value = ['']
  selectedSpellTargetCount.value = 1
  selectedResistType.value = ''
  teleport.reset()
  movementDistance.value = 5
  declareAttackLuck.value = false
  declareTwoHanded.value = false
  cunningEffects.value = []
  declareSpellLuck.value = false
  declareMaximize.value = false
  declareDeathSaveLuck.value = false
  staged.value = null
  returnFocus = null
}

async function load(silent = false, rejection?: string): Promise<void> {
  const gameKey = props.gameKey
  if (!gameKey || (busy.value && silent && rejection === undefined)) return
  const sequence = ++loadSequence
  if (rejection !== undefined) error.value = rejection
  if (!silent) busy.value = true
  try {
    const response = await fetchRulesetAvailableActions(gameKey)
    if (sequence !== loadSequence || props.gameKey !== gameKey) return
    data.value = response
    error.value = rejection ?? ''
    if (rejection !== undefined && staged.value
      && staged.value.expected_version !== response.gameplay.state_version) {
      staged.value = null
    }
    resetSelections()
  } catch (cause: unknown) {
    if (sequence !== loadSequence || props.gameKey !== gameKey) return
    if (!silent || !data.value) error.value = friendlyCombatError(cause)
  } finally {
    if (!silent && sequence === loadSequence && props.gameKey === gameKey) busy.value = false
  }
}

const QUICK_MODE_KEY = 'df.dnd2024.combatQuickMode'
const ROUTINE_INTENTS = new Set(['attack', 'move', 'end_turn', 'dash', 'dodge', 'disengage', 'help', 'hide', 'death_save'])
const zh = computed(() => locale.value.startsWith('zh'))
const quickMode = ref(false)
try { quickMode.value = window.localStorage.getItem(QUICK_MODE_KEY) === '1' } catch { /* ignore */ }
function toggleQuickMode(): void {
  quickMode.value = !quickMode.value
  try { window.localStorage.setItem(QUICK_MODE_KEY, quickMode.value ? '1' : '0') } catch { /* ignore */ }
}

function isRoutineIntent(payload: JsonObject): boolean {
  if (payload.spend_luck || payload.overchannel) return false
  if (Array.isArray(payload.attack_declarations) && payload.attack_declarations.length > 0) return false
  const type = String(payload.type || '')
  if (ROUTINE_INTENTS.has(type)) return true
  if (type === 'cast_spell') {
    return selectedSpell.value?.level === 0 && Number(payload.slot_level || 0) === 0
  }
  return false
}

function stage(payload: JsonObject): void {
  const envelope: JsonObject = {
    ...payload,
    intent_id: intentId(),
    expected_version: gameplay.value?.state_version ?? 0,
  }
  if (quickMode.value && isRoutineIntent(payload)) {
    void submit(envelope)
    return
  }
  returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  staged.value = envelope
  void nextTick(() => confirmCard.value?.focus())
}

// Resolves to true once the server accepted the intent.
async function submit(payload: JsonObject): Promise<boolean> {
  const gameKey = props.gameKey
  ++loadSequence
  busy.value = true
  try {
    const response = await submitRulesetIntent(gameKey, payload)
    if (props.gameKey !== gameKey) return false
    data.value = response
    staged.value = null
    error.value = ''
    notice.value = latestEvents.value.map(describeEvent).filter(Boolean).join(' · ')
    if (payload.type === 'exploration.roll_treasure') {
      treasureResult.value = notice.value
    }
    playFeedback(latestEvents.value)
    resetSelections()
    resetDock()
    emit('refresh')
    if (payload.type === 'combat.end') emit('navigate', 'campaign')
    return true
  } catch (cause: unknown) {
    if (props.gameKey !== gameKey) return false
    if (cause instanceof ApiError && (cause.status === 409 || cause.status === 422)) {
      staged.value = null
    }
    await load(true, friendlyCombatError(cause))
    return false
  } finally {
    if (props.gameKey === gameKey) busy.value = false
  }
}

async function confirmStaged(): Promise<void> {
  if (staged.value) await submit(staged.value)
}

function cancelStaged(): void {
  staged.value = null
  void nextTick(() => returnFocus?.focus())
}

function stageAttack(): void {
  const weapon = selectedWeapon.value
  if (!weapon || !selectedTargetId.value || !attackAction.value) return
  if (!cunningValid.value) return
  stage({
    type: 'attack', actor_id: attackAction.value.actor_id,
    target_id: selectedTargetId.value,
    ...(weapon.weapon_ref ? { weapon_ref: weapon.weapon_ref } : { attack_id: weapon.id }),
    ...(declareTwoHanded.value && weapon.damage_two_handed ? { two_handed: true } : {}),
    ...(weapon.unarmed && unarmedOption.value !== 'damage'
      ? {
          unarmed_option: unarmedOption.value,
          ...(unarmedOption.value === 'shove' ? { shove_effect: shoveEffect.value } : {}),
        }
      : {}),
    ...(declareAttackLuck.value ? { spend_luck: true } : {}),
    ...(cunningEffects.value.length
      ? {
          attack_declarations: ['cunning_strike'],
          cunning_strike_effects: [...cunningEffects.value],
        }
      : {}),
  })
}

function stageSpell(): void {
  // 预览与真正提交用同一个 builder：两处各拼一份 payload，就会出现"预览的这次
  // 施放"和"能提交的那次"不是同一个意图（S0-GEO4 步 3 的验收前提）。
  const payload = spellCastPayload.value
  if (payload) stage(payload)
}

function stageExplorationSpell(): void {
  const actionPayload = explorationAction.value
  if (!actionPayload || !explorationSpell.value || !explorationSlotValid.value) return
  stage({
    type: 'exploration.cast_spell',
    actor_id: String(actionPayload.actor_id || ''),
    spell_ref: explorationSpellRef.value,
    slot_level: explorationSlot.value,
    target_ids: explorationTargetId.value ? [explorationTargetId.value] : [],
  })
}

// Item activation only sends the canonical ref; HP, charges and consumption
// stay authoritative on the server.  `spell` is only attached when the item
// declares a list -- a potion never "chooses".
function stageItemAction(
  type: string, actionPayload: { actor_id?: string } | null | undefined,
  item: RulesetActivatableItem | null | undefined,
  targetId: string, spell: { spell: string; slot_level?: number } | null = null,
): void {
  if (!actionPayload || !item) return
  const payload = itemActivationPayload({
    type, actorId: String(actionPayload.actor_id || ''),
    itemRef: itemDockRef(item), needsTarget: itemTakesTarget(item), targetId,
    spell: spell?.spell, slotLevel: spell?.slot_level,
  })
  if (payload) stage(payload)
}

function stageMove(): void {
  if (!moveAction.value) return
  if (grid.isGrid) return grid.stageMove()
  if (!movementDistance.value) return
  stage({
    type: 'move', actor_id: moveAction.value.actor_id,
    distance: Number(movementDistance.value),
  })
}

function stageSimple(type: string): void {
  const item = action(type)
  if (!item) return
  stage({ type, actor_id: item.actor_id })
}

function stageDeathSave(): void {
  const item = action('death_save')
  if (!item) return
  stage({
    type: 'death_save', actor_id: item.actor_id,
    ...(declareDeathSaveLuck.value ? { spend_luck: true } : {}),
  })
}

async function decide(decision: RulesetPendingDecision, option: string, extra: JsonObject = {}): Promise<void> {
  const gameKey = props.gameKey
  ++loadSequence
  busy.value = true
  try {
    const payload = {
      type: 'decision.resolve', decision_id: decision.decision_id,
      intent_id: intentId(), expected_version: gameplay.value?.state_version ?? 0, option, ...extra,
    }
    const response = await resolveRulesetDecision(gameKey, decision.decision_id, payload)
    if (props.gameKey !== gameKey) return
    data.value = response
    error.value = ''
    // A declined smite or a Shield answer is where a deferred hit lands.
    playFeedback(latestEvents.value)
    resetSelections()
    resetDock()
    emit('refresh')
  } catch (cause: unknown) {
    if (props.gameKey !== gameKey) return
    await load(true, friendlyCombatError(cause))
  } finally {
    if (props.gameKey === gameKey) busy.value = false
  }
}

function treasureTableName(ref: unknown): string {
  const canonical = String(ref || '')
  // Server-projected localized name only; never fall back to a canonical ref.
  return treasureTables.value.find(table => table.table_ref === canonical)?.name
    || copy.value.treasureTable
}

function treasureCoinsLabel(coins: unknown): string {
  const row = coins && typeof coins === 'object' ? coins as JsonObject : {}
  const unit = String(row.unit || '')
  return `${Number(row.amount || 0)} ${unit === 'gp' ? copy.value.treasureCoins : unit}`
}

function treasureResultLabel(result: unknown): string {
  const row = result && typeof result === 'object' ? result as JsonObject : {}
  if (row.coins && typeof row.coins === 'object') return treasureCoinsLabel(row.coins)
  if ('coins_gp' in row) return `${Number(row.coins_gp)} ${copy.value.treasureCoins}`
  if (Array.isArray(row.items)) {
    return (row.items as JsonObject[]).map(item => (
      `${String(item.label || copy.value.treasureItemFallback)} ×${Number(item.qty || 0)}`
    )).join(', ')
  }
  return ''
}

function treasureRollText(event: JsonObject): string {
  const path = Array.isArray(event.path) ? event.path as JsonObject[] : []
  const layers = path.map(layer => (
    `${treasureTableName(layer.table_ref)} ${layer.roll} (${layer.from}-${layer.to})`
  )).join(' → ')
  return `${copy.value.treasureRolled}: ${layers} → ${treasureResultLabel(event.result)}`
}

async function rollTreasure(): Promise<void> {
  const actionPayload = treasureAction.value
  if (!actionPayload || !treasureTableRef.value) return
  const accepted = await submit({
    type: 'exploration.roll_treasure',
    actor_id: String(actionPayload.actor_id || ''),
    table_ref: treasureTableRef.value,
    intent_id: intentId(),
    expected_version: gameplay.value?.state_version ?? 0,
  })
  if (!accepted) treasureResult.value = ''
}

function describeEvent(event: JsonObject): string {
  if (String(event.type || '') === 'dnd2024.treasure.rolled') {
    return treasureRollText(event)
  }
  const type = String(event.type || '')
  if (type === 'check.resolved') {
    const success = event.success ? '✓' : '✕'
    return `${success} ${localizedTerm(event.kind)} ${event.total ?? event.natural ?? ''}`
  }
  if (type === 'resource.changed') {
    return `${targetName(String(event.target_id || ''))} HP ${Number(event.delta || 0) > 0 ? '+' : ''}${event.delta}`
  }
  return type.replace(/^dnd2024\./, '')
}

watch(selectedSpellRef, () => {
  const spell = selectedSpell.value
  selectedSlot.value = spell?.available_slot_levels?.[0] ?? 0
  declareSpellLuck.value = false
  declareMaximize.value = false
  // Switching spells keeps the unit the player clicked when the new spell can reach it.
  const legal = targetsFor(spell)
  const kept = [inspectedId.value, ...selectedSpellTargets.value]
    .find(id => id && legal.some(item => item.actor_id === id))
  syncSpellTargets()
  if (kept) selectedSpellTargets.value = [kept]
})
watch(selectedSlot, () => {
  if (selectedSpellTargets.value.length > spellTargetLimit.value) {
    resizeSpellTargets(spellTargetLimit.value)
  }
})
watch(selectedSpellTargetCount, count => resizeSpellTargets(count))
watch(explorationSpellRef, () => {
  explorationSlot.value = explorationSpell.value?.available_slot_levels?.[0] ?? 0
})
watch(selectedTargetId, () => chooseUsableWeapon())
watch(() => props.gameKey, (next, previous) => {
  if (next === previous) return
  loadSequence += 1
  clearGameScopedState()
  if (next) {
    void load()
    void loadCombatPortraits()
  }
})
watch(() => props.refreshKey, () => void load(true))
useScheduledPoll(() => void load(true), 30000)
onMounted(() => {
  void load()
  void loadCombatPortraits()
})
</script>

<template>
  <section class="dnd-combat" aria-labelledby="dnd-combat-title">
    <header class="combat-header">
      <div>
        <p class="eyebrow">5E 2024 SRD · {{ copy.authority }}</p>
        <h2 id="dnd-combat-title">{{ copy.title }}</h2>
      </div>
      <div class="combat-header-tools">
        <span v-if="combatMode" class="combat-mode-badge" :class="combatMode">
          {{ combatMode === 'story'
            ? copy.storyMode
            : adventureActive ? copy.sandboxOutsideAdventure : copy.sandboxMode }}
        </span>
        <button
          type="button"
          class="combat-quick-toggle"
          :class="{ active: quickMode }"
          data-testid="combat-quick-mode"
          :aria-pressed="quickMode"
          :title="copy.quickModeHint"
          @click="toggleQuickMode"
        >⚡ {{ quickMode ? copy.quickModeOn : copy.quickModeOff }}</button>
        <button type="button" class="combat-refresh-btn" :disabled="busy" @click="load()">{{ copy.refresh }}</button>
      </div>
    </header>

    <p v-if="busy && !data" class="combat-state" role="status">{{ copy.loading }}</p>
    <p v-if="error" class="combat-error" role="alert">{{ error }}</p>
    <p v-if="degradedRules.length" class="combat-rules-degraded" role="status">{{ copy.degradedRules.replace('{count}', String(degradedRules.length)) }}</p>
    <CombatLiveBar
      v-if="gameplay"
      :gameplay="gameplay"
      :actor-id="props.actorId"
      embedded
    />
    <details class="combat-rules-note">
      <summary>{{ copy.rulesNote }}</summary>
      <p>{{ copy.legalOnly }}</p>
    </details>

    <ConditionAdjudicator
      v-if="isGm && combat?.status === 'active' && conditionCatalog.length"
      :conditions="conditionCatalog"
      :targets="adjudicationTargets"
      :busy="busy"
      :labels="{
        title: copy.conditionTitle, target: copy.conditionTarget, pick: copy.conditionPick,
        apply: copy.conditionApply, remove: copy.conditionRemove, hint: copy.conditionHint,
      }"
      @submit="submit({ type: 'gm_condition', ...$event })"
    />

    <template v-if="gameplay">
      <template v-if="combat?.status !== 'active'">
        <EncounterPrep
          :key="gameKey"
          :game-key="gameKey"
          :actor-id="actorId"
          :is-gm="isGm"
          :data="data"
          :busy="busy"
          :submit="submit"
          @navigate="emit('navigate', $event)"
        />

        <CombatTreasurePanel
          v-if="treasureAction && treasureTables.length"
          v-model="treasureTableRef"
          :tables="treasureTables"
          :result="treasureResult"
          :busy="busy"
          :labels="{ title: copy.treasureTable, roll: copy.rollTreasure, resultTitle: copy.treasureResultTitle }"
          @roll="rollTreasure"
        />
      </template>

      <template v-else>
        <InitiativeBar
          :order="initiativeTokens"
          :round-label="`${copy.round} ${combat.round}`"
          :turn-label="currentTurnLabel"
          :acting-name="targetName(combat.current_actor_id)"
          :list-label="copy.current"
        />
        <p v-if="combat.current_actor_id === `player:${actorId}`" class="turn-guide">{{ copy.turnGuide }}</p>

        <section class="battlefield" :aria-label="copy.tacticalTrack">
          <div class="battlefield-body">
            <Battlefield
              :game-key="gameKey" :position-mode="combat.position_mode"
              :tokens="battleTokens"
              :movement-remaining="Number(moveAction?.movement_remaining || 0)"
              :target-id="focusId"
              :selectable-ids="battleTokenIds"
              :selected-destination="dockMode === 'move' ? selectedDestination : null"
              :can-reach="canReachPosition"
              :labels="battlefieldLabels"
              :floaters="floaters"
              :grid="grid"
              :move-active="dockMode === 'move'"
              :preview-affected="spellPreview.affected"
              :range-cells="selectedSpell?.mode === 'teleport' ? teleport.rangeCells : undefined" :teleport-cells="selectedSpell?.mode === 'teleport' ? { caster: teleport.usableCell, companions: teleport.usablePassengers } : null"
              @select-token="pickBattleTarget"
              @choose-position="chooseTrackPosition"
              @choose-cell="grid.chooseCell"
              @pick-cell="onBoardPick"
            />
            <TargetCard :token="cardToken" :distance="cardDistance" :labels="targetCardLabels" />
          </div>
          <p v-if="!grid.isGrid" class="battlefield-hint">{{ copy.chooseDestination }}</p>
        </section>

        <CombatDecisionBanner
          v-if="pendingDecision"
          :decision="pendingDecision"
          :actors="combat.actors"
          :busy="busy"
          :zh="zh"
          :copy="copy"
          :spell-text="spellText"
          :localized-term="localizedTerm"
          :target-name="targetName"
          @decide="(option, extra) => decide(pendingDecision!, option, extra)"
        />

        <ActionDock
          v-if="isOwnTurn && hasTurnActions && !pendingDecision"
          :active-tab="dockTab"
          :own="ownToken"
          :hp-label="copy.hp"
          :tabs="dockTabs"
          :dock-label="copy.actionDock"
          @update:active-tab="selectDockTab"
        >
          <template #tab-icon-action><NIcon :component="FlashOutline" /></template>
          <template #tab-icon-bonus><NIcon :component="SparklesOutline" /></template>
          <template #tab-icon-move><NIcon :component="FootstepsOutline" /></template>
          <template #tab-icon-reaction><NIcon :component="ShieldOutline" /></template>

          <template #identity>
            <div v-if="currentClassResources.length" class="class-resource-strip">
              <span v-for="resource in currentClassResources" :key="resource.id">
                <small>{{ resource.name }}</small>
                <strong>{{ resource.current }} / {{ resource.maximum }}</strong>
              </span>
            </div>
          </template>

          <template #options>
            <p v-if="dockTab === 'reaction'" class="dock-hint">{{ copy.reactionHint }}</p>
            <p v-else-if="!dockMode" class="dock-hint">{{ visibleTileCount ? copy.chooseModeHint : copy.noActionInTab }}</p>
            <label v-if="dockTab === 'action' && action('death_save')?.lucky_advantage_available" class="declare-toggle" data-testid="death-save-lucky">
              <input v-model="declareDeathSaveLuck" type="checkbox" />
              <span>{{ copy.luckyAdvantage }}<small>{{ copy.luckyHint }}</small></span>
            </label>

            <div v-if="dockMode === 'attack' && attackAction" class="mode-panel" data-mode="attack">
              <div v-if="attackAction.weapons && attackAction.weapons.length > 1" class="quick-card-row" data-testid="combat-weapon-cards">
                <button
                  v-for="weaponItem in attackAction.weapons"
                  :key="`card-${weaponItem.weapon_ref || weaponItem.id}`"
                  type="button"
                  class="quick-card"
                  :class="{ active: selectedWeaponId === (weaponItem.weapon_ref || weaponItem.id) }"
                  :disabled="!weaponRangeState(weaponItem, selectedTargetId).usable"
                  @click="selectedWeaponId = weaponItem.weapon_ref || weaponItem.id"
                >
                  <strong>{{ weaponItem.name || weaponItem.id }}</strong>
                  <small>{{ weaponItem.damage }} {{ localizedTerm(weaponItem.damage_type) }}</small>
                </button>
              </div>
              <div v-if="attackAction.targets && attackAction.targets.length > 1" class="quick-card-row" data-testid="combat-target-chips">
                <button
                  v-for="targetItem in attackAction.targets"
                  :key="`chip-${targetItem.actor_id}`"
                  type="button"
                  class="quick-card"
                  :class="{ active: selectedTargetId === targetItem.actor_id }"
                  @click="selectedTargetId = targetItem.actor_id"
                >
                  <strong>{{ targetItem.name }}</strong>
                  <small>{{ targetItem.hp }}/{{ targetItem.max_hp }} HP</small>
                </button>
              </div>
              <label>{{ copy.weapon }}
                <select v-model="selectedWeaponId">
                  <option
                    v-for="weaponItem in attackAction.weapons"
                    :key="weaponItem.weapon_ref || weaponItem.id"
                    :value="weaponItem.weapon_ref || weaponItem.id"
                    :disabled="!weaponRangeState(weaponItem, selectedTargetId).usable"
                  >
                    {{ weaponItem.name || weaponItem.id }} · {{ weaponItem.damage }} {{ localizedTerm(weaponItem.damage_type) }} · {{ weaponRangeLabel(weaponItem) }}
                  </option>
                </select>
              </label>
              <label>{{ copy.target }}
                <select v-model="selectedTargetId">
                  <option v-for="targetItem in attackAction.targets" :key="targetItem.actor_id" :value="targetItem.actor_id">
                    {{ targetItem.name }} · {{ targetItem.hp }}/{{ targetItem.max_hp }} HP
                  </option>
                </select>
              </label>
              <UnarmedStrikeOptions
                v-if="selectedWeapon?.unarmed"
                v-model:option="unarmedOption"
                v-model:shove="shoveEffect"
                :copy="copy"
              />
              <p v-if="selectedTargetId" :class="['range-guide', { blocked: !hasUsableWeapon }]">
                {{ copy.targetDistance }} {{ attackDistance }} {{ copy.feet }}。
                {{ hasUsableWeapon ? copy.autoWeapon : copy.moveCloser }}
              </p>
              <label v-if="selectedWeapon?.damage_two_handed" class="declare-toggle">
                <input v-model="declareTwoHanded" type="checkbox" />
                <span>{{ copy.twoHanded }}<small>{{ copy.twoHandedHint }}</small></span>
              </label>
              <div v-if="attackAction.cunning_strike" class="cunning-strike" data-testid="cunning-strike">
                <p class="cunning-head">
                  <strong>{{ copy.cunningStrike }}</strong>
                  <small>
                    {{ copy.cunningStrikePool }} {{ attackAction.cunning_strike.dice }}d6 ·
                    {{ copy.cunningStrikeSpent }} {{ cunningSpent }}d6 ·
                    {{ copy.cunningStrikeTooMany }} {{ attackAction.cunning_strike.count }}{{ copy.cunningStrikeItem }}
                  </small>
                </p>
                <p class="dock-hint">{{ copy.cunningStrikeHint }}</p>
                <p v-if="!attackAction.cunning_strike.available" class="cunning-warn" data-testid="cunning-spent">
                  {{ copy.cunningStrikeSpentTurn }}
                </p>
                <label
                  v-for="effect in attackAction.cunning_strike.effects"
                  :key="effect"
                  class="declare-toggle"
                  :data-cunning-effect="effect"
                >
                  <input
                    v-model="cunningEffects"
                    type="checkbox"
                    :value="effect"
                    :disabled="!attackAction.cunning_strike.available"
                  />
                  <span>
                    {{ cunningEffectName(effect) }}
                    <small>{{ copy.cunningStrikeEach }} {{ attackAction.cunning_strike.costs[effect] ?? 0 }}d6</small>
                  </span>
                </label>
                <p v-if="!cunningValid" class="cunning-warn" data-testid="cunning-over-budget">
                  {{ cunningOverBudget ? copy.cunningStrikeOver : `${copy.cunningStrikeTooMany} ${attackAction.cunning_strike.count} ${copy.cunningStrikeItem}` }}
                </p>
              </div>
              <label v-if="attackAction.lucky_advantage_available" class="declare-toggle">
                <input v-model="declareAttackLuck" type="checkbox" />
                <span>{{ copy.luckyAdvantage }}<small>{{ copy.luckyHint }}</small></span>
              </label>
            </div>

            <div v-if="dockMode === 'form' && formAction" class="mode-panel" data-mode="form" data-testid="combat-form-card">
              <div v-if="formAssumeAction && formRevertAction" class="form-modes" data-testid="combat-form-modes">
                <button type="button" :class="{ active: formMode === 'assume' }" data-form-mode="assume" @click="formMode = 'assume'">{{ copy.assumeForm }}</button>
                <button type="button" :class="{ active: formMode === 'revert' }" data-form-mode="revert" @click="formMode = 'revert'">{{ copy.revertForm }}</button>
              </div>
              <template v-if="formAction.payload?.kind === 'form' && formChoices.length">
                <label>{{ copy.chooseForm }}
                  <select v-model="selectedFormRef">
                    <option v-for="form in formChoices" :key="String(form.ref || '')" :value="String(form.ref || '')">
                      {{ String(form.name || form.ref || '') }} · CR {{ String(form.cr || '0') }}
                    </option>
                  </select>
                </label>
              </template>
              <p v-else-if="formAction.requires_active_form" class="dock-hint">{{ copy.revertForm }}</p>
              <p v-else class="dock-hint">{{ copy.noFormAvailable }}</p>
            </div>

            <div v-if="dockMode === 'spell'" class="mode-panel" data-mode="spell" data-testid="combat-spell-card">
              <template v-if="spellAction && spellChoices.length">
                <div v-if="spellChoices.length > 1" class="quick-card-row" data-testid="combat-spell-cards">
                  <button
                    v-for="spellItem in spellChoices"
                    :key="`scard-${spellItem.spell_ref}`"
                    type="button"
                    class="quick-card"
                    :class="{ active: selectedSpellRef === spellItem.spell_ref }"
                    @click="selectedSpellRef = spellItem.spell_ref"
                  >
                    <strong>{{ spellItem.name }}</strong>
                    <small>{{ spellItem.level ? `Lv ${spellItem.level}` : copy.cantripLabel }}</small>
                  </button>
                </div>
                <label>{{ copy.spell }}
                  <select v-model="selectedSpellRef">
                    <option v-for="spellItem in spellChoices" :key="spellItem.spell_ref" :value="spellItem.spell_ref">
                      {{ spellItem.name }} · {{ localizedTerm(spellItem.casting_time) }}
                    </option>
                  </select>
                </label>
                <label v-if="selectedSpell?.level">{{ copy.slot }}
                  <select v-model.number="selectedSlot">
                    <option v-for="level in selectedSpell.available_slot_levels" :key="level" :value="level">{{ level === 0 ? spellText.free : level }}</option>
                  </select>
                </label>
                <label v-if="spellTargetLimit > 1">{{ copy.targetCount }}
                  <select v-model.number="selectedSpellTargetCount">
                    <option v-for="count in spellTargetLimit" :key="count" :value="count">{{ count }}</option>
                  </select>
                </label>
                <SpellPlacement
                  :can-place="grid.canPlace"
                  :placing="grid.placingOrigin"
                  :origin="grid.originPoint"
                  :aim-mode="selectedSpell?.area_aim === 'angle'"
                  :theater="Boolean(gridSpellPlaceable) && combat.position_mode === 'theater'"
                  :needs-chosen="Boolean(selectedSpell?.chosen_subject)"
                  :anchor-name="fallbackAnchorName(selectedSpell, selectedSpellTargets, grid.originPoint, grid.canPlace, targetName)"
                  :affected-names="previewNames"
                  :preview-pending="spellPreview.loading"
                  :preview-error="spellPreview.error"
                  @toggle="togglePlacement"
                  @clear="grid.clearPlacement()"
                />
                <CastOriginSelect v-model="castOriginId" :origins="spellOrigins" />
                <label v-for="(_entry, index) in (spellNeedsTargets ? selectedSpellTargets : [])" :key="index">
                  {{ copy.target }}{{ selectedSpellTargets.length > 1 ? ` ${index + 1}` : '' }}
                  <select v-model="selectedSpellTargets[index]">
                    <option v-for="targetItem in targetsFor(selectedSpell)" :key="targetItem.actor_id" :value="targetItem.actor_id">
                      {{ targetItem.name }} · {{ targetItem.hp }}/{{ targetItem.max_hp }} HP
                    </option>
                  </select>
                </label>
                <label v-if="selectedSpell?.resist_choice?.length">{{ copy.resistType }}
                  <select v-model="selectedResistType">
                    <option v-for="kind in selectedSpell.resist_choice" :key="kind" :value="kind">{{ localizedTerm(kind) }}</option>
                  </select>
                </label>
                <TeleportControls v-if="selectedSpell?.mode === 'teleport'" :spell="selectedSpell" :grid="grid.isGrid" :teleport="teleport"
                  :targets="spellAction?.targets || []" :preview-error="spellPreview.error" :preview-pending="spellPreview.loading" />
                <label v-if="selectedSpell?.lucky_advantage_available" class="declare-toggle">
                  <input v-model="declareSpellLuck" type="checkbox" />
                  <span>{{ copy.luckyAdvantage }}<small>{{ copy.luckyHint }}</small></span>
                </label>
                <label v-if="selectedSpell?.overchannel_available" class="declare-toggle">
                  <input v-model="declareMaximize" type="checkbox" />
                  <span>{{ copy.maximizeDamage }}<small>{{ copy.maximizeHint }}</small></span>
                </label>
              </template>
              <p v-else class="dock-hint">{{ copy.noCombatSpell }}</p>
              <SpellAvailability :spells="spellActor?.spells || []" />
            </div>

            <div v-if="dockMode === 'item'" class="mode-panel" data-mode="item" data-testid="combat-item-card">
              <template v-if="itemAction && itemChoices.length">
                <label>{{ copy.item }}
                  <select v-model="selectedItemKey">
                    <option v-for="itemEntry in itemChoices" :key="itemDockRef(itemEntry)" :value="itemDockRef(itemEntry)">
                      {{ itemEntry.name }} · {{ itemEntry.cost === 'bonus_action' ? copy.bonus : copy.action }}
                    </option>
                  </select>
                </label>
                <ItemTargetSelect v-if="itemTakesTarget(selectedItem)" v-model:target="selectedItemTargetId" :label="copy.target" :targets="itemTargetsFor(itemAction.targets, selectedItem)" />
                <ItemSpellSelect v-if="itemSpells(selectedItem).length" v-model:spell="selectedItemSpellRef" :label="copy.spell" :unit="copy.charges" :level-unit="copy.levelUnit" :spells="itemSpells(selectedItem)" />
                <p v-if="selectedItem?.spells_pending" class="dock-hint">{{ selectedItem.spells_pending }} {{ copy.pendingSpells }}</p>
              </template>
            </div>

            <div v-if="dockMode === 'capability'" class="mode-panel" data-mode="capability">
              <div v-if="capabilityActions.length" class="capability-list" role="group" :aria-label="copy.capabilityChoice">
                <button
                  v-for="capability in capabilityActions"
                  :key="capability.capability_id"
                  type="button"
                  :class="{ active: capability.capability_id === selectedCapabilityId }"
                  :aria-pressed="capability.capability_id === selectedCapabilityId"
                  @click="selectedCapabilityId = capability.capability_id || ''"
                >
                  <span class="capability-button-label">{{ capability.label }}</span>
                  <small class="capability-button-cost">{{ capabilityCostLabel(capability) }}</small>
                </button>
              </div>
              <p v-else class="range-guide">{{ copy.noCapabilityAvailable }}</p>
              <label v-if="selectedCapability?.requires_target && capabilityTargets.length">{{ copy.target }}
                <select v-model="capabilityTargetId">
                  <option v-for="targetItem in capabilityTargets" :key="targetItem.actor_id" :value="targetItem.actor_id">
                    {{ targetItem.name }} · {{ targetItem.hp }}/{{ targetItem.max_hp }} HP
                  </option>
                </select>
              </label>
              <p v-else-if="selectedCapability?.requires_target" class="range-guide blocked">{{ copy.noCapabilityTarget }}</p>
              <label v-if="selectedCapability?.payload?.kind === 'form'">{{ copy.chooseForm }}
                <select v-model="capabilityPayloadChoice" data-testid="capability-payload-form">
                  <option v-for="row in capabilityPayloadOptions()" :key="String(row)" :value="row">
                    {{ String((selectedCapability.payload!.options as Array<{ ref: string; name: string; cr: string }>).find(entry => entry.ref === row)?.name || row) }}
                  </option>
                </select>
              </label>
              <label v-else-if="selectedCapability?.payload?.kind === 'slot_level'">{{ copy.slot }}
                <select v-model.number="capabilityPayloadChoice" data-testid="capability-payload-slot">
                  <option v-for="row in capabilityPayloadOptions()" :key="String(row)" :value="row">{{ row }}</option>
                </select>
              </label>
              <label v-else-if="selectedCapability?.payload?.kind === 'uses' || selectedCapability?.payload?.kind === 'item' || selectedCapability?.payload?.kind === 'weapon'">{{ selectedCapability?.payload?.kind === 'item' || selectedCapability?.payload?.kind === 'weapon' ? copy.chooseWeapon : copy.uses }}
                <select v-model="capabilityPayloadChoice" :data-testid="selectedCapability?.payload?.kind === 'item' ? 'capability-payload-item' : selectedCapability?.payload?.kind === 'weapon' ? 'capability-payload-weapon' : 'capability-payload-uses'">
                  <option v-for="row in capabilityPayloadOptions()" :key="String(row)" :value="row">{{ capabilityPayloadLabel(row) }}</option>
                </select>
              </label>
              <label v-if="selectedCapability?.target_kind === 'position'">{{ copy.originDistance }}
                <input
                  v-model.number="capabilityOrigin"
                  type="number"
                  :min="Number(currentActor?.position || 0) - Number(selectedCapability.origin_limit_ft || 0)"
                  :max="Number(currentActor?.position || 0) + Number(selectedCapability.origin_limit_ft || 0)"
                  data-testid="capability-origin"
                />
              </label>
            </div>

            <div v-if="dockMode === 'explore' && explorationAction" class="mode-panel" data-mode="explore">
              <label>{{ copy.spell }}
                <select v-model="explorationSpellRef">
                  <option v-for="spellItem in explorationAction.spells" :key="spellItem.spell_ref" :value="spellItem.spell_ref">
                    {{ spellItem.name }} · {{ localizedTerm(spellItem.casting_time) }}
                  </option>
                </select>
              </label>
              <label v-if="explorationSpell?.level">{{ copy.slot }}
                <select v-model.number="explorationSlot">
                  <option v-for="level in explorationSpell.available_slot_levels" :key="level" :value="level">{{ level }}</option>
                </select>
              </label>
              <label>{{ copy.target }}
                <select v-model="explorationTargetId">
                  <option v-for="targetItem in explorationAction.targets" :key="targetItem.actor_id" :value="targetItem.actor_id">
                    {{ targetItem.name }} · {{ targetItem.hp }}/{{ targetItem.max_hp }} HP
                  </option>
                </select>
              </label>
            </div>

            <div v-if="dockMode === 'explore_item' && explorationItemAction" class="mode-panel" data-mode="explore_item" data-testid="exploration-item-card">
              <label>{{ copy.item }}
                <select v-model="explorationItemKey">
                  <option v-for="itemEntry in explorationItemAction.items" :key="itemDockRef(itemEntry)" :value="itemDockRef(itemEntry)">
                    {{ itemEntry.name }}
                  </option>
                </select>
              </label>
              <ItemTargetSelect v-if="itemTakesTarget(explorationItem)" v-model:target="explorationItemTargetId" :label="copy.target" :targets="explorationItemAction.targets" />
            </div>

            <MoveDock
              v-if="dockMode === 'move' && moveAction"
              v-model:distance="movementDistance"
              :grid="grid"
              :remaining="Number(moveAction.movement_remaining || 0)"
              :can-stage="canStageDock"
              :labels="{ move: copy.move, moveHint: copy.moveHint, feet: copy.feet, none: copy.none }"
              @stage="stageDock"
            />
          </template>

          <template #tiles>
            <template v-if="dockTab === 'action'">
              <ActionTile v-if="attackAction" :label="copy.attack" :hint="attacksRemaining > 1 ? `${attacksRemaining} × ${selectedWeapon?.name || selectedWeapon?.id}` : (selectedWeapon?.name || selectedWeapon?.id)" :active="dockMode === 'attack'" data-tile="attack" @click="openDockMode('attack')">
                <template #icon><NIcon :component="FlashOutline" /></template>
              </ActionTile>
            </template>
            <ActionTile v-if="formAction && dockTab === 'bonus'" :label="copy.wildShape" :hint="formAction.requires_active_form ? copy.revertForm : copy.assumeForm" :active="dockMode === 'form'" data-tile="form" @click="openDockMode('form')">
              <template #icon><NIcon :component="SparklesOutline" /></template>
            </ActionTile>
            <ActionTile v-if="showSpellTile" :label="copy.cast" :active="dockMode === 'spell'" data-tile="spell" @click="openDockMode('spell')">
              <template #icon><NIcon :component="SparklesOutline" /></template>
            </ActionTile>
            <ActionTile v-if="showItemTile" :label="copy.activateItem" :active="dockMode === 'item'" data-tile="item" @click="openDockMode('item')">
              <template #icon><NIcon :component="RibbonOutline" /></template>
            </ActionTile>
            <template v-if="dockTab === 'action'">
              <ActionTile v-if="cleaveAction" :label="copy.cleave" :hint="copy.cleaveHint" :disabled="busy || !selectedTargetId" data-tile="cleave" @click="stageCleave()">
                <template #icon><NIcon :component="FlashOutline" /></template>
              </ActionTile>
              <ActionTile v-for="row in lightAttackRowsForDockTab" :key="`light-${row.cost}`" :label="copy.lightExtraAttack" :hint="row.nick ? copy.lightExtraFree : copy.lightExtraBonus" :disabled="busy || row.available === false || !selectedTargetId" :data-tile="`light-extra-${row.cost || 'free'}`" @click="stageLightExtra(row)">
                <template #icon><NIcon :component="FlashOutline" /></template>
              </ActionTile>
              <ActionTile v-if="capabilityActions.length || currentClassResources.length" :label="copy.classAbilities" :active="dockMode === 'capability'" data-tile="capability" @click="openDockMode('capability')">
                <template #icon><NIcon :component="RibbonOutline" /></template>
              </ActionTile>
              <ActionTile v-if="explorationAction" :label="copy.explorationCast" :active="dockMode === 'explore'" data-tile="explore" @click="openDockMode('explore')">
                <template #icon><NIcon :component="SparklesOutline" /></template>
              </ActionTile>
              <ActionTile v-if="explorationItemAction" :label="copy.explorationItem" :active="dockMode === 'explore_item'" data-tile="explore_item" @click="openDockMode('explore_item')">
                <template #icon><NIcon :component="RibbonOutline" /></template>
              </ActionTile>
              <ActionTile v-for="type in simpleActions" :key="type" :label="simpleLabel(type)" :disabled="busy" :data-tile="type" @click="type === 'death_save' ? stageDeathSave() : stageSimple(type)">
                <template #icon><NIcon :component="type === 'dodge' ? ShieldOutline : type === 'death_save' ? SparklesOutline : FootstepsOutline" /></template>
              </ActionTile>
            </template>
          </template>

          <template #summary>
            <div v-if="dockMode" class="dock-detail">
              <span v-if="dockNeedsTarget"><small>{{ copy.target }}</small><b>{{ dockTargetToken?.name || copy.noTarget }}</b></span>
              <span v-if="dockCost"><small>{{ copy.consumes }}</small><b>{{ dockCost }}</b></span>
              <span v-if="dockNeedsTarget && dockTargetDistance !== null"><small>{{ copy.distance }}</small><b>{{ dockTargetDistance }} {{ copy.feet }}</b></span>
            </div>
            <div class="dock-actions">
              <button v-if="dockMode !== 'spell' || spellChoices.length" type="button" class="dock-confirm" :disabled="!canStageDock" @click="stageDock">
                <NIcon :component="FlashOutline" />{{ copy.confirmAction }}
              </button>
              <div class="dock-finish">
                <p v-if="action('end_turn')" class="end-turn-ready" role="status"><NIcon :component="PlayForwardOutline" />{{ copy.canEndTurn }}</p>
                <button v-if="action('end_turn')" type="button" class="dock-end" :disabled="busy" @click="stageSimple('end_turn')"><NIcon :component="PlayForwardOutline" />{{ copy.endTurn }}</button>
                <button v-if="action('combat.end')" type="button" class="danger dock-end" :disabled="busy" @click="stageSimple('combat.end')"><NIcon :component="ShieldOutline" />{{ copy.endCombat }}</button>
              </div>
            </div>
          </template>
        </ActionDock>
        <template v-else>
          <p class="combat-state">{{ waitingText }}</p>
          <button v-if="action('combat.end')" type="button" class="danger dock-end" :disabled="busy" @click="stageSimple('combat.end')"><NIcon :component="ShieldOutline" />{{ copy.endCombat }}</button>
        </template>

        <section v-if="staged" ref="confirmCard" class="confirm-card" role="group" :aria-label="copy.confirm" tabindex="-1">
          <strong>{{ copy.confirm }}</strong>
          <code>{{ stagedSummary }}</code>
          <div>
            <button :disabled="busy" @click="cancelStaged">{{ copy.cancel }}</button>
            <button class="combat-primary" :disabled="busy" @click="confirmStaged">{{ copy.confirm }}</button>
          </div>
        </section>

        <section v-if="latestEvents.length || notice" class="resolution-log" aria-live="polite">
          <h3>{{ copy.lastResult }}</h3>
          <ul>
            <li v-for="(event, index) in latestEvents" :key="index">{{ describeEvent(event) }}</li>
            <li v-if="!latestEvents.length && notice">{{ notice }}</li>
          </ul>
        </section>
      </template>
    </template>
  </section>
</template>

<style scoped>
.dnd-combat { display: grid; grid-template-columns: minmax(0, 1fr); grid-auto-rows: max-content; align-content: start; gap: 14px; margin: 14px 0; padding: 16px; border: 1px solid #806339; border-radius: 16px; background: linear-gradient(145deg, rgb(23 20 19 / 96%), rgb(19 27 35 / 96%)); color: #f2eadc; box-shadow: 0 18px 48px rgb(0 0 0 / 24%); }
.combat-header, .confirm-card { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.combat-header h2 { margin: 2px 0 0; font: 700 clamp(19px, 2vw, 25px)/1.2 Georgia, serif; }
.eyebrow { margin: 0; color: #d7b873; font-size: 11px; letter-spacing: .08em; text-transform: uppercase; }
.preset-description, .combat-state { margin: 0; color: #bcb5aa; font-size: 13px; }
.combat-rules-note { color: #bcb5aa; font-size: 12px; }
.combat-rules-note summary { width: max-content; cursor: pointer; color: #d7b873; }
.combat-rules-note p { margin: 7px 0 0; line-height: 1.5; }
.combat-error { margin: 0; padding: 9px 11px; border: 1px solid #b85151; border-radius: 9px; background: rgb(115 28 28 / 25%); color: #ffd6d6; }
.combat-rules-degraded { margin: 0; padding: 8px 11px; border: 1px solid #8a7038; border-radius: 9px; background: rgb(96 76 24 / 28%); color: #f0dcae; font-size: 13px; }
.combat-header-tools { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
.combat-quick-toggle, .combat-refresh-btn { min-height: 34px; padding: 0 11px; border: 1px solid #5a6c7a; border-radius: 999px; background: rgb(18 28 38 / 80%); color: #c7d5de; font-size: 12px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.combat-quick-toggle.active { border-color: #e4b75e; background: rgb(118 82 24 / 55%); color: #fff0c7; }
.combat-refresh-btn:disabled { opacity: .5; cursor: not-allowed; }
.quick-card-row { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 6px; }
.quick-card { display: grid; gap: 2px; min-height: 40px; padding: 5px 10px; border: 1px solid rgb(120 150 175 / 38%); border-radius: 9px; background: rgb(15 24 35 / 88%); color: #e8eef2; text-align: left; cursor: pointer; }
.quick-card strong { font-size: 12px; }
.quick-card small { color: #a7b8c5; font-size: 11px; }
.quick-card.active { border-color: #e4b75e; background: rgb(96 68 22 / 60%); color: #fff4d2; }
.quick-card:disabled { opacity: .45; cursor: not-allowed; }
.combat-mode-badge { padding: 3px 8px; border: 0; border-radius: 6px; color: #f0d79c; background: rgb(64 46 20 / 38%); font-size: 11px; letter-spacing: .04em; white-space: nowrap; }
.combat-mode-badge.sandbox { color: #bcd8e6; background: rgb(20 44 56 / 38%); }
.combat-primary { display: inline-flex; align-items: center; justify-content: center; gap: 6px; }
.turn-guide { margin: -4px 0 0; padding: 7px 10px; border-left: 3px solid #d2a855; color: #d9d1c4; background: rgb(80 58 23 / 24%); font-size: 12px; line-height: 1.5; }
.battlefield { display: grid; gap: 6px; }
.battlefield-body { display: grid; grid-template-columns: minmax(0, 1fr) 230px; gap: 10px; align-items: start; }
.dock-hint { margin: 0; color: #8fa0ac; font-size: 12px; line-height: 1.5; }
.mode-panel { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 8px; align-items: end; padding: 10px; border: 1px solid rgb(120 150 175 / 28%); border-radius: 12px; background: rgb(9 15 22 / 70%); }
.mode-panel > .range-guide, .mode-panel > .dock-hint, .mode-panel > .class-resource-strip, .mode-panel > .capability-list { grid-column: 1 / -1; }
.mode-panel label { display: grid; gap: 4px; color: #aebcc6; font-size: 12px; }
.mode-panel select, .mode-panel input { width: 100%; min-height: 40px; padding-inline: 10px; border: 1px solid #4a5560; border-radius: 8px; background: #0d1319; color: #f3eee7; }
.form-modes { display: flex; grid-column: 1 / -1; gap: 6px; }
.form-modes button { flex: 1 1 0; min-height: 36px; padding: 4px 12px; border: 1px solid rgb(120 150 175 / 40%); border-radius: 9px; background: rgb(15 24 35 / 90%); color: #e8eef2; cursor: pointer; }
.form-modes button.active { border-color: #e4b75e; background: rgb(88 62 22 / 60%); }
.capability-list { display: flex; flex-wrap: wrap; gap: 6px; }
.capability-list button { display: grid; gap: 2px; min-height: 40px; padding: 5px 12px; border: 1px solid rgb(120 150 175 / 40%); border-radius: 9px; background: rgb(15 24 35 / 90%); color: #e8eef2; text-align: left; cursor: pointer; }
.capability-list button.active { border-color: #e4b75e; background: rgb(88 62 22 / 60%); }
.dock-detail { display: grid; gap: 5px; padding: 9px 10px; border: 1px solid rgb(120 150 175 / 28%); border-radius: 12px; background: rgb(9 15 22 / 70%); }
.dock-detail span { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; font-size: 12px; }
.dock-detail small { color: #9aa9b4; }
.dock-detail b { overflow: hidden; color: #ffe5a8; text-align: right; text-overflow: ellipsis; white-space: nowrap; }
.dock-confirm, .dock-end { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-height: 46px; border-radius: 12px; font-weight: 700; cursor: pointer; }
.dock-confirm { border: 1px solid #e4b75e; background: linear-gradient(180deg, #b87d27, #7a4f16); color: #fff6df; box-shadow: 0 0 14px rgb(228 183 94 / 25%); }
.dock-confirm:disabled { border-color: #5a5648; background: #2a2820; color: #8a8576; box-shadow: none; cursor: not-allowed; }
.dock-end { border: 1px solid rgb(120 150 175 / 45%); background: linear-gradient(180deg, #1f3347, #131f2c); color: #e8eef2; }
.dock-end.danger { border-color: #9d4a4f; background: linear-gradient(180deg, #4a1f24, #2a1013); }
@media (max-width: 960px) { .battlefield-body { grid-template-columns: minmax(0, 1fr); } }
.battlefield-hint { margin: 0; color: #8fa0ac; font-size: 12px; }
.range-guide { margin: 0; color: #b8d7bc; font-size: 12px; line-height: 1.5; }
.range-guide.blocked { color: #f0b3a7; }
button, select, input { min-height: 44px; font: inherit; }
.capability-button-label { font-weight: 700; }
.capability-button-cost { width: 100%; color: #c8c2b8; font-size: 11px; }
.class-resource-strip { display: flex; gap: 8px; flex-wrap: wrap; }
.class-resource-strip > span { display: grid; gap: 2px; padding: 6px 9px; border: 1px solid #4a5560; border-radius: 8px; background: #0d1319; }
.class-resource-strip small { color: #9ca6ae; font-size: 11px; }
.class-resource-strip strong { font-size: 14px; }
.declare-toggle { display: flex; align-items: flex-start; gap: 8px; padding: 7px 9px; border: 1px solid #4a5560; border-radius: 8px; font-size: 12px; }
.declare-toggle input { width: auto; min-height: 0; margin-top: 2px; }
.declare-toggle span { display: grid; gap: 2px; }
.declare-toggle small { color: #9aa9b4; font-size: 10px; font-weight: 400; }
.cunning-strike { display: grid; gap: 6px; padding: 9px; border: 1px solid #4a5560; border-radius: 8px; }
.cunning-head { display: grid; gap: 2px; margin: 0; font-size: 12px; }
.cunning-head small { color: #9aa9b4; font-size: 10px; font-weight: 400; }
.cunning-warn { margin: 0; color: #f0a06a; font-size: 11px; }
/* 右侧栏：目标信息占固定高度，确认按钮紧跟其后，结束类按钮固定在底部，
   这样切换动作/附赠/移动/反应页签时按钮不会上下跳。 */
.dock-actions { display: grid; gap: 8px; margin-top: auto; align-self: end; }
.dock-actions .dock-confirm { margin: 0; }
.dock-finish { display: grid; gap: 8px; padding-top: 10px; border-top: 1px solid rgb(120 150 175 / 22%); }
.end-turn-ready { display: flex; align-items: center; gap: 6px; margin: 2px 0 0; padding: 8px 9px; border: 1px solid #b88b3e; border-radius: 8px; background: rgb(197 148 67 / 14%); color: #f2d28f; font-size: 12px; font-weight: 700; }
.confirm-card { padding: 12px; border: 1px solid #c2974a; border-radius: 12px; background: #322716; position: sticky; bottom: 12px; z-index: 2; box-shadow: 0 12px 36px rgb(0 0 0 / 45%); }
.confirm-card div { display: flex; gap: 7px; flex-wrap: wrap; }
.confirm-card code { color: #efd195; }
.combat-primary { border-color: #c59443; background: #a56f24; color: white; }
.resolution-log h3 { margin: 0 0 7px; }
.resolution-log ul { display: flex; gap: 6px; flex-wrap: wrap; margin: 0; padding: 0; list-style: none; }
.resolution-log li { padding: 4px 8px; border-radius: 7px; background: #202b34; color: #cdd7df; font-size: 12px; }
button:focus-visible, select:focus-visible, input:focus-visible, .confirm-card:focus-visible { outline: 3px solid #e4b75e; outline-offset: 2px; }
:global(body.light .dnd-combat) { border-color: #9b743a; background: linear-gradient(145deg, #fffaf0, #f1f6f7); color: #27231e; box-shadow: 0 14px 34px rgb(76 59 29 / 12%); }
:global(body.light .dnd-combat .combat-rules-note), :global(body.light .dnd-combat .preset-description), :global(body.light .dnd-combat .combat-state), :global(body.light .dnd-combat .combat-summary small) { color: #514b43; }
:global(body.light .dnd-combat .resolution-log li) { background: #e8eef0; color: #27383e; }
:global(body.light .dnd-combat .combat-mode-badge) { border-color: #ad8a4b; background: #f6ecd6; color: #4b3a1c; }
:global(body.light .dnd-combat .combat-mode-badge.sandbox) { border-color: #8ba7b5; background: #eaf3f7; color: #26414d; }
@media (max-width: 700px) {
  .dnd-combat { gap: 10px; margin-inline: 0; padding: 10px; border-radius: 12px; }
  .combat-header, .confirm-card { align-items: stretch; flex-direction: column; }
}
@media (prefers-reduced-motion: reduce) { * { scroll-behavior: auto !important; transition: none !important; } }
</style>
