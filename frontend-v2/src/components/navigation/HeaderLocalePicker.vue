<script setup lang="ts">
import { computed } from 'vue'
import { NDropdown, NIcon, type DropdownOption } from 'naive-ui'
import { ChevronDownOutline, GlobeOutline } from '@vicons/ionicons5'
import { useLocale, type Locale } from '@/composables/useLocale'
import { UI_LOCALES, uiLocaleLabel } from '@/i18n'

const { locale, setLocale, t } = useLocale()

const SHORT_CODES: Record<Locale, string> = {
  'zh-CN': '中',
  en: 'EN',
  ja: '日',
  de: 'DE',
  ru: 'RU',
}

const currentShortCode = computed(() => SHORT_CODES[locale.value] || locale.value.toUpperCase())
const currentFullLabel = computed(() => uiLocaleLabel(locale.value))

const options = computed<DropdownOption[]>(() => UI_LOCALES.map(code => ({
  key: code,
  label: code === locale.value ? `✓ ${uiLocaleLabel(code)}` : uiLocaleLabel(code),
})))

function onSelect(key: string | number) {
  const next = String(key) as Locale
  if (UI_LOCALES.includes(next)) setLocale(next)
}
</script>

<template>
  <NDropdown trigger="click" placement="bottom-end" :options="options" @select="onSelect">
    <button
      type="button"
      class="header-locale-btn"
      data-testid="header-locale-picker"
      :title="`${t('language')}: ${currentFullLabel}`"
      :aria-label="`${t('language')}: ${currentFullLabel}`"
    >
      <NIcon :component="GlobeOutline" size="15" />
      <span class="header-locale-code">{{ currentShortCode }}</span>
      <NIcon :component="ChevronDownOutline" size="12" class="header-locale-caret" />
    </button>
  </NDropdown>
</template>

<style scoped>
.header-locale-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 32px;
  padding: 0 10px;
  border: 1px solid var(--df-border-soft);
  border-radius: 999px;
  background: var(--df-control-bg);
  color: var(--df-text-secondary);
  font: 600 12px/1 inherit;
  cursor: pointer;
  white-space: nowrap;
  transition: border-color .15s ease, color .15s ease, background .15s ease;
}

.header-locale-btn:hover {
  border-color: var(--df-interactive);
  color: var(--df-text);
}

.header-locale-code {
  letter-spacing: .03em;
}

.header-locale-caret {
  opacity: .68;
}

@media (max-width: 480px) {
  .header-locale-btn {
    padding: 0 7px;
    gap: 3px;
  }
  .header-locale-caret {
    display: none;
  }
}
</style>
