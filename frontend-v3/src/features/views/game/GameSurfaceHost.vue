<script setup lang="ts">
import { ref } from 'vue'
import { errorMessage } from '@/api/client'
import { rulesetsApi } from '@/features/rulesets/api'
import { intentId } from '@/lib/intentId'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { surfaceComponent } from '../surfaceRegistry'
import type { ViewActionPayload } from '../types'
import { bumpGameViews } from './gameViewsBus'
import { useGameViews } from './useGameViews'

const props = defineProps<{
  gameKey: string
  surface: string
}>()

const emit = defineEmits<{
  updated: [response: unknown]
}>()

const { t } = useAppLocale()
const toast = useToastStore()
const busy = ref(false)
const { surfaces, refresh } = useGameViews(() => props.gameKey, props.surface)

const RESERVED_INTENT_ARGUMENT_KEYS = new Set([
  'type', 'intent_id', 'action_id', 'expected_version', 'submitted_by',
  'preview', 'entropy', 'entropy_source',
])

function cleanIntentArguments(raw: unknown): Record<string, unknown> {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {}
  const out: Record<string, unknown> = {}
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (!RESERVED_INTENT_ARGUMENT_KEYS.has(key)) out[key] = value
  }
  return out
}

function toIntent(payload: ViewActionPayload): Record<string, unknown> | null {
  if ('type' in payload && payload.type === 'mechanics.action') {
    if (!payload.action) return null
    return {
      type: 'mechanics.action',
      action: payload.action,
      params: payload.params || {},
      action_id: intentId(),
    }
  }
  if ('type' in payload && payload.type === 'intent') {
    if (!payload.name) return null
    return { ...cleanIntentArguments(payload.arguments), type: payload.name }
  }
  if ('name' in payload && payload.name) {
    return { ...cleanIntentArguments(payload.arguments), type: payload.name }
  }
  return null
}

async function submitAction(payload: ViewActionPayload) {
  const gameKey = String(props.gameKey || '')
  const intent = toIntent(payload)
  if (!gameKey || !intent || busy.value) return
  busy.value = true
  try {
    const res = await rulesetsApi.submitIntent(gameKey, intent)
    if (String(props.gameKey || '') !== gameKey) return
    if (res?.ok === false) {
      toast.error(String(res.error || t('views.actionFailed')))
      return
    }
    emit('updated', res)
    bumpGameViews(gameKey)
    await refresh()
  } catch (err) {
    if (String(props.gameKey || '') === gameKey) {
      toast.error(errorMessage(err) || t('views.actionFailed'))
    }
  } finally {
    busy.value = false
  }
}

function onDiagnostic(code: string) {
  if (code) console.debug('[views]', code)
}
</script>

<template>
  <div v-if="surfaces.length" class="space-y-2">
    <component
      :is="surfaceComponent(item.surface)"
      v-for="item in surfaces"
      :key="`${item.module_id || ''}:${item.surface}:${item.view_id}`"
      :projection="item"
      :busy="busy"
      @action="submitAction"
      @diagnostic="onDiagnostic"
    />
  </div>
</template>
