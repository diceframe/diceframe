<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { KeyRound, RotateCcw } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import PlayerRollPreference from '@/features/play/dice/PlayerRollPreference.vue'
import DfField from '@/components/ui/DfField.vue'
import DfInput from '@/components/ui/DfInput.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfSwitch from '@/components/ui/DfSwitch.vue'
import GmStyleEditor, { type GmStyleValue } from '@/components/common/GmStyleEditor.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useNarrativeHighlightPref } from '@/lib/narrativeHighlight'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = withDefaults(defineProps<{
  open: boolean
  gameKey: string
  isGm: boolean
  readonly?: boolean
  solo?: boolean
  hasAi?: boolean
}>(), {
  readonly: false,
})

const emit = defineEmits<{
  'update:open': [value: boolean]
  refresh: []
  'open-room-password': []
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const { enabled: narrativeHighlight, setEnabled: setNarrativeHighlight } = useNarrativeHighlightPref()

const canManageServerPrefs = computed(() => props.isGm && !props.readonly)
const prefs = ref<Record<string, unknown>>({})
const pushSupported = ref(false)
const canSaveDefaults = ref(false)
const contextTrace = ref<Record<string, unknown> | null>(null)
const busy = ref(false)
const applyingDefaults = ref(false)

function currentGmStyle(): GmStyleValue | null {
  const raw = prefs.value.gm_style_override
  if (!raw || typeof raw !== 'object') return null
  const rec = raw as Record<string, unknown>
  return {
    tone: String(rec.tone || ''),
    verbosity: rec.verbosity === 'brief' || rec.verbosity === 'detailed' ? rec.verbosity : 'normal',
    pace: rec.pace === 'slow' || rec.pace === 'fast' ? rec.pace : 'normal',
    custom_instructions: String(rec.custom_instructions || ''),
  }
}

function setGmStyleOverride(val: GmStyleValue | null) {
  prefs.value = { ...prefs.value, gm_style_override: val }
}

function prefString(key: string): string {
  const value = prefs.value[key]
  return typeof value === 'string' || typeof value === 'number' ? String(value) : ''
}

function setPref(key: string, value: string | number | boolean) {
  prefs.value = { ...prefs.value, [key]: value }
}

function setLuckTimeout(value: string | number) {
  const num = Number(value)
  if (value === '' || !Number.isFinite(num)) {
    prefs.value = { ...prefs.value, luck_timeout_seconds: 0 }
    return
  }
  prefs.value = { ...prefs.value, luck_timeout_seconds: Math.max(0, Math.min(3600, Math.round(num))) }
}

async function loadPrefs() {
  if (!props.gameKey || !canManageServerPrefs.value) {
    prefs.value = {}
    pushSupported.value = false
    canSaveDefaults.value = false
    contextTrace.value = null
    return
  }
  try {
    const [prefRes, ctRes] = await Promise.all([
      gamesApi.preferencesGet(props.gameKey).catch(() => ({ preferences: {}, push_supported: false, can_save_defaults: false })),
      gamesApi.contextTrace(props.gameKey).catch(() => ({ trace: null })),
    ])
    prefs.value = prefRes.preferences && typeof prefRes.preferences === 'object' ? { ...prefRes.preferences } : {}
    pushSupported.value = Boolean(prefRes.push_supported)
    canSaveDefaults.value = Boolean(prefRes.can_save_defaults)
    contextTrace.value = ctRes.trace || null
  } catch { /* ignore */ }
}

async function savePreferences() {
  if (!props.gameKey || !canManageServerPrefs.value || busy.value) return
  busy.value = true
  try {
    const payload: Record<string, unknown> = { ...prefs.value }
    if ('luck_timeout_seconds' in payload) {
      const raw = Number(payload.luck_timeout_seconds)
      payload.luck_timeout_seconds = Number.isFinite(raw) ? Math.max(0, Math.min(3600, Math.round(raw))) : 0
    }
    await gamesApi.preferencesSave(props.gameKey, payload)
    toast.success(t('saved'))
    emit('refresh')
    emit('update:open', false)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function applyGlobalDefaults() {
  if (!props.gameKey || !canManageServerPrefs.value || !canSaveDefaults.value || applyingDefaults.value || busy.value) return
  applyingDefaults.value = true
  try {
    await gamesApi.preferencesApplyDefaults(props.gameKey)
    await loadPrefs()
    toast.success(t('applyGameDefaultsApplied'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    applyingDefaults.value = false
  }
}

watch(() => [props.open, canManageServerPrefs.value] as const, ([isOpen]) => { if (isOpen) void loadPrefs() })
</script>

<template>
  <DfModal :open="open" :title="t('tabSessionPrefs')" width="max-w-xl" @close="emit('update:open', false)">
    <div class="space-y-4">
      <div v-if="canManageServerPrefs" class="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <DfField for-id="play-pref-narrative-perspective" :label="t('narrativePerspectiveLabel')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              size="md"
              class="text-[16px] sm:text-xs"
              :model-value="prefString('narrative_perspective')"
              @update:model-value="setPref('narrative_perspective', $event)"
            >
              <option value="auto">{{ t('perspectiveAuto') }}</option>
              <option value="immersive">{{ t('perspectiveImmersive') }}</option>
              <option value="third_person">{{ t('perspectiveThird') }}</option>
            </DfSelect>
          </template>
        </DfField>
        <DfField for-id="play-pref-dice-reveal-mode" :label="t('diceRevealMode')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              size="md"
              class="text-[16px] sm:text-xs"
              :model-value="prefString('dice_reveal_mode')"
              @update:model-value="setPref('dice_reveal_mode', $event)"
            >
              <option value="auto">{{ t('diceRevealAuto') }}</option>
              <option value="click">{{ t('diceRevealClick') }}</option>
            </DfSelect>
          </template>
        </DfField>
        <DfField for-id="play-pref-story-mode" :label="t('storyModeLabel')" class="space-y-1">
          <template #default="{ id }">
            <DfSelect
              :id="id"
              size="md"
              class="text-[16px] sm:text-xs"
              :model-value="prefString('story_mode')"
              @update:model-value="setPref('story_mode', $event)"
            >
              <option value="prose">{{ t('storyModeProse') }}</option>
              <option value="dialogue">{{ t('storyModeDialogue') }}</option>
            </DfSelect>
          </template>
        </DfField>
      </div>

      <PlayerRollPreference
        v-if="canManageServerPrefs && solo"
        :model-value="prefString('player_roll_mode') || 'off'"
        :has-ai="Boolean(hasAi)"
        @update:model-value="setPref('player_roll_mode', $event)"
      />

      <!-- Local Reading Preference: Narrative Inline Highlighting -->
      <div class="flex items-center justify-between gap-3" :class="canManageServerPrefs ? 'pt-3 border-t border-[var(--border-subtle)]' : ''">
        <div>
          <span class="block text-xs font-semibold text-[var(--text-secondary)]">{{ t('narrativeHighlightLabel') }}</span>
          <p class="text-[11px] text-[var(--text-muted)]">{{ t('narrativeHighlightHint') }}</p>
        </div>
        <DfSwitch
          :model-value="narrativeHighlight"
          :label="t('narrativeHighlightLabel')"
          @update:model-value="setNarrativeHighlight($event)"
        />
      </div>

      <!-- GM-only Narration Style, Check/Action Switches & Room Password -->
      <div v-if="canManageServerPrefs" class="pt-3 border-t border-[var(--border-subtle)] space-y-3">
        <div class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/45 p-3.5 space-y-2">
          <strong class="block text-xs font-semibold text-[var(--accent-strong)]">{{ t('gmStyleSectionTitle') }}</strong>
          <GmStyleEditor
            :model-value="currentGmStyle()"
            allow-inherit
            id-prefix="play-pref-gm-style"
            @update:model-value="setGmStyleOverride"
          />
        </div>
        <div class="flex items-center justify-between gap-3">
          <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('quickActionsSuggestions') }}</span>
          <DfSwitch
            :model-value="prefs.quick_actions_enabled !== false"
            :label="t('quickActionsSuggestions')"
            @update:model-value="setPref('quick_actions_enabled', $event)"
          />
        </div>
        <div class="flex items-center justify-between gap-3">
          <div class="min-w-0">
            <label for="play-pref-luck-timeout" class="block text-xs font-semibold text-[var(--text-secondary)]">{{ t('luckTimeoutFieldLabel') }}</label>
            <p class="text-[11px] text-[var(--text-muted)]">{{ t('luckTimeoutPlaceholder') }}</p>
          </div>
          <div class="w-28 shrink-0">
            <DfInput
              id="play-pref-luck-timeout"
              type="number"
              min="0"
              max="3600"
              class="h-8 rounded-lg px-2 text-center font-mono text-[16px] sm:text-xs"
              :model-value="Number(prefs.luck_timeout_seconds ?? 60)"
              @update:model-value="setLuckTimeout($event)"
            />
          </div>
        </div>
        <template v-if="pushSupported">
          <div class="flex items-center justify-between gap-3">
            <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('pushRoll') }}</span>
            <DfSwitch
              :model-value="prefs.push_enabled !== false"
              :label="t('pushRoll')"
              @update:model-value="setPref('push_enabled', $event)"
            />
          </div>
          <div class="flex items-center justify-between gap-3">
            <div>
              <span class="block text-xs font-semibold text-[var(--text-secondary)]">{{ t('pushQuickConfirm') }}</span>
              <p class="text-[11px] text-[var(--text-muted)]">{{ t('pushQuickConfirmHint') }}</p>
            </div>
            <DfSwitch :model-value="prefs.push_quick_confirm !== false" :label="t('pushQuickConfirm')" @update:model-value="setPref('push_quick_confirm', $event)" />
          </div>
        </template>
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('roomPassword') }}</span>
          <DfButton size="xs" variant="outline" @click="emit('update:open', false); emit('open-room-password')">
            <KeyRound class="h-3.5 w-3.5" />
            <span>{{ t('roomPassword') }}</span>
          </DfButton>
        </div>
      </div>

      <div v-if="canManageServerPrefs && contextTrace" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3.5 space-y-2 text-xs">
        <div class="flex items-center justify-between font-semibold text-[var(--accent-strong)]">
          <span>{{ t('contextTraceTitle') }}</span>
          <span class="font-mono">{{ contextTrace.prompt_tokens || 0 }} / {{ contextTrace.limit_tokens || 0 }} tokens</span>
        </div>
        <div v-if="Array.isArray(contextTrace.sections)" class="flex flex-wrap gap-1.5">
          <span
            v-for="(sec, idx) in (contextTrace.sections as Array<Record<string, unknown>>)"
            :key="idx"
            class="px-2 py-0.5 rounded bg-[var(--bg-surface-1)] border border-[var(--border-subtle)] font-mono text-[11px] text-[var(--text-secondary)]"
          >
            {{ sec.id }}: {{ sec.tokens }}t
          </span>
        </div>
      </div>
    </div>

    <template #footer>
      <DfButton
        v-if="canManageServerPrefs && canSaveDefaults"
        variant="outline"
        :loading="applyingDefaults"
        :disabled="busy"
        data-testid="play-prefs-apply-defaults"
        @click="applyGlobalDefaults"
      >
        <RotateCcw class="h-3.5 w-3.5" />
        <span>{{ t('applyGameDefaults') }}</span>
      </DfButton>
      <DfButton variant="ghost" @click="emit('update:open', false)">{{ t('close') }}</DfButton>
      <DfButton v-if="canManageServerPrefs" variant="primary" :loading="busy" :disabled="applyingDefaults" @click="savePreferences">{{ t('saveAction') }}</DfButton>
    </template>
  </DfModal>
</template>
