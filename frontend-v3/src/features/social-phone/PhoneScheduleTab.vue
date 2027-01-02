<script setup lang="ts">
import { computed } from 'vue'
import { Calendar, CalendarPlus, Lock, MapPin, Navigation } from 'lucide-vue-next'
import type { PhoneContact, PhoneScheduleItem } from '@/api/modules/socialPhone'
import DfBadge from '@/components/ui/DfBadge.vue'
import DfButton from '@/components/ui/DfButton.vue'
import DfEmptyState from '@/components/ui/DfEmptyState.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import { useAppLocale } from '@/lib/i18n'

const selectedNpcKey = defineModel<string>('selectedNpcKey', { default: '' })

const props = withDefaults(defineProps<{
  contacts: PhoneContact[]
  schedule: Record<string, PhoneScheduleItem[]>
  generating?: boolean
}>(), {
  generating: false,
})

const emit = defineEmits<{
  generate: [npcKey: string]
  'meet-character': [payload: { npcKey: string; npcName: string; location: string; title: string }]
}>()

const { t } = useAppLocale()

const npcOptions = computed(() => props.contacts.map(c => ({
  value: c.npc_key,
  label: c.name,
})))

const activeContact = computed<PhoneContact | null>(() => {
  if (!props.contacts.length) return null
  return props.contacts.find(c => c.npc_key === selectedNpcKey.value) || props.contacts[0] || null
})

const activeItems = computed<PhoneScheduleItem[]>(() => {
  const contact = activeContact.value
  if (!contact) return []
  return props.schedule[contact.npc_key] || []
})

function onGenerate() {
  if (!activeContact.value || props.generating) return
  emit('generate', activeContact.value.npc_key)
}

function onMeet(item: PhoneScheduleItem) {
  if (!activeContact.value) return
  emit('meet-character', {
    npcKey: activeContact.value.npc_key,
    npcName: activeContact.value.name,
    location: item.location,
    title: item.title,
  })
}
</script>

<template>
  <DfEmptyState
    v-if="!contacts.length"
    :icon="Calendar"
    :title="t('socialPhone.scheduleEmptyContactsTitle')"
    :description="t('socialPhone.scheduleEmptyContactsDesc')"
  />

  <div v-else class="space-y-3.5">
    <div class="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/75 p-2.5">
      <DfSelect
        v-model="selectedNpcKey"
        size="sm"
        :options="npcOptions"
        :aria-label="t('socialPhone.scheduleSelectNpcLabel')"
        class="w-48"
        data-testid="phone-schedule-npc-select"
      />
      <DfButton
        size="sm"
        variant="accent-soft"
        :loading="generating"
        :disabled="!activeContact || generating"
        data-testid="phone-schedule-generate-btn"
        @click="onGenerate"
      >
        <CalendarPlus class="h-3.5 w-3.5" aria-hidden="true" />
        <span>{{ t('socialPhone.generateScheduleBtn') }}</span>
      </DfButton>
    </div>

    <DfEmptyState
      v-if="!activeItems.length"
      :icon="Calendar"
      :title="t('socialPhone.scheduleEmptyTitle')"
      :description="t('socialPhone.scheduleEmptyDesc')"
    >
      <template #action>
        <DfButton
          size="sm"
          variant="primary"
          :loading="generating"
          @click="onGenerate"
        >
          <CalendarPlus class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('socialPhone.generateScheduleBtn') }}</span>
        </DfButton>
      </template>
    </DfEmptyState>

    <div v-else class="space-y-2.5">
      <article
        v-for="item in activeItems"
        :key="item.id"
        :data-testid="`phone-schedule-item-${item.id}`"
        class="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)]/85 p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
      >
        <div class="flex items-start gap-3 min-w-0">
          <div class="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] text-[18px]">
            <span v-if="item.emoji" aria-hidden="true">{{ item.emoji }}</span>
            <Calendar v-else class="h-4 w-4 text-[var(--text-muted)]" aria-hidden="true" />
          </div>
          <div class="min-w-0 space-y-1">
            <div class="flex flex-wrap items-center gap-1.5">
              <DfBadge v-if="item.day_label" variant="accent" size="sm">
                {{ item.day_label }}
              </DfBadge>
              <DfBadge variant="neutral" size="sm">
                {{ item.start_time }} - {{ item.end_time }}
              </DfBadge>
              <DfBadge v-if="item.manual_locked" variant="warning" size="sm">
                <Lock class="h-2.5 w-2.5" aria-hidden="true" />
                <span>{{ t('socialPhone.scheduleLockedBadge') }}</span>
              </DfBadge>
            </div>
            <p class="text-[14.5px] font-semibold text-[var(--text-primary)] break-words">
              {{ item.title }}
            </p>
            <p v-if="item.location" class="inline-flex items-center gap-1 text-[12.5px] text-[var(--text-muted)]">
              <MapPin class="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{{ item.location }}</span>
            </p>
          </div>
        </div>

        <DfButton
          size="xs"
          variant="primary"
          class="shrink-0 self-start sm:self-center"
          :data-testid="`phone-meet-${item.id}`"
          @click="onMeet(item)"
        >
          <Navigation class="h-3.5 w-3.5" aria-hidden="true" />
          <span>{{ t('socialPhone.meetCharacterBtn') }}</span>
        </DfButton>
      </article>
    </div>
  </div>
</template>
