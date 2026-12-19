<script setup lang="ts">
import { computed, ref } from 'vue'
import { Backpack, Zap } from 'lucide-vue-next'
import type { CharacterItem, CharacterSheet, CharacterSkill, Player, RuleAttribute, RuleMeta } from '@/api/types'
import { attrDisplayName, getCurrencyAmount, getResourceValue, currencyLabel, type RuleAttr } from '@/utils/ruleSchema'
import { formatCurrencyAmount } from '@/utils/currency'
import { buildSpecialStats, primaryResourceList } from '@/utils/play'
import { useLocale } from '@/composables/useLocale'
import PortraitImage from '@/components/PortraitImage.vue'
import SidebarRowIcon from '@/components/SidebarRowIcon.vue'
import GameGlyph, { type GameGlyphName } from '@/components/icons/GameGlyph.vue'
import Modal from '@/components/ui/Modal.vue'
import LevelUpDialog from '@/components/admin/LevelUpDialog.vue'
import GeneratedImageThumbnail from '@/components/common/GeneratedImageThumbnail.vue'
import HonorBadgePin from '@/features/honors/HonorBadgePin.vue'
import { useHonorsDisplay } from '@/features/honors/useHonorsDisplay'

const props = defineProps<{ player?: Player; ruleMeta?: RuleMeta | null; portraitEditable?: boolean; showAdvancedCenter?: boolean }>()
const emit = defineEmits<{ 'portrait-click': []; 'allocate-level-up': [attrs: Record<string, number>]; 'open-character-center': [] }>()
const { t } = useLocale()
const { activeCredential } = useHonorsDisplay()
// This panel always shows the viewer's own character, so the pin is worn when
// the plaque belongs to this seat. Unknown owner (legacy credential, local
// mode) keeps the previous always-on behavior.
const showHonorPin = computed(() => {
  const ownerUid = activeCredential.value?.owner_uid || ''
  return !ownerUid || String(props.player?.user_id || '') === ownerUid
})
function label(item: unknown) { if (typeof item === 'string') return item; if (item && typeof item === 'object' && 'name' in item) return String((item as { name?: unknown }).name || JSON.stringify(item)); return JSON.stringify(item) }

const cs = computed<CharacterSheet>(() => props.player?.character_sheet || {})
const hp = computed(() => getResourceValue(cs.value, 'hp'))
function hasNumericValue(value: unknown): boolean {
  return value !== undefined && value !== null && value !== '' && Number.isFinite(Number(value))
}
const hasHp = computed(() => {
  const resource = cs.value.resources?.hp
  return Boolean(
    (resource && (hasNumericValue(resource.current) || hasNumericValue(resource.max)))
    || hasNumericValue(cs.value.hp)
    || hasNumericValue(cs.value.max_hp),
  )
})
const hpPct = computed(() => Math.max(0, Math.min(100, hp.value.current / Math.max(1, hp.value.max) * 100)))
const hpToneClass = computed(() => {
  if (hp.value.max <= 0) return 'hp-tone-healthy'
  if (hpPct.value <= 25) return 'hp-tone-critical'
  if (hpPct.value <= 55) return 'hp-tone-warn'
  return 'hp-tone-healthy'
})
const characterLevel = computed<number | null>(() => {
  const rs = cs.value.ruleset_character as Record<string, unknown> | undefined
  const prog = rs && typeof rs === 'object' ? (rs.progression as Record<string, unknown> | undefined) : undefined
  const raw = prog?.level ?? cs.value.level
  const n = Number(raw)
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : null
})
const characterSubtitle = computed(() => {
  const parts: string[] = []
  for (const val of [cs.value.race, cs.value.class]) {
    const s = String(val || '').trim()
    if (s && !parts.includes(s)) parts.push(s)
  }
  if (!parts.length && cs.value.identity && typeof cs.value.identity === 'object') {
    for (const [k, v] of Object.entries(cs.value.identity)) {
      if (k === 'background') continue
      const s = String(v || '').trim()
      if (s && !parts.includes(s)) parts.push(s)
      if (parts.length >= 2) break
    }
  }
  return parts.join(' · ')
})
const totalItemCount = computed(() => equipment.value.length + inventory.value.length + keyItems.value.length)
function resourceGlyph(key: string): GameGlyphName {
  const normalized = String(key || '').toLowerCase().replace(/[^a-z0-9]+/g, '_')
  if (normalized === 'hp' || normalized === 'health' || normalized === 'hit_points') return 'heart'
  if (normalized === 'sanity' || normalized === 'san') return 'eye'
  if (normalized === 'luck') return 'sparkle'
  if (normalized === 'qi' || normalized === 'mana' || normalized === 'mp' || normalized === 'magic') return 'spell'
  if (normalized === 'stamina' || normalized === 'energy' || normalized === 'endurance') return 'boots'
  if (normalized.includes('shield') || normalized.includes('barrier') || normalized.includes('armor')) return 'shield'
  return 'd20'
}
const gold = computed(() => getCurrencyAmount(cs.value))
// canonical 金额统一经 formatter（25 美分 → $0.25），无 currency_system 时回退「label 金额」。
const goldText = computed(() => formatCurrencyAmount(
  gold.value,
  props.ruleMeta?.currency_system || null,
  currencyLabel(props.ruleMeta),
))
const attrs = computed(() => {
  const a = cs.value.attributes || {}
  const defs = ((props.ruleMeta?.attributes_schema as RuleAttribute[] | undefined) || props.ruleMeta?.attributes || [])
  return Object.keys(a).map(k => {
    const def = defs.find(d => d.key === k)
    return { key: k, name: def ? attrDisplayName(def) : attrDisplayName({ key: k, min: 0, max: 0 }), value: a[k] }
  })
})
const specials = computed(() => buildSpecialStats(cs.value, props.ruleMeta?.rule_special_stats))
const primaries = computed(() => primaryResourceList(cs.value, props.ruleMeta))
function pct(cur: number, max: number) { return Math.max(0, Math.min(100, cur / Math.max(1, max) * 100)) }
/** Keep the compact status rail readable when a ruleset exposes several resources. */
function resourceColor(key: string): string {
  const normalized = String(key || '').toLowerCase().replace(/[^a-z0-9]+/g, '_')
  if (normalized === 'hp' || normalized === 'health' || normalized === 'hit_points') return 'stat-hp'
  if (normalized === 'sanity' || normalized === 'san') return 'stat-sanity'
  if (normalized === 'luck') return 'stat-luck'
  if (normalized === 'qi' || normalized === 'mana' || normalized === 'mp' || normalized === 'magic') return 'stat-qi'
  if (normalized === 'stamina' || normalized === 'energy' || normalized === 'endurance') return 'stat-stamina'
  if (normalized === 'humanity') return 'stat-humanity'
  if (normalized === 'heat' || normalized === 'stress') return 'stat-heat'
  if (normalized.includes('cyber') || normalized === 'body') return 'stat-cyber'
  return 'stat-resource'
}

