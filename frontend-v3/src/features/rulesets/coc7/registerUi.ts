import { registerRulesetUi } from '@/features/rulesets/uiRegistry'
import Coc7StatusPanel from './Coc7StatusPanel.vue'

registerRulesetUi({
  ids: ['coc7:advanced'],
  sidebarStatusPanel: Coc7StatusPanel,
})
