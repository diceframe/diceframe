<script setup lang="ts">
import { NButton, NIcon } from 'naive-ui'
import { ColorPaletteOutline } from '@vicons/ionicons5'
import { useTheme } from '@/composables/useTheme'
import { useLocale } from '@/composables/useLocale'

const { themePanelOpen, toggleThemePanel } = useTheme()
const { t } = useLocale()
</script>

<template>
  <NButton
    circle
    quaternary
    class="theme-toggle theme-panel-toggle"
    :title="t('openAppearancePanel')"
    :aria-label="t('openAppearancePanel')"
    :aria-expanded="themePanelOpen"
    data-testid="theme-panel-toggle"
    @click="toggleThemePanel"
  >
    <template #icon>
      <NIcon size="18">
        <ColorPaletteOutline />
      </NIcon>
    </template>
  </NButton>
</template>
