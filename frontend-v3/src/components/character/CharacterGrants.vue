<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Dices, ChevronDown } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'
import { rollDiceFormula } from '@/pages/characters/characterSchemaHelper'
import type { CharacterFormDraft, RuleAttrSpec } from './CharacterSheetForm.vue'

/** A grant record as authored in the rule template (see rt-grant-schema.md). */
interface Grant {
  type: string
  params: Record<string, unknown>
  source: string
  label?: string
  options?: Grant[] // choice-of-n only
}

/** A grant tied to the origin entry that issues it. */
interface GrantItem extends Grant {
  id: string // `${row}:${entryName}:${index}`
  row: string // home_worlds | birthrights | lure_of_the_void | trials_and_travails | motivations
  entry: string // the picked tile name
}

type ResolutionKind = 'choice' | 'descriptor' | 'levelup' | 'points'

interface Resolution {
  grant: GrantItem // the grant being resolved
  kind: ResolutionKind
  option?: Grant // chosen option (choice kind)
  family?: string
  governing?: string
  training?: string
  specialty?: string
  delta?: number
  skill?: string
}

const props = defineProps<{
  /** The origin_path chart from the rule template. */
  originPath?: Record<string, unknown>
  /** Rule attributes (characteristics) — used for governing lookups & clamping. */
  ruleAttributes?: RuleAttrSpec[]
  /** Skill base lookup ({base, formula} per skill). */
  skillBaseLookup?: Record<string, { base?: number; formula?: string }>
}>()
const draft = defineModel<CharacterFormDraft>({ required: true })
const emit = defineEmits<{
  /** Fired whenever a grant is resolved and applied to the draft. */
  grantResolved: [grant: GrantItem]
}>()
const { t } = useAppLocale()

// ---------------------------------------------------------------------------
// Lookup helpers
// ---------------------------------------------------------------------------
const attrList = computed<RuleAttrSpec[]>(() => props.ruleAttributes ?? [])
const attrByKey = computed(() =>
  Object.fromEntries(attrList.value.map(a => [String(a.key), a])),
)
const attrByName = computed(() =>
  Object.fromEntries(
    attrList.value.map(a => [String(a.name ?? a.key).toLowerCase(), String(a.key)]),
  ),
)

const attrValue = (key: string): number =>
  Number(draft.value.attributes?.[key]) || 0

const clampAttr = (key: string, value: number): number => {
  const spec = attrByKey.value[key]
  const lo = Number(spec?.min ?? 1)
  const hi = Number(spec?.max ?? 99)
  return Math.max(lo, Math.min(hi, value))
}

const setAttr = (key: string, value: number) => {
  draft.value.attributes = { ...draft.value.attributes, [key]: value }
}

const skillExists = (name: string): boolean =>
  draft.value.skills.some(
    s => String(s.name).toLowerCase() === String(name).toLowerCase(),
  )

const addSkill = (name: string, value: number) => {
  if (skillExists(name)) return
  draft.value.skills = [...draft.value.skills, { name, value }]
}

// ---------------------------------------------------------------------------
// Grants issued by the currently picked origin tiles
// ---------------------------------------------------------------------------
const origin = computed(() => (draft.value.origin ?? {}) as Record<string, unknown>)
const picked = (row: string) => String(origin.value[row] ?? '')

const findEntry = (
  row: string,
  name: string,
): Record<string, unknown> | undefined => {
  const entries = ((props.originPath ?? {})[row] ?? []) as unknown[]
  return (entries as unknown[]).find(
    (e: unknown) =>
      e && String((e as Record<string, unknown>).name) === name,
  ) as Record<string, unknown> | undefined
}

/** Every grant issued by the currently picked origin tiles. */
const selectedGrants = computed<GrantItem[]>(() => {
  const out: GrantItem[] = []
  const rows: Array<[string, string]> = [
    ['home_worlds', 'home_world'],
    ['birthrights', 'birthright'],
    ['lure_of_the_void', 'lure_of_the_void'],
    ['trials_and_travails', 'trials_and_travails'],
    ['motivations', 'motivation'],
  ]
  for (const [row, originKey] of rows) {
    const name = picked(originKey)
    if (!name) continue
    const entry = findEntry(row, name)
    const grants = Array.isArray(entry?.grants) ? entry.grants : []
    grants.forEach((g, i) => {
      out.push({ ...g, id: `${row}:${name}:${i}`, row, entry: name })
    })
  }
  return out
})