const PREVIEW_LIMIT = 4
const showItemsModal = ref(false)
const showSkillsModal = ref(false)
const equipment = computed<CharacterItem[]>(() => cs.value.equipment || [])
const inventory = computed<CharacterItem[]>(() => cs.value.inventory || [])
const keyItems = computed<CharacterItem[]>(() => cs.value.key_items || [])
const hasItems = computed(() => !!(equipment.value.length || inventory.value.length || keyItems.value.length))

function itemName(it: CharacterItem): string {
  return it.name || label(it)
}
function itemQty(it: CharacterItem): number | undefined {
  const q = it.qty
  return typeof q === 'number' && q > 1 ? q : undefined
}
function itemAssetId(it: CharacterItem): string {
  const image = it.image
  return image && typeof image === 'object' && 'asset_id' in image ? String(image.asset_id || '') : ''
}
type AttunementState = 'attuned' | 'pending' | 'required' | ''
function itemRarity(it: CharacterItem): string {
  const rarity = String(it.rarity || '')
  return rarity && rarity !== 'none' ? rarity : ''
}
function rarityLabel(rarity: string): string {
  if (rarity === 'common') return t('rarityCommon')
  if (rarity === 'uncommon') return t('rarityUncommon')
  if (rarity === 'rare') return t('rarityRare')
  if (rarity === 'very_rare') return t('rarityVeryRare')
  if (rarity === 'legendary') return t('rarityLegendary')
  if (rarity === 'artifact') return t('rarityArtifact')
  return rarity
}
// Live sheets record attuned/pending targets with their instance id
// (`item:staff_of_healing@inst-1`), while a row only carries the base ref.
// Compare the base so an instance-bound item is not labelled "requires".
function refIn(entries: string[], ref: string): boolean {
  const base = ref.split('@')[0]
  return entries.some(entry => entry.split('@')[0] === base)
}
function attunementState(it: CharacterItem): AttunementState {
  const attunement = cs.value.attunement
  const ref = String(it.item_ref || '')
  const refs = Array.isArray(attunement?.refs) ? attunement.refs : []
  const pending = Array.isArray(attunement?.pending) ? attunement.pending : []
  if (ref && refIn(refs, ref)) return 'attuned'
  if (ref && refIn(pending, ref)) return 'pending'
  if (it.requires_attunement) return 'required'
  return ''
}
function attunementLabel(state: AttunementState): string {
  if (state === 'attuned') return t('attunementAttuned')
  if (state === 'pending') return t('attunementPending')
  if (state === 'required') return t('attunementRequired')
  return ''
}
function itemRarityClass(it: CharacterItem): string {
  const rarity = itemRarity(it)
  return rarity ? `rarity-${rarity}` : ''
}
function itemAttunementClass(it: CharacterItem): string {
  const state = attunementState(it)
  return state ? `attunement-${state}` : ''
}
function itemChipTitle(it: CharacterItem): string {
  const parts: string[] = []
  const rarity = itemRarity(it)
  if (rarity) parts.push(rarityLabel(rarity))
  const state = attunementState(it)
  if (state) parts.push(attunementLabel(state))
  if (it.attunement_requirement_text) parts.push(String(it.attunement_requirement_text))
  return parts.join(' · ')
}
function typeLabel(type?: string): string {
  if (type === 'weapon') return t('itemTypeWeapon')
  if (type === 'armor') return t('itemTypeArmor')
  if (type === 'item') return t('itemTypeItem')
  return ''
}
function slotLabel(slot?: string): string {
  if (slot === 'main_hand') return t('itemSlotMainHand')
  if (slot === 'off_hand') return t('itemSlotOffHand')
  if (slot === 'armor') return t('itemSlotArmor')
  if (slot === 'head') return t('itemSlotHead')
  if (slot === 'none') return t('itemSlotNone')
  return ''
}
function equipmentDetail(it: CharacterItem): string {
  const parts: string[] = []
  const ty = typeLabel(it.type); if (ty) parts.push(ty)
  if (it.slot && it.slot !== 'none') { const sl = slotLabel(it.slot); if (sl) parts.push(sl) }
  if (it.damage_dice) parts.push(`${t('damage')} ${it.damage_dice}`)
  else if (typeof it.damage === 'number' && it.damage) parts.push(`${t('damage')} ${it.damage}`)
  if (it.quality) parts.push(it.quality)
  return parts.join(' · ')
}
function inventoryDetail(it: CharacterItem): string {
  return it.effect ? `${t('effect')}: ${it.effect}` : ''
}
function keyItemDetail(it: CharacterItem): string {
  const parts: string[] = []
  if (it.category) parts.push(it.category)
  if (it.note) parts.push(it.note)
  return parts.join(' · ')
}
function restCount(len: number): number {
  return Math.max(0, len - PREVIEW_LIMIT)
}
function skillDetail(s: string | CharacterSkill): string {
  if (typeof s === 'string') return ''
  const parts: string[] = []
  // effect 是玩家填写的技能说明：正式识别为「效果：…」，不再按通用 key: value 展示。
  const effect = String(s.effect || '').trim()
  if (effect) parts.push(t('skillEffectLine', { effect }))
  for (const [key, value] of Object.entries(s)) {
    if (key === 'name' || key === 'value' || key === 'type' || key === 'key' || key === 'effect' || key === 'id' || key === 'improvable') continue
    if (value === undefined || value === null || value === '') continue
    parts.push(`${key}: ${typeof value === 'object' ? JSON.stringify(value) : String(value)}`)
  }
  return parts.join('\n')
}
function skillTitle(s: string | CharacterSkill): string {
  const name = label(s)
  const value = typeof s === 'object' && s.value !== undefined ? ` (${s.value})` : ''
  const detail = skillDetail(s)
  return detail ? `${name}${value}\n\n${detail}` : ''
}

