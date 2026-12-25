<script setup lang="ts">
import { computed, ref } from 'vue'
import { Users } from 'lucide-vue-next'
import DfButton from '@/components/ui/DfButton.vue'
import DfField from '@/components/ui/DfField.vue'
import DfPopover from '@/components/ui/DfPopover.vue'
import DfSelect from '@/components/ui/DfSelect.vue'
import DfTextarea from '@/components/ui/DfTextarea.vue'
import { useAppLocale } from '@/lib/i18n'

const props = defineProps<{ teammates: Array<{ user_id: string; character_name?: string }>; disabled?: boolean }>()
const emit = defineEmits<{ add: [text: string] }>()
const { t } = useAppLocale()
const open = ref(false)
const target = ref<string | number>('')
const request = ref('')
const names = computed(() => props.teammates.filter(seat => !target.value || seat.user_id === target.value)
  .map(seat => seat.character_name || seat.user_id))

function addRequest() {
  const text = request.value.trim()
  if (!text || !names.value.length || props.disabled) return
  emit('add', t('partyRequestAction', { names: names.value.join(t('partyRequestSeparator')), request: text }))
  request.value = ''
  open.value = false
}
</script>

<template>
  <DfPopover v-model:open="open" side="top" width="w-72 max-w-[calc(100vw-2rem)]" content-class="p-3 space-y-3">
    <template #trigger>
      <DfButton size="xs" variant="outline" :disabled="disabled">
        <Users class="h-4 w-4" aria-hidden="true" />
        {{ t('partyRequestTitle') }}
      </DfButton>
    </template>
    <DfField :label="t('partyRequestTarget')">
      <template #default="{ id }">
        <DfSelect :id="id" v-model="target">
          <option value="">{{ t('partyRequestEveryone') }}</option>
          <option v-for="seat in teammates" :key="seat.user_id" :value="seat.user_id">{{ seat.character_name || seat.user_id }}</option>
        </DfSelect>
      </template>
    </DfField>
    <div class="flex flex-wrap gap-1.5">
      <DfButton size="xs" variant="outline" @click="request = t('partyRequestFollow')">{{ t('partyRequestFollow') }}</DfButton>
      <DfButton size="xs" variant="outline" @click="request = t('partyRequestCover')">{{ t('partyRequestCover') }}</DfButton>
      <DfButton size="xs" variant="outline" @click="request = t('partyRequestWait')">{{ t('partyRequestWait') }}</DfButton>
    </div>
    <DfField :label="t('partyRequestTitle')">
      <template #default="{ id }"><DfTextarea :id="id" v-model="request" :rows="2" :maxlength="240" /></template>
    </DfField>
    <DfButton class="w-full" variant="primary" :disabled="disabled || !request.trim() || !names.length" @click="addRequest">
      {{ t('partyRequestAdd') }}
    </DfButton>
  </DfPopover>
</template>