// ---------------------------------------------------------------------------
// Resolution state
// ---------------------------------------------------------------------------
const applied = ref<Record<string, true>>({})
const active = ref<Resolution | null>(null) // grant currently being resolved

const pendingGrants = computed(() =>
  selectedGrants.value.filter(g => !applied.value[g.id]),
)

// Grant types that need the player to make a pick before they can be applied.
const INTERACTIVE_TYPES = new Set([
  'choice-of-n',
  'skill-descriptor',
  'skill-level-up',
  'points',
])

const isInteractive = (g: GrantItem) => INTERACTIVE_TYPES.has(g.type)

// ---------------------------------------------------------------------------
// Grant application
// ---------------------------------------------------------------------------
const grantAwards = ref<Array<{
  id: string
  type: string
  label: string
  result: unknown
}>>([])

function recordAward(g: GrantItem, label: string, result: unknown) {
  grantAwards.value.push({ id: g.id, type: g.type, label, result })
  emit('grantResolved', g)
}

function applySkillGrant(g: GrantItem, name: string, value: number) {
  addSkill(name, value)
  recordAward(g, `Skill: ${name}`, { name, value })
}

function applyCharacteristicMod(g: GrantItem) {
  const { characteristic, delta, choices } = g.params as Record<string, unknown>
  // "choices" = "+3 WP or Ag" style — requires a pick; not auto-applied here.
  if (choices && Array.isArray(choices)) return
  const key = String(characteristic).toLowerCase()
  const deltaNum = Number(delta ?? 0)
  if (!key || !(key in attrByKey.value)) return
  setAttr(key, clampAttr(key, attrValue(key) + deltaNum))
  recordAward(g, `Characteristic ${key.toUpperCase()} ${deltaNum >= 0 ? '+' : ''}${deltaNum}`, {
    key,
    delta: deltaNum,
  })
}

function applyWoundsMod(g: GrantItem) {
  const { delta, formula } = g.params as Record<string, unknown>
  let amount: number
  if (formula != null) amount = rollDiceFormula(String(formula)) ?? 0
  else amount = Number(delta ?? 0)
  const current = Number(draft.value.hp ?? 0)
  draft.value.hp = current + amount
  draft.value.max_hp = draft.value.hp
  recordAward(g, `Wounds ${amount >= 0 ? '+' : ''}${amount}`, { delta: amount })
}

function applyFateMod(g: GrantItem) {
  const { delta, band } = g.params as Record<string, unknown>
  const amount = band != null ? 0 : Number(delta ?? 0)
  recordAward(g, `Fate ${amount >= 0 ? '+' : ''}${amount}`, { delta: amount, band })
}

function applyPoints(g: GrantItem) {
  const { resource, amount } = g.params as Record<string, unknown>
  const rolled = amount != null ? rollDiceFormula(String(amount)) ?? 0 : 0
  recordAward(
    g,
    `${String(resource).toUpperCase()} +${rolled}`,
    { resource, amount: String(amount), rolled },
  )
}

function applyTalent(g: GrantItem) {
  const { name } = g.params as Record<string, unknown>
  recordAward(g, `Talent: ${String(name)}`, { name })
}

function applyTrait(g: GrantItem) {
  const { name } = g.params as Record<string, unknown>
  recordAward(g, `Trait: ${String(name)}`, { name })
}

function applyContact(g: GrantItem) {
  const { kind, subject } = g.params as Record<string, unknown>
  recordAward(g, `Contact: ${String(kind)} ${String(subject)}`, { kind, subject })
}

function applyXp(g: GrantItem) {
  const { amount } = g.params as Record<string, unknown>
  recordAward(
    g,
    `XP ${Number(amount ?? 0) >= 0 ? '+' : ''}${amount}`,
    { amount },
  )
}

