<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { NDropdown, NIcon, type DropdownOption } from 'naive-ui'
import { ChevronDownOutline, GameControllerOutline } from '@vicons/ionicons5'
import { api } from '@/api/client'
import type { GamesResponse, GameSummary } from '@/api/types'
import { useLocale } from '@/composables/useLocale'
import { gameFromQuery, readCurrentGame, readCurrentGameName, rememberCurrentGame } from '@/stores/gameContext'
import { playContextQuery } from '@/navigation/appNavigation'

const route = useRoute()
const router = useRouter()
const { t } = useLocale()

const games = ref<GameSummary[]>([])
const loadedOnce = ref(false)
const selectedGameKey = computed(() => gameFromQuery(route.query) || readCurrentGame())

async function loadGames() {
  try {
    const res = await api<GamesResponse>('/games')
    games.value = res.games || []
    loadedOnce.value = true
  } catch {
    /* keep cached state */
  }
}

onMounted(() => {
  void loadGames()
})

watch(selectedGameKey, (key) => {
  if (key && !games.value.some(g => g.game_key === key)) void loadGames()
})

const activeGame = computed(() => games.value.find(g => g.game_key === selectedGameKey.value) || null)

const displayLabel = computed(() => {
  if (!selectedGameKey.value) return t('lobby')
  const fromList = activeGame.value?.world_name?.trim()
  if (fromList) return fromList
  const cached = readCurrentGameName(selectedGameKey.value).trim()
  if (cached) return cached
  return selectedGameKey.value
})

const options = computed<DropdownOption[]>(() => {
  const items: DropdownOption[] = []
  if (games.value.length) {
    for (const g of games.value.slice(0, 10)) {
      const label = g.world_name?.trim() || g.game_key
      const isCurrent = g.game_key === selectedGameKey.value
      items.push({
        key: `game:${g.game_key}`,
        label: isCurrent ? `✓ ${label}` : label,
      })
    }
    items.push({ type: 'divider', key: 'div-lobby' })
  }
  items.push({
    key: 'action:overview',
    label: t('headerAllTablesLobby'),
  })
  return items
})

function onOpenChange(show: boolean) {
  if (show) void loadGames()
}

function onSelect(key: string | number) {
  const value = String(key)
  if (value === 'action:overview') {
    void router.push({ name: 'overview' })
    return
  }
  if (value.startsWith('game:')) {
    const targetKey = value.slice(5)
    const target = games.value.find(g => g.game_key === targetKey)
    rememberCurrentGame(targetKey, target?.world_name || '')
    const query = playContextQuery(route.query, targetKey)
    void router.push(query ? { name: 'play', query } : { name: 'overview' })
  }
}
</script>

<template>
  <NDropdown
    trigger="click"
    placement="bottom-end"
    :options="options"
    @update:show="onOpenChange"
    @select="onSelect"
  >
    <button
      type="button"
      class="header-table-switcher"
      :class="{ 'is-active': Boolean(selectedGameKey) }"
      data-testid="header-table-switcher"
      :title="selectedGameKey ? `${t('currentTable')}: ${displayLabel}` : t('lobby')"
      :aria-label="selectedGameKey ? `${t('currentTable')}: ${displayLabel}` : t('lobby')"
    >
      <NIcon :component="GameControllerOutline" size="14" class="header-table-icon" />
      <span class="header-table-name">{{ displayLabel }}</span>
      <NIcon :component="ChevronDownOutline" size="12" class="header-table-caret" />
    </button>
  </NDropdown>
</template>

<style scoped>
.header-table-switcher {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  max-width: 176px;
  padding: 0 10px;
  border: 1px solid var(--df-border-soft);
  border-radius: 999px;
  background: var(--df-control-bg);
  color: var(--df-text-secondary);
  font: 600 12px/1 inherit;
  cursor: pointer;
  transition: border-color .15s ease, color .15s ease, background .15s ease;
}

.header-table-switcher:hover {
  border-color: var(--df-interactive);
  color: var(--df-text);
}

.header-table-switcher.is-active {
  border-color: color-mix(in srgb, var(--df-interactive) 38%, var(--df-border-soft));
  color: var(--df-text);
}

.header-table-icon {
  flex: none;
  color: var(--df-interactive-strong);
}

.header-table-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.header-table-caret {
  flex: none;
  opacity: .68;
}

@media (max-width: 1260px) {
  .header-table-switcher {
    max-width: 128px;
    padding: 0 8px;
  }
}

@media (max-width: 800px) {
  .header-table-switcher {
    max-width: 108px;
  }
  .header-table-name {
    max-width: 58px;
  }
}

@media (max-width: 480px) {
  .header-table-switcher {
    width: 32px;
    max-width: 32px;
    padding: 0;
    justify-content: center;
  }
  .header-table-name,
  .header-table-caret {
    display: none;
  }
}
</style>
