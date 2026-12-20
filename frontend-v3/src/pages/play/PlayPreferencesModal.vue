<script setup lang="ts">
import { ref, watch } from 'vue'
import { KeyRound } from 'lucide-vue-next'
import DfModal from '@/components/ui/DfModal.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfInput from '@/components/ui/DfInput.vue'
import { gamesApi } from '@/api/endpoints'
import { errorMessage } from '@/api/client'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'

const props = defineProps<{
  open: boolean
  gameKey: string
  isGm: boolean
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  refresh: []
  'open-room-password': []
}>()

const { t } = useAppLocale()
const toast = useToastStore()

const prefs = ref<Record<string, unknown>>({})
const contextTrace = ref<Record<string, unknown> | null>(null)
const gmCmdInput = ref('')
const busy = ref(false)

async function loadPrefs() {
  if (!props.gameKey) return
  try {
    const [prefRes, ctRes] = await Promise.all([
      gamesApi.preferencesGet(props.gameKey).catch(() => ({ preferences: {} })),
      props.isGm ? gamesApi.contextTrace(props.gameKey).catch(() => ({ trace: null })) : Promise.resolve({ trace: null }),
    ])
    prefs.value = prefRes.preferences && typeof prefRes.preferences === 'object' ? { ...prefRes.preferences } : {}
    contextTrace.value = ctRes.trace || null
  } catch { /* ignore */ }
}

async function savePreferences() {
  if (!props.gameKey || busy.value) return
  busy.value = true
  try {
    await gamesApi.preferencesSave(props.gameKey, prefs.value)
    toast.success(t('settingsSaved'))
    emit('refresh')
    emit('update:open', false)
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

async function runGmCommand() {
  if (!props.isGm || !gmCmdInput.value.trim() || busy.value) return
  busy.value = true
  try {
    await gamesApi.gmCommand(props.gameKey, gmCmdInput.value.trim())
    gmCmdInput.value = ''
    toast.success(t('settingsSaved'))
    emit('refresh')
  } catch (err) {
    toast.error(errorMessage(err))
  } finally {
    busy.value = false
  }
}

watch(() => props.open, (isOpen) => { if (isOpen) void loadPrefs() })
</script>

<template>
  <DfModal :open="open" :title="t('tabSessionPrefs')" width="max-w-xl" @close="emit('update:open', false)">
    <div class="space-y-4">
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('narrativePerspectiveLabel') }}</label>
          <select v-model="prefs.narrative_perspective" class="h-10 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)] outline-none">
            <option value="auto">{{ t('perspectiveAuto') }}</option>
            <option value="immersive">{{ t('perspectiveImmersive') }}</option>
            <option value="third_person">{{ t('perspectiveThird') }}</option>
          </select>
        </div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('diceRevealMode') }}</label>
          <select v-model="prefs.dice_reveal_mode" class="h-10 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)] outline-none">
            <option value="auto">{{ t('diceRevealAuto') }}</option>
            <option value="click">{{ t('diceRevealClick') }}</option>
          </select>
        </div>
        <div class="space-y-1">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('storyModeLabel') }}</label>
          <select v-model="prefs.story_mode" class="h-10 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-xs text-[var(--text-primary)] outline-none">
            <option value="prose">{{ t('storyModeProse') }}</option>
            <option value="dialogue">{{ t('storyModeDialogue') }}</option>
          </select>
        </div>
      </div>

      <!-- GM-only Room Password & Console Command Line -->
      <div v-if="isGm" class="pt-3 border-t border-[var(--border-subtle)] space-y-3">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('roomPassword') }}</span>
          <DfButton size="xs" variant="outline" @click="emit('update:open', false); emit('open-room-password')">
            <KeyRound class="h-3.5 w-3.5" />
            <span>{{ t('roomPassword') }}</span>
          </DfButton>
        </div>
        <div class="space-y-1.5">
          <label class="text-xs font-semibold text-[var(--text-secondary)]">{{ t('gmWorkbench') }}</label>
          <div class="flex gap-2">
            <DfInput v-model="gmCmdInput" :placeholder="t('gmCommandPlaceholder')" @keydown.enter.prevent="runGmCommand" />
            <DfButton size="md" variant="outline" :loading="busy" :disabled="!gmCmdInput.trim()" @click="runGmCommand">
              {{ t('gmCommandRun') }}
            </DfButton>
          </div>
        </div>
      </div>

      <div v-if="isGm && contextTrace" class="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)]/65 p-3.5 space-y-2 text-xs">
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
      <DfButton variant="ghost" @click="emit('update:open', false)">{{ t('close') }}</DfButton>
      <DfButton variant="primary" :loading="busy" @click="savePreferences">{{ t('saveAction') }}</DfButton>
    </template>
  </DfModal>
</template>