function applyProfitFactorMod(g: GrantItem) {
  const { delta } = g.params as Record<string, unknown>
  recordAward(
    g,
    `Profit Factor ${Number(delta ?? 0) >= 0 ? '+' : ''}${delta}`,
    { delta },
  )
}

function applyGrantItem(g: GrantItem) {
  switch (g.type) {
    case 'skill-fixed': {
      const { name, training, governing } = g.params as Record<string, unknown>
      const gov = String(governing ?? 'int')
      const value =
        training === 'trained'
          ? attrValue(attrByName.value[gov.toLowerCase()] ?? gov.toLowerCase())
          : 0
      applySkillGrant(g, String(name), value)
      break
    }
    case 'talent': applyTalent(g); break
    case 'trait': applyTrait(g); break
    case 'contact': applyContact(g); break
    case 'characteristic-mod': applyCharacteristicMod(g); break
    case 'wounds-mod': applyWoundsMod(g); break
    case 'fate-mod': applyFateMod(g); break
    case 'profit-factor-mod': applyProfitFactorMod(g); break
    case 'xp': applyXp(g); break
    case 'gear':
    case 'table-roll':
    case 'situational-mod':
    case 'behavioral':
      recordAward(g, g.label ?? g.type, { ...g.params })
      break
    default:
      recordAward(g, g.label ?? g.type, { ...g.params })
  }
}

// Auto-apply non-interactive grants as soon as they become pending.
watch(
  pendingGrants,
  (list) => {
    for (const g of list) {
      if (!applied.value[g.id] && !isInteractive(g)) {
        applyGrantItem(g)
        applied.value[g.id] = true
      }
    }
  },
  { immediate: true },
)

// ---------------------------------------------------------------------------
// Interactive resolution
// ---------------------------------------------------------------------------
const optionLabel = (opt: Grant): string => {
  const { type, params } = opt
  switch (type) {
    case 'skill-descriptor':
      return `Add ${String((params as any).family ?? '')} specialty`
    case 'skill-level-up':
      return `Increase a ${String((params as any).family ?? '')} skill`
    case 'talent':
      return `Gain Talent: ${String((params as any).name ?? '')}`
    case 'trait':
      return `Gain Trait: ${String((params as any).name ?? '')}`
    default:
      return opt.label ?? `${type}`
  }
}

/** Begin resolving a grant interactively. */
function startResolution(g: GrantItem, kind: ResolutionKind) {
  const base: Resolution = { grant: g, kind }
  // descriptor/levelup values come from the chosen option (set in pickOption),
  // not from g.params — choice-of-n parents carry no params of their own.
  if (kind === 'descriptor') {
    base.family = ''
    base.governing = 'int'
    base.training = 'trained'
    base.specialty = ''
  }
  if (kind === 'levelup') {
    base.family = ''
    base.delta = 1
    base.skill = ''
  }
  active.value = base
}

function cancelResolution() {
  active.value = null
}

/** A choice-of-n option was picked from the pending list. */
function pickOption(g: GrantItem, opt: Grant) {
  const { type } = opt
  if (type === 'skill-descriptor') {
    startResolution(g, 'descriptor')
    const a = active.value!
    a.family = String((opt.params as any).family ?? '')
    a.governing = String((opt.params as any).governing ?? 'int')
    a.training = String((opt.params as any).training ?? 'trained')
    a.specialty = ''
    return
  }
  if (type === 'skill-level-up') {
    startResolution(g, 'levelup')
    const a = active.value!
    a.family = String((opt.params as any).family ?? '')
    a.delta = Number((opt.params as any).delta ?? 1)
    a.skill = ''
    return
  }
  // Non-interactive option: apply it and close out the choice-of-n.
  applyGrantItem({
    id: `sub:${g.id}`,
    type,
    params: opt.params ?? {},
    source: String(opt.source ?? ''),
    row: g.row,
    entry: g.entry,
  } as GrantItem)
  applied.value[g.id] = true
  active.value = null
}

