import { defineAsyncComponent } from 'vue'
import { Flag, Swords } from 'lucide-vue-next'
import { registerRulesetUi } from '@/features/rulesets/uiRegistry'
import Coc7StatusPanel from './Coc7StatusPanel.vue'

registerRulesetUi({
  ids: ['coc7:advanced'],
  sidebarStatusPanel: Coc7StatusPanel,
  playEncounterDock: defineAsyncComponent(() => import('./Coc7EncounterDock.vue')),
  playToolsActions: [
    { id: 'open_combat', labelKey: 'coc7StartCombatBtn', icon: Swords, gmOnly: true },
    { id: 'open_chase', labelKey: 'coc7StartChaseBtn', icon: Flag, gmOnly: true },
  ],
})
