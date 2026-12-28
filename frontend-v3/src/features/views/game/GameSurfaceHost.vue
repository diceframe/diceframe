<script setup lang="ts">
import { ref } from 'vue'
import { errorMessage } from '@/api/client'
import { rulesetsApi } from '@/features/rulesets/api'
import { intentId } from '@/lib/intentId'
import { useAppLocale } from '@/lib/i18n'
import { useToastStore } from '@/stores/useToastStore'
import { surfaceComponent } from '../surfaceRegistry'
import type { ViewActionPayload } from '../types'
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
    return { type: payload.name, ...(payload.arguments || {}) }
  }
  if ('name' in payload && payload.name) {
    return { type: payload.name, ...(payload.arguments || {}) }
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
    if (res?.ok === false) {
      toast.error(String(res.error || t('views.actionFailed')))
      return
    }
    emit('updated', res)
    await refresh()
  } catch (err) {
    toast.error(errorMessage(err) || t('views.actionFailed'))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div v-if="surfaces.length" class="space-y-2">
    <component
      :is="surfaceComponent(item.surface)"
      v-for="item in surfaces"
      :key="`${item.surface}:${item.view_id}`"
      :projection="item"
      @action="submitAction"
    />
  </div>
</template>