/** Finish a skill-descriptor resolution: add the skill. */
function finishDescriptor() {
  if (!active.value || active.value.kind !== 'descriptor') return
  const { specialty, family, governing, training } = active.value
  if (!specialty?.trim()) return
  const name = `${family} (${specialty})`
  const govKey =
    attrByName.value[(governing ?? '').toLowerCase()] ??
    (governing ?? '').toLowerCase() ??
    'int'
  const value = training === 'trained' ? attrValue(govKey) : 0
  applySkillGrant(active.value.grant, name, value)
  applied.value[active.value.grant.id] = true
  active.value = null
}

/** Finish a skill-level-up resolution: increase the chosen skill. */
function finishLevelUp() {
  if (!active.value || active.value.kind !== 'levelup') return
  const { skill, delta } = active.value
  if (!skill) return
  const sk = draft.value.skills.find(s => String(s.name) === skill)
  if (!sk) return
  sk.value = (Number(sk.value) || 0) + (delta ?? 1)
  applyGrantItem({
    id: `sub:${active.value.grant.id}`,
    type: 'skill-level-up',
    params: { family: active.value.family, delta: active.value.delta },
    source: '',
    row: active.value.grant.row,
    entry: active.value.grant.entry,
  } as GrantItem)
  applied.value[active.value.grant.id] = true
  active.value = null
}

/** Roll the points grant and close it out. */
function rollPoints() {
  if (!active.value || active.value.kind !== 'points') return
  applyPoints(active.value.grant)
  applied.value[active.value.grant.id] = true
  active.value = null
}

// ---------------------------------------------------------------------------
// Rendering helpers
// ---------------------------------------------------------------------------
const grantTitle = (g: GrantItem) => g.label ?? g.type
const grantSource = (g: GrantItem) => (g.source ? `— ${g.source}` : '')
const skillsOfFamily = (family: string) =>
  draft.value.skills.filter(s => String(s.name).startsWith(family))