const levelUpPoints = computed(() => Number(cs.value.level_up_points || 0))
const statusLabel = computed(() => {
  const s = String(cs.value.status || '').trim().toLowerCase()
  if (!s || s === 'active' || s === 'normal' || s === 'alive') return ''
  if (s === 'downed') return t('statusDowned')
  if (s === 'stable') return t('statusStable')
  return String(cs.value.status || '')
})
const deathSaves = computed<{ success: number; failure: number } | null>(() => {
  const ds = cs.value.death_saves
  if (!ds || typeof ds !== 'object') return null
  return { success: Number((ds as Record<string, unknown>).success || 0), failure: Number((ds as Record<string, unknown>).failure || 0) }
})
const showLevelUp = ref(false)
const fallbackLevelUpAttrs: RuleAttr[] = [
  { key: 'str', name: '力量', name_en: 'STR', min: 1, max: 100 },
  { key: 'con', name: '体质', name_en: 'CON', min: 1, max: 100 },
  { key: 'dex', name: '敏捷', name_en: 'DEX', min: 1, max: 100 },
  { key: 'int', name: '智力', name_en: 'INT', min: 1, max: 100 },
  { key: 'wis', name: '感知', name_en: 'WIS', min: 1, max: 100 },
  { key: 'cha', name: '魅力', name_en: 'CHA', min: 1, max: 100 },
]
const levelUpAttrs = computed<RuleAttr[]>(() => {
  const defs = props.ruleMeta?.attributes as RuleAttribute[] | undefined
  return defs && defs.length ? defs : fallbackLevelUpAttrs
})
function submitLevelUp(attrs: Record<string, number>) {
  showLevelUp.value = false
  emit('allocate-level-up', attrs)
}
</script>

