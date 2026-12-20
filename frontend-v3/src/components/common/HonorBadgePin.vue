<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useHonorsDisplay } from '@/composables/useHonorsDisplay'
import { buildBadgeFrontSvg, resolveLocalizedText } from '@/features/honors/badgeArtwork'
import { useAppLocale } from '@/lib/i18n'

const props = withDefaults(defineProps<{
  size?: number
  clickable?: boolean
  instanceId?: string
}>(), {
  size: 18,
  clickable: false,
  instanceId: 'play',
})

const router = useRouter()
const { locale } = useAppLocale()
const { activeCredential, equippedPlayBadge, ensureHonorsLoaded } = useHonorsDisplay()

onMounted(() => { void ensureHonorsLoaded() })

const badgeName = computed(() =>
  equippedPlayBadge.value ? resolveLocalizedText(equippedPlayBadge.value.name, locale.value) : '',
)
const tooltipText = computed(() => {
  if (!equippedPlayBadge.value) return ''
  const holder = activeCredential.value?.name
  return holder ? `${badgeName.value} · ${holder}` : badgeName.value
})
const badgeSvg = computed(() =>
  equippedPlayBadge.value
    ? buildBadgeFrontSvg(
        equippedPlayBadge.value,
        locale.value,
        `pin-${props.instanceId}-${equippedPlayBadge.value.id}`,
        true,
      )
    : '',
)

function openHonors() {
  if (!props.clickable) return
  void router.push({ path: '/settings', query: { tab: 'honors' } })
}
</script>

<template>
  <component
    :is="clickable ? 'button' : 'span'"
    v-if="equippedPlayBadge && badgeSvg"
    :type="clickable ? 'button' : undefined"
    :title="tooltipText"
    class="inline-flex items-center justify-center shrink-0 align-middle"
    :class="clickable ? 'cursor-pointer hover:scale-110 transition-transform' : ''"
    :style="{ width: `${size}px`, height: `${size}px` }"
    data-testid="honor-badge-pin"
    @click.stop="openHonors"
  >
    <span class="block w-full h-full [&>svg]:w-full [&>svg]:h-full" v-html="badgeSvg" />
  </component>
</template>