</script><template>
  <!-- Pending grant list (shown when no interactive resolution is in flight). -->
  <section
    v-if="pendingGrants.length && !active"
    class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/50 p-3.5 space-y-2.5"
  >
    <div class="flex items-start justify-between gap-2">
      <strong class="font-semibold text-[var(--text-primary)]">
        {{ t('originGrants') }}
      </strong>
      <span class="text-[10px] leading-4 text-[var(--text-muted)] text-right max-w-[60%]">
        Grants issued by the traced Origin Path tiles. Interactive picks apply to the sheet.
      </span>
    </div>

    <div
      v-for="g in pendingGrants"
      :key="g.id"
      class="rounded-lg border border-[var(--border-subtle)] p-2.5 bg-[var(--bg-surface-1)]/30"
    >
      <div class="flex items-start justify-between gap-2 mb-1">
        <span class="font-semibold text-[var(--text-primary)] text-sm">
          {{ grantTitle(g) }}
        </span>
        <span v-if="g.source" class="text-[10px] text-[var(--text-muted)] italic">
          {{ grantSource(g) }}
        </span>
      </div>

      <!-- choice-of-n: pick one option. -->
      <div v-if="g.type === 'choice-of-n'">
        <p class="text-[10px] text-[var(--text-muted)] mb-2">
          {{ t('originChoices') }}
        </p>
        <div class="space-y-1">
          <button
            v-for="(opt, idx) in (g.options ?? [])"
            :key="idx"
            type="button"
            class="w-full text-left px-2 py-1.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] text-xs text-[var(--text-secondary)] hover:bg-[var(--accent-soft)] hover:text-[var(--accent-strong)] transition-colors"
            @click="pickOption(g, opt)"
          >
            {{ optionLabel(opt) }}
          </button>
        </div>
      </div>

      <!-- skill-descriptor: resolve to pick a specialty. -->
      <div v-else-if="g.type === 'skill-descriptor'">
        <div class="flex items-center gap-2">
          <DfButton size="xs" @click="() => startResolution(g, 'descriptor')">
            {{ t('addSkill') }}
          </DfButton>
        </div>
      </div>

      <!-- skill-level-up: resolve to pick an existing skill. -->
      <div v-else-if="g.type === 'skill-level-up'">
        <div class="flex items-center gap-2">
          <DfButton size="xs" @click="() => startResolution(g, 'levelup')">
            {{ t('addSkill') }}
          </DfButton>
        </div>
      </div>

      <!-- points: roll the resource. -->
      <div v-else-if="g.type === 'points'">
        <div class="flex items-center gap-2">
          <DfButton size="xs" @click="() => { startResolution(g, 'points'); rollPoints() }">
            <Dices class="h-3 w-3" /> <span>{{ t('rollDice') }}</span>
          </DfButton>
          <span class="text-[10px] text-[var(--text-muted)]">
            {{ String((g.params as any).resource ?? '') }}
            {{ String((g.params as any).amount ?? '') }}
          </span>
        </div>
      </div>

      <!-- Auto-applied grants show as resolved entries. -->
      <div v-else class="text-[10px] text-[var(--text-muted)] mt-1">
        Applied: {{ grantTitle(g) }}
      </div>
    </div>
  </section>

  <!-- Interactive resolution overlay (a single grant being resolved). -->
  <section v-if="active" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/60 p-3.5 space-y-2.5">
    <div class="flex items-start justify-between gap-2">
      <strong class="font-semibold text-[var(--text-primary)] text-sm">
        {{ grantTitle(active.grant) }}
      </strong>
      <button
        type="button"
        class="h-6 w-6 rounded-lg border border-[var(--border-subtle)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
        @click="cancelResolution"
        :aria-label="t('close') ?? 'Close'"
      >
        <ChevronDown class="h-3 w-3" />
      </button>
    </div>
    <span v-if="active.grant.source" class="text-[10px] text-[var(--text-muted)] italic block mb-2">
      — {{ active.grant.source }}
    </span>

    <!-- descriptor: enter specialty. -->
    <div v-if="active.kind === 'descriptor'">
      <label class="text-xs font-semibold text-[var(--text-secondary)] block mb-1">
        {{ active.family }} — {{ t('skillName') }}
      </label>
      <DfInput
        v-model="active.specialty"
        :placeholder="t('skillName')"
        class="flex-1"
      />
      <div class="flex items-center gap-2 mt-2">
        <DfButton
          size="xs"
          :disabled="!active.specialty?.trim()"
          @click="finishDescriptor"
        >
          {{ t('addSkill') }}
        </DfButton>
        <DfButton size="xs" variant="outline" @click="cancelResolution">Cancel</DfButton>
      </div>
    </div>

    <!-- levelup: pick a skill. -->
    <div v-if="active.kind === 'levelup'">
      <label class="text-xs font-semibold text-[var(--text-secondary)] block mb-1">
        Increase which {{ active.family }} skill? (+{{ active.delta }})
      </label>
      <DfSelect
        v-model="active.skill"
        size="xs"
      >
        <option value="">{{ t('chooseClass') }}</option>
        <option
          v-for="sk in skillsOfFamily(active.family ?? '')"
          :key="sk.name"
          :value="sk.name"
        >{{ sk.name }} ({{ sk.value }})</option>
      </DfSelect>
      <div class="flex items-center gap-2 mt-2">
        <DfButton
          size="xs"
          :disabled="!active.skill"
          @click="finishLevelUp"
        >
          {{ t('addSkill') }}
        </DfButton>
        <DfButton size="xs" variant="outline" @click="cancelResolution">Cancel</DfButton>
      </div>
    </div>

    <!-- points: rolled. -->
    <div v-if="active.kind === 'points'">
      <span class="text-[10px] text-[var(--text-muted)]">
        Rolled {{ String((active.grant.params as any).resource ?? '') }}
        {{ String((active.grant.params as any).amount ?? '') }}
      </span>
      <DfButton size="xs" variant="outline" @click="cancelResolution">Done</DfButton>
    </div>
  </section>

  <!-- Grant award ledger (outcomes without a native draft field). -->
  <section v-if="grantAwards.length" class="mt-4">
    <div class="flex items-start justify-between gap-2 mb-2">
      <strong class="font-semibold text-[var(--text-primary)] text-sm">
        Grant results
      </strong>
      <span class="text-[10px] text-[var(--text-muted)]">Applied this session.</span>
    </div>
    <ul class="list-disc pl-4 space-y-1 text-xs text-[var(--text-secondary)]">
      <li v-for="a in grantAwards" :key="a.id">{{ a.label }}</li>
    </ul>
  </section>
</template>