<template>
  <section class="panel character" v-if="player">
    <header class="character-panel-head">
      <h2 class="character-status-pill">{{ t('characterStatus') }}</h2>
    </header>
    <div class="character-profile">
      <div class="character-portrait-shell">
        <button v-if="portraitEditable" type="button" class="portrait-edit-button" :title="t('clickToChangeAvatar')" @click="emit('portrait-click')">
          <PortraitImage :portrait="cs.portrait" :rule-id="String(ruleMeta?.rule_id || '')" :seed="player.user_id" :name="player.character_name" :size="72" />
          <span>{{ t('changeAvatar') }}</span>
        </button>
        <PortraitImage v-else :portrait="cs.portrait" :rule-id="String(ruleMeta?.rule_id || '')" :seed="player.user_id" :name="player.character_name" :size="72" />
        <span v-if="characterLevel" class="character-level-seal">Lv.{{ characterLevel }}</span>
        <HonorBadgePin v-if="showHonorPin" :size="24" clickable instance-id="char" class="character-honor-pin" />
      </div>
      <div class="character-title">
        <h3>{{ player.character_name }}</h3>
        <p v-if="characterSubtitle" class="character-subtitle">{{ characterSubtitle }}</p>
        <div v-if="cs.deceased || statusLabel" class="character-status-tags">
          <span v-if="cs.deceased" class="tag tag-deceased">{{ t('unavailable') }}</span>
          <span v-if="statusLabel" class="tag tag-warn">{{ statusLabel }}</span>
        </div>
        <div v-if="goldText" class="gold character-gold-pill"><GameGlyph name="coin" :size="13" />{{ goldText }}</div>
      </div>
    </div>
    <div class="character-vitals">
      <div v-if="hasHp" class="stat-row stat-hp-card" :class="hpToneClass">
        <div class="hp">
          <span class="stat-label"><GameGlyph name="heart" :size="13" /> HP</span>
          <strong>{{ hp.max > 0 ? `${hp.current} / ${hp.max}` : hp.current }}</strong>
        </div>
        <div v-if="hp.max > 0" class="hpbar"><i :style="{ width: hpPct + '%' }" /></div>
      </div>
      <div v-if="deathSaves && cs.status === 'downed'" class="stat-row">
        <div class="stat-head"><span class="stat-label"><GameGlyph name="hourglass" :size="13" /> {{ t('deathSaves') }}</span><strong>{{ deathSaves.success }}✓ / {{ deathSaves.failure }}✗</strong></div>
      </div>

      <div v-for="s in specials" :key="s.key" class="stat-row" :class="s.color">
        <div class="stat-head"><span class="stat-label"><GameGlyph :name="resourceGlyph(s.key)" :size="13" /> {{ s.name }}</span><strong>{{ s.current }}{{ s.max ? ' / ' + s.max : '' }}</strong></div>
        <div v-if="s.max" class="hpbar"><i :style="{ width: pct(s.current, s.max) + '%' }" /></div>
      </div>

      <div v-for="r in primaries" :key="r.key" class="stat-row" :class="resourceColor(r.key)">
        <div class="stat-head"><span class="stat-label"><GameGlyph :name="resourceGlyph(r.key)" :size="13" /> {{ r.label }}</span><strong>{{ r.max > 0 ? `${r.current} / ${r.max}` : r.current }}</strong></div>
        <div v-if="r.max > 0" class="hpbar"><i :style="{ width: pct(r.current, r.max) + '%' }" /></div>
      </div>
    </div>

    <div v-if="levelUpPoints > 0" class="level-up-notice">
      <span class="level-up-copy"><GameGlyph name="crown" :size="14" />{{ t('pointsToAllocate', { points: levelUpPoints }) }}</span>
      <button type="button" class="primary" @click="showLevelUp = true">{{ t('allocateAttributePointsWithCount', { points: levelUpPoints }) }}</button>
    </div>
    <LevelUpDialog
      v-if="showLevelUp"
      :rule-attrs="levelUpAttrs"
      :rule-meta="ruleMeta"
      :character="player"
      :level-up-points="levelUpPoints"
      @submit="submitLevelUp"
      @cancel="showLevelUp = false"
    />
    <div class="chips character-attributes">
      <span v-for="a in attrs" :key="a.key"><small>{{ a.name }}</small> <strong>{{ a.value }}</strong></span>
    </div>
    <button v-if="showAdvancedCenter" type="button" class="character-center-trigger" @click="emit('open-character-center')"><GameGlyph name="scroll" :size="15" /><span>{{ t('advancedCharacterCenter') }}</span></button>
    <details class="character-detail-block"><summary><SidebarRowIcon :icon="Zap" /><span>{{ t('skills') }}</span><small v-if="(cs.skills || []).length" class="detail-count-badge">{{ (cs.skills || []).length }}</small></summary>
      <div class="chips skill-chips">
        <span v-for="(s, i) in cs.skills || []" :key="'s' + i" class="skill-chip" :title="skillTitle(s) || undefined">{{ label(s) }}<b v-if="typeof s === 'object' && s.value !== undefined" class="skill-val">{{ s.value }}</b></span>
      </div>
      <button v-if="(cs.skills || []).length" type="button" class="item-view-all" @click="showSkillsModal = true">{{ t('viewAllDetails') }}</button>
    </details>
    <details class="character-detail-block"><summary><SidebarRowIcon :icon="Backpack" /><span>{{ t('equipmentAndInventory') }}</span><small v-if="totalItemCount" class="detail-count-badge">{{ totalItemCount }}</small></summary>
      <div class="item-groups">
        <div v-if="equipment.length" class="item-group">
          <span class="item-label item-label-equipment">{{ t('equipment') }}</span>
          <div class="item-chips">
            <span v-for="(it, i) in equipment.slice(0, PREVIEW_LIMIT)" :key="'e'+i" class="item-chip" :class="itemRarityClass(it)" :title="itemChipTitle(it) || undefined"><GeneratedImageThumbnail v-if="itemAssetId(it)" :asset-id="itemAssetId(it)" :alt="itemName(it)" :size="22" />{{ itemName(it) }}</span>
            <span v-if="restCount(equipment.length)" class="item-more-count">{{ t('moreItems', { count: restCount(equipment.length) }) }}</span>
          </div>
        </div>
        <div v-if="inventory.length" class="item-group">
          <span class="item-label item-label-inventory">{{ t('inventory') }}</span>
          <div class="item-chips">
            <span v-for="(it, i) in inventory.slice(0, PREVIEW_LIMIT)" :key="'i'+i" class="item-chip" :class="itemRarityClass(it)" :title="itemChipTitle(it) || undefined"><GeneratedImageThumbnail v-if="itemAssetId(it)" :asset-id="itemAssetId(it)" :alt="itemName(it)" :size="22" />{{ itemName(it) }}<template v-if="itemQty(it)"> ×{{ itemQty(it) }}</template></span>
            <span v-if="restCount(inventory.length)" class="item-more-count">{{ t('moreItems', { count: restCount(inventory.length) }) }}</span>
          </div>
        </div>
        <div v-if="keyItems.length" class="item-group">
          <span class="item-label item-label-keyitems">{{ t('keyItems') }}</span>
          <div class="item-chips">
            <span v-for="(it, i) in keyItems.slice(0, PREVIEW_LIMIT)" :key="'k'+i" class="item-chip" :class="itemRarityClass(it)" :title="itemChipTitle(it) || undefined"><GeneratedImageThumbnail v-if="itemAssetId(it)" :asset-id="itemAssetId(it)" :alt="itemName(it)" :size="22" />{{ itemName(it) }}</span>
            <span v-if="restCount(keyItems.length)" class="item-more-count">{{ t('moreItems', { count: restCount(keyItems.length) }) }}</span>
          </div>
        </div>
        <p v-if="!hasItems" class="item-empty">{{ t('none') }}</p>
        <button v-else type="button" class="item-view-all" @click="showItemsModal = true">{{ t('viewAllDetails') }}</button>
      </div>
    </details>

    <Modal v-if="showItemsModal" :title="t('equipmentAndInventory')" @close="showItemsModal = false">
      <div class="item-modal-body">
        <section v-if="equipment.length" class="item-detail-section">
          <h3 class="item-detail-h item-label-equipment">{{ t('equipment') }}</h3>
          <ul class="item-detail-list">
            <li v-for="(it, i) in equipment" :key="'e'+i" class="item-detail-row">
              <GeneratedImageThumbnail v-if="itemAssetId(it)" :asset-id="itemAssetId(it)" :alt="itemName(it)" :size="48" />
              <span class="item-detail-name">{{ itemName(it) }}<span v-if="itemRarity(it)" class="item-rarity-tag" :class="itemRarityClass(it)">{{ rarityLabel(itemRarity(it)) }}</span><span v-if="attunementLabel(attunementState(it))" class="item-attunement-tag" :class="itemAttunementClass(it)" :title="it.attunement_requirement_text || undefined">{{ attunementLabel(attunementState(it)) }}</span></span>
              <span v-if="equipmentDetail(it)" class="item-detail-meta">{{ equipmentDetail(it) }}</span>
            </li>
          </ul>
        </section>
        <section v-if="inventory.length" class="item-detail-section">
          <h3 class="item-detail-h item-label-inventory">{{ t('inventory') }}</h3>
          <ul class="item-detail-list">
            <li v-for="(it, i) in inventory" :key="'i'+i" class="item-detail-row">
              <GeneratedImageThumbnail v-if="itemAssetId(it)" :asset-id="itemAssetId(it)" :alt="itemName(it)" :size="48" />
              <span class="item-detail-name">{{ itemName(it) }}<template v-if="itemQty(it)"> ×{{ itemQty(it) }}</template><span v-if="itemRarity(it)" class="item-rarity-tag" :class="itemRarityClass(it)">{{ rarityLabel(itemRarity(it)) }}</span><span v-if="attunementLabel(attunementState(it))" class="item-attunement-tag" :class="itemAttunementClass(it)" :title="it.attunement_requirement_text || undefined">{{ attunementLabel(attunementState(it)) }}</span></span>
              <span v-if="inventoryDetail(it)" class="item-detail-meta">{{ inventoryDetail(it) }}</span>
            </li>
          </ul>
        </section>
        <section v-if="keyItems.length" class="item-detail-section">
          <h3 class="item-detail-h item-label-keyitems">{{ t('keyItems') }}</h3>
          <ul class="item-detail-list">
            <li v-for="(it, i) in keyItems" :key="'k'+i" class="item-detail-row">
              <GeneratedImageThumbnail v-if="itemAssetId(it)" :asset-id="itemAssetId(it)" :alt="itemName(it)" :size="48" />
              <span class="item-detail-name">{{ itemName(it) }}<span v-if="itemRarity(it)" class="item-rarity-tag" :class="itemRarityClass(it)">{{ rarityLabel(itemRarity(it)) }}</span><span v-if="attunementLabel(attunementState(it))" class="item-attunement-tag" :class="itemAttunementClass(it)" :title="it.attunement_requirement_text || undefined">{{ attunementLabel(attunementState(it)) }}</span></span>
              <span v-if="keyItemDetail(it)" class="item-detail-meta">{{ keyItemDetail(it) }}</span>
            </li>
          </ul>
        </section>
        <p v-if="!hasItems" class="item-empty">{{ t('none') }}</p>
      </div>
    </Modal>

    <Modal v-if="showSkillsModal" :title="t('skills')" @close="showSkillsModal = false">
      <div class="item-modal-body">
        <ul class="item-detail-list skill-detail-list">
          <li v-for="(s, i) in cs.skills || []" :key="'skill' + i" class="item-detail-row">
            <span class="item-detail-name">{{ label(s) }}<template v-if="typeof s === 'object' && s.value !== undefined"> ({{ s.value }})</template></span>
            <span v-if="skillDetail(s)" class="item-detail-meta skill-detail-meta">{{ skillDetail(s) }}</span>
          </li>
        </ul>
        <p v-if="!(cs.skills || []).length" class="item-empty">{{ t('none') }}</p>
      </div>
    </Modal>
  </section>
