import type { SandboxBrush, ToolId } from '../types'

export interface TownCopyInventory {
  tools: Record<ToolId, { label: string; hint: string }>
  tabs: {
    bag: string
    residents: string
    market: string
    system: string
  }
  bagTitle: string
  bagEmpty: string
  bagCraftTitle: string
  bagCraftAle: string
  bagCraftAleDesc: string
  bagCraftAction: string
  bagEatAction: string
  residentsTitle: string
  residentsTrust: string
  residentsGold: string
  residentsTierDeep: string
  residentsTierRoutine: string
  residentsMemories: string
  residentsNoMemory: string
  residentsContractsTitle: string
  residentsNoContracts: string
  residentsTalk: string
  marketTitle: string
  marketPrice: string
  marketStock: string
  marketSellOne: string
  marketBuyOne: string
  marketGazetteHeader: string
  systemTitle: string
  systemSaveNow: string
  systemSavedToast: string
  systemSandboxToggle: string
  systemSandboxDesc: string
  systemSoundToggle: string
  systemReturnLobby: string
  systemReturnDf: string
  systemBrushLabel: string
  brushes: Record<SandboxBrush, string>
}

export const zhInventory: TownCopyInventory = {
  tools: {
    hoe: { label: '铁锄', hint: '开垦草地为农田' },
    watercan: { label: '水壶', hint: '浇湿农田促进生长' },
    seed_wheat: { label: '麦种', hint: '在耕地上种下黄金小麦' },
    seed_berry: { label: '浆果种', hint: '在耕地上种下晨露浆果' },
    harvest: { label: '镰刀', hint: '收获成熟作物' },
    build_fence: { label: '木栅栏', hint: '在空地摆放木栅栏' },
    build_barrel: { label: '酿酒桶', hint: '摆放精酿作坊' },
    build_lamp: { label: '暖光路灯', hint: '摆放夜晚自动亮起的路灯' },
    build_pot: { label: '装饰花盆', hint: '摆放花盆提升领地装潢美学分' },
    build_stall: { label: '自营货摊', hint: '摆放自营摊位大幅提升店铺客流与装潢分' },
  },
  tabs: {
    bag: '背包与制作 [E]',
    residents: '居民与合同 [R]',
    market: '行情与早报 [M]',
    system: '系统与沙盒 [ESC]',
  },
  bagTitle: '随身行囊',
  bagEmpty: '行囊空空如也，去耕种或集市看看吧。',
  bagCraftTitle: '手工与作坊酿造',
  bagCraftAle: '精酿麦酒',
  bagCraftAleDesc: '消耗 2 份黄金小麦，售价高且深受酒馆欢迎',
  bagCraftAction: '酿造 1 桶',
  bagEatAction: '食用 (+25体力)',
  residentsTitle: '镇上居民',
  residentsTrust: '信任度',
  residentsGold: '身家',
  residentsTierDeep: '核心 AI 角色',
  residentsTierRoutine: '日常居民',
  residentsMemories: '近期记忆',
  residentsNoMemory: '暂未留下特别印象。',
  residentsContractsTitle: '生效中的权威契约',
  residentsNoContracts: '尚未签订任何长期合作契约，去和镇民聊聊生意吧。',
  residentsTalk: '前往交谈',
  marketTitle: '晨雾集市行情',
  marketPrice: '市价',
  marketStock: '库存',
  marketSellOne: '卖 1 份',
  marketBuyOne: '买 1 份',
  marketGazetteHeader: '小镇公告板早报',
  systemTitle: '小镇管理与设置',
  systemSaveNow: '立即保存进度',
  systemSavedToast: '小镇进度已安全保存',
  systemSandboxToggle: '开启房主沙盒造物笔刷',
  systemSandboxDesc: '开启后可直接用笔刷在地图上绘制地表、河流、树木与路灯。',
  systemSoundToggle: '游戏交互音效',
  systemReturnLobby: '返回世界志大厅',
  systemReturnDf: '返回 DiceFrame 主界面',
  systemBrushLabel: '当前造物笔刷',
  brushes: {
    grass: '草地',
    dirt_path: '泥土路',
    stone_path: '石板路',
    water: '溪水',
    tree: '树木',
    lamp: '暖光路灯',
    clear: '清除物件',
  },
}

export const enInventory: TownCopyInventory = {
  tools: {
    hoe: { label: 'Hoe', hint: 'Till grass into farmland' },
    watercan: { label: 'Watering Can', hint: 'Water soil for crop growth' },
    seed_wheat: { label: 'Wheat Seeds', hint: 'Plant golden wheat on tilled soil' },
    seed_berry: { label: 'Berry Seeds', hint: 'Plant mistberry on tilled soil' },
    harvest: { label: 'Scythe', hint: 'Harvest mature crops' },
    build_fence: { label: 'Wood Fence', hint: 'Place a wooden fence' },
    build_barrel: { label: 'Brew Barrel', hint: 'Place a brewing barrel' },
    build_lamp: { label: 'Warm Lamp', hint: 'Place a warm street lamp' },
    build_pot: { label: 'Flower Pot', hint: 'Place a flower pot to boost Decor score' },
    build_stall: { label: 'Shop Stall', hint: 'Place a shop stall to boost Decor & sales' },
  },
  tabs: {
    bag: 'Bag & Craft [E]',
    residents: 'Residents [R]',
    market: 'Market [M]',
    system: 'System [ESC]',
  },
  bagTitle: 'Satchel',
  bagEmpty: 'Your satchel is empty.',
  bagCraftTitle: 'Workshop Crafting',
  bagCraftAle: 'Craft Ale',
  bagCraftAleDesc: 'Costs 2 Golden Wheat. High profit at the tavern.',
  bagCraftAction: 'Brew ×1',
  bagEatAction: 'Eat (+25 Stamina)',
  residentsTitle: 'Town Residents',
  residentsTrust: 'Trust',
  residentsGold: 'Wealth',
  residentsTierDeep: 'Core AI',
  residentsTierRoutine: 'Routine',
  residentsMemories: 'Recent Memories',
  residentsNoMemory: 'No notable memories yet.',
  residentsContractsTitle: 'Active Authoritative Contracts',
  residentsNoContracts: 'No active contracts yet. Chat with residents to negotiate deals.',
  residentsTalk: 'Talk',
  marketTitle: 'Mistbrook Market',
  marketPrice: 'Price',
  marketStock: 'Stock',
  marketSellOne: 'Sell 1',
  marketBuyOne: 'Buy 1',
  marketGazetteHeader: 'Morning Gazette',
  systemTitle: 'Town System & Sandbox',
  systemSaveNow: 'Save Progress',
  systemSavedToast: 'Town progress saved.',
  systemSandboxToggle: 'Enable Host Sandbox Brush',
  systemSandboxDesc: 'Paint terrain, water, trees, and lamps directly onto the world.',
  systemSoundToggle: 'Game Sound Effects',
  systemReturnLobby: 'Return to Worlds Lobby',
  systemReturnDf: 'Return to DiceFrame',
  systemBrushLabel: 'Active Brush',
  brushes: {
    grass: 'Grass',
    dirt_path: 'Dirt Road',
    stone_path: 'Cobble Road',
    water: 'Stream',
    tree: 'Tree',
    lamp: 'Street Lamp',
    clear: 'Clear Object',
  },
}