</template>

<style scoped>
.character {
  display: grid;
  gap: 10px;
  min-width: 0;
  padding: 12px;
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-md, 12px);
  background: var(--df-surface-1);
  color: var(--df-text);
}
.character > header.character-panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 28px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--df-border-soft);
}
.character-status-pill {
  margin: 0;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--df-accent-strong);
  font-size: 0.78rem;
  line-height: 1;
  font-weight: 700;
  text-shadow: 0 1px 2px rgb(0 0 0 / 35%);
  letter-spacing: .04em;
  white-space: nowrap;
}
.character-gold-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--df-warning) 38%, var(--df-border-soft));
  background: color-mix(in srgb, var(--df-canvas) 54%, transparent);
  backdrop-filter: blur(6px);
  color: var(--df-warning);
  font-size: 0.72rem;
  line-height: 1;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.character-status-pill :deep(svg), .character-gold-pill :deep(svg) {
  display: block;
}
.character-profile {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: end;
  gap: 12px;
  padding: 9px;
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-md, 10px);
  background: var(--df-surface-2, var(--df-surface-1));
}
.character-portrait-shell {
  position: relative;
  display: inline-flex;
  align-self: flex-start;
  flex-shrink: 0;
}
.character-level-seal {
  position: absolute;
  top: -6px;
  left: -6px;
  z-index: 3;
  padding: 1px 6px;
  border-radius: 6px;
  background: linear-gradient(180deg, var(--df-accent-strong), var(--df-accent));
  color: var(--df-on-accent);
  font-size: 10px;
  font-weight: 800;
  letter-spacing: .02em;
  box-shadow: 0 2px 8px rgba(0, 0, 0, .45);
}
.character-honor-pin {
  position: absolute;
  right: -6px;
  bottom: -6px;
  z-index: 3;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  line-height: 0;
  padding: 2px;
  border-radius: 999px;
  background: var(--df-surface-1, #0c1724);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.55), 0 0 0 1px color-mix(in srgb, var(--df-accent) 45%, transparent);
}
.character-honor-pin :deep(.honor-badge-pin) {
  min-width: 0 !important;
  min-height: 0 !important;
  padding: 0 !important;
  border: 0 !important;
  background: transparent !important;
}
.portrait-edit-button {
  position: relative;
  display: grid;
  place-items: center;
  width: 72px;
  height: 72px;
  padding: 0;
  overflow: hidden;
  border: 1px solid color-mix(in srgb, var(--df-accent) 45%, var(--df-border-soft));
  border-radius: 11px;
  background: var(--df-control-bg, var(--df-surface-1));
  color: var(--df-text);
  box-shadow: 0 8px 18px rgba(0, 0, 0, .34);
  cursor: pointer;
}
.portrait-edit-button:hover { border-color: var(--df-accent-strong); }
.character-title { display: grid; gap: 4px; min-width: 0; padding-bottom: 2px; }
.character-title h3 { min-width: 0; margin: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-family: var(--df-font-title); font-size: 1.15rem; line-height: 1.25; }
.character-subtitle { margin: 0; color: var(--df-text-secondary); font-size: 0.76rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.character-status-tags { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 2px; }
.character-title .character-gold-pill {
  justify-self: end;
  padding: 0;
  border: 0;
  background: transparent;
  backdrop-filter: none;
  color: var(--df-warning);
  font-size: 0.82rem;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.character-vitals { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 7px; }
.stat-row {
  --resource-color: var(--df-accent);
  display: grid;
  gap: 6px;
  min-width: 0;
  padding: 8px 10px;
  border: 1px solid color-mix(in srgb, var(--resource-color) 38%, var(--df-border-soft));
  border-radius: var(--df-radius-md, 9px);
  background: color-mix(in srgb, var(--resource-color) 8%, var(--df-surface-2, var(--df-surface-1)));
}
.stat-hp-card { grid-column: 1 / -1; }
.stat-hp-card.hp-tone-healthy { --resource-color: var(--df-success-strong, #58b38e); }
.stat-hp-card.hp-tone-warn { --resource-color: var(--df-warning, #d39b4d); }
.stat-hp-card.hp-tone-critical { --resource-color: var(--df-danger-strong, #e17a69); }
.stat-row .stat-label, .stat-row .stat-head strong, .stat-hp-card .hp strong { color: color-mix(in srgb, var(--resource-color) 76%, var(--df-text)); }
.stat-hp { --resource-color: #e36b68; }
.stat-sanity { --resource-color: #b989d6; }
.stat-luck { --resource-color: #f5c842; }
.stat-qi { --resource-color: #4fb3a8; }
.stat-stamina { --resource-color: #64c4e8; }
.stat-cyber { --resource-color: #6f9ee8; }
.stat-humanity { --resource-color: #5fd38d; }
.stat-heat { --resource-color: #ff6b6b; }
.stat-resource { --resource-color: var(--df-interactive); }
.hp { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 0; border: 0; background: transparent; }
.stat-label { display: inline-flex; align-items: center; gap: 5px; color: var(--df-text-muted); font-size: .72rem; font-weight: 700; letter-spacing: .04em; }
.hp strong, .stat-head strong { font-size: .88rem; font-variant-numeric: tabular-nums; white-space: nowrap; }
.hpbar { grid-column: 1 / -1; height: 6px; overflow: hidden; border-radius: 999px; background: color-mix(in srgb, var(--df-canvas) 55%, var(--df-border-soft)); }
.hpbar i { display: block; height: 100%; border-radius: inherit; background: linear-gradient(90deg, color-mix(in srgb, var(--resource-color, var(--df-danger, #c65b5b)) 72%, #fff), var(--resource-color, var(--df-accent))); transition: width .24s ease; }
.stat-row:not(.stat-hp-card) { grid-column: 1 / -1; }
.stat-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.character-attributes, .character-specials { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; }
.attribute, .special-stat { padding: 7px 8px; border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-sm, 8px); background: var(--df-surface-2, var(--df-surface-1)); }
.character-attributes > span {
  display: grid;
  justify-items: center;
  gap: 2px;
  padding: 7px 6px;
  border: 1px solid var(--df-border-soft);
  border-radius: var(--df-radius-md, 9px);
  background: linear-gradient(180deg, color-mix(in srgb, var(--df-surface-3) 42%, var(--df-surface-2)), var(--df-surface-2));
  font-size: .78rem;
  font-weight: 650;
  text-align: center;
  transition: border-color .16s ease, transform .16s ease;
}
.character-attributes > span:hover {
  border-color: color-mix(in srgb, var(--df-accent) 45%, var(--df-border-soft));
  transform: translateY(-1px);
}
.character-attributes > span small { color: var(--df-text-muted); font-size: .68rem; font-weight: 600; }
.character-attributes > span strong { font-family: var(--df-font-title); font-size: 1.02rem; font-weight: 750; color: var(--df-accent-strong); font-variant-numeric: tabular-nums; line-height: 1.15; }
.attribute-name, .special-stat-name { display: block; overflow: hidden; color: var(--df-text-muted); font-size: .7rem; text-overflow: ellipsis; white-space: nowrap; }
.attribute-value, .special-stat-value { display: block; margin-top: 2px; font-size: 1rem; font-weight: 750; font-variant-numeric: tabular-nums; }
.character-detail-block { border: 1px solid var(--df-border-soft); border-radius: var(--df-radius-md, 9px); background: color-mix(in srgb, var(--df-surface-2, var(--df-surface-1)) 88%, transparent); }
.character-detail-block > summary { display: flex; align-items: center; gap: 7px; padding: 8px 10px; color: var(--df-text); cursor: pointer; font-size: .8rem; font-weight: 700; list-style: none; }
.character-detail-block > summary > span { margin-right: auto; }
.character-detail-block > summary::-webkit-details-marker { display: none; }
.detail-count-badge { padding: 1px 7px; border-radius: 999px; background: var(--df-surface-3); color: var(--df-text-secondary); font-size: .68rem; font-weight: 700; font-variant-numeric: tabular-nums; }
.character-detail-block > .chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0 10px 10px;
}
.character-detail-block > .item-groups { padding: 0 10px 10px; }
.skill-val {
  color: var(--df-accent-strong);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.item-groups { display: grid; gap: 8px; }
.item-group { display: grid; gap: 5px; }
.item-label { color: var(--df-text-muted); font-size: .69rem; font-weight: 750; letter-spacing: .05em; text-transform: uppercase; }
.item-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.item-chip, .character-detail-block .chips > span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-height: 27px;
  max-width: 100%;
  padding: 4px 8px;
  border: 1px solid var(--df-border-soft);
  border-radius: 6px;
  background: linear-gradient(145deg, color-mix(in srgb, var(--df-surface-3) 58%, transparent), var(--df-surface-1));
  color: var(--df-text-secondary);
  font-size: .76rem;
  line-height: 1.25;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.item-chip.rarity-common, .item-rarity-tag.rarity-common { --rarity-color: var(--df-text-muted); }
.item-chip.rarity-uncommon, .item-rarity-tag.rarity-uncommon { --rarity-color: var(--df-success); }
.item-chip.rarity-rare, .item-rarity-tag.rarity-rare { --rarity-color: var(--df-interactive); }
.item-chip.rarity-very_rare, .item-rarity-tag.rarity-very_rare { --rarity-color: color-mix(in srgb, var(--df-interactive) 55%, var(--df-danger)); }
.item-chip.rarity-legendary, .item-rarity-tag.rarity-legendary { --rarity-color: var(--df-warning); }
.item-chip.rarity-artifact, .item-rarity-tag.rarity-artifact { --rarity-color: var(--df-danger); }
.item-chip[class*="rarity-"] {
  border-color: color-mix(in srgb, var(--rarity-color, var(--df-text-muted)) 55%, var(--df-border-soft));
  background: linear-gradient(145deg, color-mix(in srgb, var(--rarity-color, var(--df-text-muted)) 16%, var(--df-surface-2)), var(--df-surface-1));
  color: var(--df-text);
}
.item-rarity-tag, .item-attunement-tag {
  display: inline-flex;
  align-items: center;
  margin-left: 5px;
  padding: 1px 6px;
  border: 1px solid var(--df-border-soft);
  border-radius: 999px;
  background: var(--df-surface-3);
  color: var(--df-text-secondary);
  font-size: .66rem;
  font-weight: 700;
  vertical-align: middle;
}
.item-rarity-tag {
  border-color: color-mix(in srgb, var(--rarity-color, var(--df-text-muted)) 55%, var(--df-border-soft));
  background: color-mix(in srgb, var(--rarity-color, var(--df-text-muted)) 12%, transparent);
  color: var(--rarity-color, var(--df-text-muted));
}
.item-attunement-tag.attunement-attuned {
  border-color: color-mix(in srgb, var(--df-success) 55%, var(--df-border-soft));
  background: color-mix(in srgb, var(--df-success) 12%, transparent);
  color: var(--df-success);
}
.item-attunement-tag.attunement-pending {
  border-color: color-mix(in srgb, var(--df-warning) 55%, var(--df-border-soft));
  background: color-mix(in srgb, var(--df-warning) 12%, transparent);
  color: var(--df-warning);
}
.item-more-count { color: var(--df-text-muted); font-size: .72rem; align-self: center; }
.item-empty { margin: 0; color: var(--df-text-muted); font-size: .78rem; }
.item-view-all {
  display: inline-flex;
  align-items: center;
  width: fit-content;
  min-height: 0;
  margin: 0 10px 10px;
  padding: 4px 9px;
  border: 1px solid color-mix(in srgb, var(--df-accent) 28%, var(--df-border-soft));
  border-radius: 6px;
  background: color-mix(in srgb, var(--df-accent) 10%, transparent);
  color: var(--df-accent-strong, var(--df-accent));
  font-size: .74rem;
  font-weight: 600;
  cursor: pointer;
}
.item-view-all:hover {
  border-color: var(--df-accent);
  background: color-mix(in srgb, var(--df-accent) 18%, transparent);
}
.item-groups .item-view-all {
  margin: 2px 0 0;
}
.level-up-notice{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:4px 0;padding:8px 10px;border:1px solid color-mix(in srgb,var(--df-warning) 50%,var(--df-border-soft));border-radius:var(--df-radius-md);background:color-mix(in srgb,var(--df-warning) 12%,var(--df-surface-2))}
.level-up-copy{display:inline-flex;align-items:center;gap:6px;color:var(--df-warning);font-size:12px;font-weight:600;line-height:1.3}
.level-up-notice button{padding:3px 10px;font-size:12px;white-space:nowrap}
.character-center-trigger{display:flex;align-items:center;justify-content:center;gap:7px;width:100%;min-height:38px;margin:4px 0;padding:8px 12px;border:1px solid color-mix(in srgb,var(--df-accent) 55%,var(--df-border-soft));border-radius:var(--df-radius-md);background:linear-gradient(180deg,color-mix(in srgb,var(--df-accent) 18%,transparent),color-mix(in srgb,var(--df-accent) 7%,transparent));color:var(--df-accent-strong);font-weight:700;cursor:pointer;transition:background .16s ease,border-color .16s ease}
.character-center-trigger:hover{border-color:var(--df-accent-strong);background:color-mix(in srgb,var(--df-accent) 24%,transparent)}
.skill-detail-list {
  flex-direction: column;
  align-items: stretch;
}
.skill-detail-meta {
  flex-basis: 100%;
  white-space: pre-line;
}
@media (max-width: 560px) {
  .character { padding: 10px; }
  .character-vitals { grid-template-columns: 1fr; }
  .hp, .stat-row { grid-column: 1; }
  .hpbar { grid-column: 1; }
  .character-attributes, .character-specials { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
