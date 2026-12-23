import type { BiomeType, SeasonType, WeatherType } from '../types'

export interface TownCopyWorld {
  // New Game Wizard
  wizardTitle: string
  wizardPlayerSection: string
  wizardPlayerNameLabel: string
  wizardPlayerNameDefault: string
  wizardHairColor: string
  wizardOutfitColor: string
  wizardOriginLabel: string
  wizardOrigins: Record<'farmer' | 'merchant' | 'miner', { title: string; perk: string }>
  wizardPlayStyleLabel: string
  wizardPlayStyles: Record<'cozy' | 'rival' | 'sandbox', { title: string; desc: string }>
  wizardPreviewTitle: string
  wizardPreviewLegend: string
  wizardDfCardsOptional: string
  // Fishing mini-game
  fishingTitle: string
  fishingHint: string
  fishingHoldBtn: string
  fishingProgress: string
  fishingCancel: string
  fishingPerfectToast: (item: string, qty: number) => string
  // Mine exploration
  mineTitle: string
  mineDepthBadge: (depth: number) => string
  mineFloorLabel: (floor: number) => string
  mineStaminaCost: (cost: number) => string
  mineLootHint: (floor: number) => string
  mineDescendBtn: string
  mineEvents: Record<string, string>
  mineReportToast: (floor: number, lootText: string, bonusGold: number) => string
  // Self-operated shop shelf
  shopTitle: string
  shopStatsBadge: (decor: number, rep: number) => string
  shopItemLabel: string
  shopQtyLabel: string
  shopPriceLabel: string
  shopListBtn: string
  shopOpenStallBtn: string
  shopRemoveBtn: string
  shopEmpty: string
  shopListedToast: (item: string, qty: number, price: number) => string
  shopSettledToast: (soldCount: number, earned: number, repDelta: number) => string
  shopSettledEmptyToast: string
  // Festival
  festivalTitle: string
  festivalActiveBanner: (name: string) => string
  festivalCountdown: (name: string, days: number) => string
  festivalTrophies: (count: number) => string
  festivalSubmitLabel: string
  festivalSubmitBtn: string
  festivalWonToast: (prize: number, score: number, rival: number) => string
  festivalLostToast: (prize: number, score: number, rival: number) => string
  // Bonds & TTS
  bondLabels: Record<string, string>
  deepenBondBtn: string
  bondUpgradedToast: (name: string, bondLabel: string) => string
  bondTrustLowToast: (required: number) => string
  ttsSpeakBtn: string
  // Host God Events
  godEventTitle: string
  godEventDesc: string
  godEvents: Record<'festival_now' | 'caravan_now' | 'gold_rush' | 'blessing_rain', string>
  godEventToast: (label: string) => string
  // HUD extra
  hudDecor: string
  hudReputation: string
  hudMineQuick: string
  lobbyCancel: string
  lobbyJoinHint: string
  lobbyShareCodeLabel: string
  lobbyShareCodePlaceholder: string
  lobbyJoinAction: string
  lobbyComingSoonTag: string
  lobbyArtPackNote: string
  biomes: Record<BiomeType, string>
  seasons: Record<SeasonType, string>
  weather: Record<WeatherType, string>
  dayFormat: (year: number, season: string, day: number) => string
  hudMenu: string
  hudPause: string
  hudPlay: string
  hudFast: string
  hudToggleWeather: string
  hudSleep: string
  hudBuildMode: string
  hudSandboxBadge: string
  hudControlsHint: string
  hudGold: string
  hudStamina: string
  hudGazetteTitle: string
  hudExpand: string
  hudCollapse: string
}

export const zhWorld: TownCopyWorld = {
  wizardTitle: '新建小镇与角色定制',
  wizardPlayerSection: '领主形象与出身天赋',
  wizardPlayerNameLabel: '你的称呼',
  wizardPlayerNameDefault: '镇长',
  wizardHairColor: '发色',
  wizardOutfitColor: '服饰',
  wizardOriginLabel: '出身背景（影响开局资源）',
  wizardOrigins: {
    farmer: { title: '世家农人', perk: '上限体力 120 · 开局额外种子' },
    merchant: { title: '行商传人', perk: '开局资金 600G · 初始商誉 60' },
    miner: { title: '山野矿匠', perk: '初始 Lv.2 精良工具 · 额外铁矿' },
  },
  wizardPlayStyleLabel: '游玩风格',
  wizardPlayStyles: {
    cozy: { title: '佛系田园', desc: '均衡节奏，耕种、垂钓与交友并重' },
    rival: { title: '商战竞标', desc: '聚焦行商逆向竞价、自营货架与高价抢单' },
    sandbox: { title: '沙盒造镇', desc: '开局默认解锁造物笔刷，自由规划河道建筑' },
  },
  wizardPreviewTitle: '实时种子地形预览',
  wizardPreviewLegend: '草地 · 溪湖 · 道路 · 广场 · 领地',
  wizardDfCardsOptional: '开局邀请 DF 角色卡居民入住（可选）',
  fishingTitle: '清溪垂钓',
  fishingHint: '按住「拉线」或空格键让绿色浮标紧贴游动的鱼儿，蓄满进度条即可起竿！',
  fishingHoldBtn: '按住拉线 [Space]',
  fishingProgress: '上钩进度',
  fishingCancel: '收竿离开',
  fishingPerfectToast: (item, qty) => `完美起竿！钓获 ${item} ×${qty}！`,
  mineTitle: '黑岩矿脉探险（1–10 层）',
  mineDepthBadge: (depth) => `已解锁至第 ${depth} 层`,
  mineFloorLabel: (floor) => `第 ${floor} 层`,
  mineStaminaCost: (cost) => `消耗 ${cost} 体力`,
  mineLootHint: (floor) =>
    floor >= 5
      ? '产出：粗铁矿 + 秘银矿 + 灵晶石'
      : floor >= 3
        ? '产出：粗铁矿 + 秘银矿'
        : '产出：粗铁矿',
  mineDescendBtn: '下矿开采',
  mineEvents: {
    vein_normal: '顺利凿开了一处富矿脉。',
    treasure_chest: '在岩缝中发现遗落宝箱，获得额外金币！',
    rockfall_dodge: '遭遇轻微落石，灵巧闪避（额外消耗 5 体力）。',
  },
  mineReportToast: (floor, lootText, bonusGold) =>
    bonusGold > 0
      ? `第 ${floor} 层开采收获：${lootText}，宝箱 +${bonusGold}G！`
      : `第 ${floor} 层开采收获：${lootText}`,
  shopTitle: '自营店铺货架（AI 镇民自主进店选购）',
  shopStatsBadge: (decor, rep) => `装潢美学 ${decor} · 商誉 ${rep}（越高越能卖出高溢价）`,
  shopItemLabel: '上架商品',
  shopQtyLabel: '数量',
  shopPriceLabel: '单价 (G)',
  shopListBtn: '摆上货架',
  shopOpenStallBtn: '立即开张迎客',
  shopRemoveBtn: '下架',
  shopEmpty: '货架空空如也。上架精酿、菜肴或矿石，AI 邻居会在开张或次日进店买走！',
  shopListedToast: (item, qty, price) => `已将 ${item} ×${qty} 以 ${price}G/份摆上货架`,
  shopSettledToast: (soldCount, earned, repDelta) =>
    `店铺成交 ${soldCount} 笔，入账 +${earned}G（商誉 ${repDelta >= 0 ? `+${repDelta}` : repDelta}）`,
  shopSettledEmptyToast: '路过居民看了一圈觉得定价偏高，暂未成交，试试降价或提升装潢分！',
  festivalTitle: '小镇季度庆典评比',
  festivalActiveBanner: (name) => `今日盛事「${name}」开启！按 [M] 提交得意之作争夺冠军奖杯`,
  festivalCountdown: (name, days) => `${name} 还有 ${days} 天开幕`,
  festivalTrophies: (count) => `冠军奖杯 ×${count}`,
  festivalSubmitLabel: '挑选一件镇店之宝参评（市价 + 装潢分 + 商誉综合计分）',
  festivalSubmitBtn: '提交参评',
  festivalWonToast: (prize, score, rival) => `夺得庆典冠军！你的评分 ${score} 击败对手 ${rival}，奖金 +${prize}G！`,
  festivalLostToast: (prize, score, rival) => `获得庆典优胜奖（${score} vs ${rival}），参与奖 +${prize}G！`,
  bondLabels: {
    stranger: '初识',
    acquaintance: '熟稔',
    best_friend: '挚友',
    partner: '羁绊伴侣',
  },
  deepenBondBtn: '深化羁绊',
  bondUpgradedToast: (name, bondLabel) => `你与 ${name} 的关系晋升为「${bondLabel}」！`,
  bondTrustLowToast: (required) => `好感信任度尚未达到 ${required}，多聊聊天或送点礼物吧！`,
  ttsSpeakBtn: '朗读',
  godEventTitle: '房主世界事件广播（随时触发突发大事件）',
  godEventDesc: '作为领地房主，你可以随时向全镇广播奇遇或集市热潮，驱动 AI 居民产生连锁反应。',
  godEvents: {
    festival_now: '提前召开小镇庆典',
    caravan_now: '召唤北方商队进镇',
    gold_rush: '爆发矿石灵晶行情暴涨',
    blessing_rain: '降下丰收甘霖（全农田催熟）',
  },
  godEventToast: (label) => `世界事件已生效：${label}`,
  hudDecor: '装潢',
  hudReputation: '商誉',
  hudMineQuick: '矿洞',
  lobbyCancel: '取消',
  lobbyJoinHint: '多人联机复用 DiceFrame 现有单端口（9876）与隧道穿透，Phase 3 接入实时同步后即可粘贴好友分享码直连。',
  lobbyShareCodeLabel: '好友邀请码 / 链接',
  lobbyShareCodePlaceholder: '粘贴完整分享链接，或格式：小镇ID:分享码',
  lobbyJoinAction: '前往连接',
  lobbyComingSoonTag: 'Phase 3 联机同步即将接入',
  lobbyArtPackNote: '当前样板间使用零生图门槛的程序化标准槽位渲染；Phase 1.6 起可直接替换为离线 AI 精绘美术包（.artpack），普通玩家全程无需生图 API Key。',
  biomes: { valley: '河谷田园', lakeside: '湖畔商埠', forest: '林间秘境' },
  seasons: { spring: '春', summer: '夏', autumn: '秋', winter: '冬' },
  weather: { sunny: '晴朗', rainy: '细雨' },
  dayFormat: (year, season, day) => `第 ${year} 年 · ${season}季 第 ${day} 日`,
  hudMenu: '菜单',
  hudPause: '暂停',
  hudPlay: '正常',
  hudFast: '2× 加速',
  hudToggleWeather: '切换晴雨',
  hudSleep: '入睡结算',
  hudBuildMode: '建造 [B]',
  hudSandboxBadge: '沙盒造物中',
  hudControlsHint: 'WASD / 点击移动 · 左键劳作或交谈 · 1-8 切工具 · E 背包 · R 居民 · M 行情',
  hudGold: '金币',
  hudStamina: '体力',
  hudGazetteTitle: '小镇动态',
  hudExpand: '展开',
  hudCollapse: '收起',
}

export const enWorld: TownCopyWorld = {
  wizardTitle: 'New Town & Character Studio',
  wizardPlayerSection: 'Homesteader Look & Origin',
  wizardPlayerNameLabel: 'Your Name',
  wizardPlayerNameDefault: 'Mayor',
  wizardHairColor: 'Hair',
  wizardOutfitColor: 'Outfit',
  wizardOriginLabel: 'Origin Perk',
  wizardOrigins: {
    farmer: { title: 'Seasoned Farmer', perk: '120 Max Stamina · Extra starter seeds' },
    merchant: { title: 'Guild Merchant', perk: '600G Starting Gold · 60 Reputation' },
    miner: { title: 'Ridge Miner', perk: 'Lv.2 Tools at start · Extra iron ore' },
  },
  wizardPlayStyleLabel: 'Play Style',
  wizardPlayStyles: {
    cozy: { title: 'Cozy Homestead', desc: 'Balanced pace for farming, fishing & friendships' },
    rival: { title: 'Trade Rivalry', desc: 'Focus on reverse auctions, shop margins & contracts' },
    sandbox: { title: 'Sandbox Architect', desc: 'Start with terrain & building brushes unlocked' },
  },
  wizardPreviewTitle: 'Live Seeded Terrain Preview',
  wizardPreviewLegend: 'Grass · Water · Path · Plaza · Homestead',
  wizardDfCardsOptional: 'Invite DF Character Cards on Day 1 (Optional)',
  fishingTitle: 'River Fishing',
  fishingHint: 'Hold "Reel" or Spacebar to keep the green bar on the bobbing fish until the gauge fills!',
  fishingHoldBtn: 'Hold to Reel [Space]',
  fishingProgress: 'Catch Progress',
  fishingCancel: 'Pack Rod',
  fishingPerfectToast: (item, qty) => `Perfect catch! Landed ${item} ×${qty}!`,
  mineTitle: 'Deepstone Mine (Floors 1–10)',
  mineDepthBadge: (depth) => `Unlocked Floor ${depth}`,
  mineFloorLabel: (floor) => `Floor ${floor}`,
  mineStaminaCost: (cost) => `-${cost} 体力`,
  mineLootHint: (floor) =>
    floor >= 5
      ? 'Drops: Iron + Silver + Starlight Crystal'
      : floor >= 3
        ? 'Drops: Iron + Silver Ore'
        : 'Drops: Iron Ore',
  mineDescendBtn: 'Descend & Mine',
  mineEvents: {
    vein_normal: 'Struck a clean mineral seam.',
    treasure_chest: 'Found a forgotten treasure chest with bonus gold!',
    rockfall_dodge: 'Dodged a small rockfall (-5 extra stamina).',
  },
  mineReportToast: (floor, lootText, bonusGold) =>
    bonusGold > 0
      ? `Floor ${floor} haul: ${lootText}, Chest +${bonusGold}G!`
      : `Floor ${floor} haul: ${lootText}`,
  shopTitle: 'Self-Operated Shop Shelf (AI Residents Browse & Buy)',
  shopStatsBadge: (decor, rep) => `Decor ${decor} · Reputation ${rep} (higher boosts willingness to pay)`,
  shopItemLabel: 'Item',
  shopQtyLabel: 'Qty',
  shopPriceLabel: 'Price (G)',
  shopListBtn: 'Put on Shelf',
  shopOpenStallBtn: 'Open Shop Now',
  shopRemoveBtn: 'Take Off',
  shopEmpty: 'Your shelf is empty. Stock dishes, brews, or ore so AI shoppers buy them!',
  shopListedToast: (item, qty, price) => `Listed ${item} ×${qty} at ${price}G each`,
  shopSettledToast: (soldCount, earned, repDelta) =>
    `Sold ${soldCount} order(s) for +${earned}G (Reputation ${repDelta >= 0 ? `+${repDelta}` : repDelta})`,
  shopSettledEmptyToast: 'Browsers felt prices were a bit steep—try lowering price or boosting Decor!',
  festivalTitle: 'Seasonal Town Festival',
  festivalActiveBanner: (name) => `"${name}" is live today! Press [M] to submit your finest entry`,
  festivalCountdown: (name, days) => `${name} begins in ${days} day(s)`,
  festivalTrophies: (count) => `Trophies ×${count}`,
  festivalSubmitLabel: 'Choose one prized item (scored by Market Value + Decor + Reputation)',
  festivalSubmitBtn: 'Submit Entry',
  festivalWonToast: (prize, score, rival) => `Festival Champion! ${score} vs ${rival} (+${prize}G)!`,
  festivalLostToast: (prize, score, rival) => `Festival Runner-up (${score} vs ${rival}), award +${prize}G!`,
  bondLabels: {
    stranger: 'Stranger',
    acquaintance: 'Acquaintance',
    best_friend: 'Best Friend',
    partner: 'Partner',
  },
  deepenBondBtn: 'Deepen Bond',
  bondUpgradedToast: (name, bondLabel) => `Bond with ${name} advanced to ${bondLabel}!`,
  bondTrustLowToast: (required) => `Need at least ${required} Trust first—chat or gift more!`,
  ttsSpeakBtn: 'Speak',
  godEventTitle: 'Host World Event Broadcast',
  godEventDesc: 'Trigger instant town-wide events to spark emergent market swings and social reactions.',
  godEvents: {
    festival_now: 'Open Festival Early',
    caravan_now: 'Summon Caravan Now',
    gold_rush: 'Trigger Mineral Price Surge',
    blessing_rain: 'Blessing Rain (Grow All Crops)',
  },
  godEventToast: (label) => ` 体力 World Event Activated: ${label}`,
  hudDecor: 'Decor',
  hudReputation: 'Rep',
  hudMineQuick: 'Mine',
  lobbyCancel: 'Cancel',
  lobbyJoinHint: 'Multiplayer reuses DiceFrame single-port (9876) & tunnel sharing. Direct join activates in Phase 3.',
  lobbyShareCodeLabel: 'Invite Code / Link',
  lobbyShareCodePlaceholder: 'Paste full share URL or townId:shareCode',
  lobbyJoinAction: 'Connect',
  lobbyComingSoonTag: 'Real-time sync arrives in Phase 3',
  lobbyArtPackNote: 'Players never need an Image Gen API key. This prototype uses standard asset slots ready for offline AI art packs (.artpack).',
  biomes: { valley: 'River Valley', lakeside: 'Lakeside Port', forest: 'Woodland Glade' },
  seasons: { spring: 'Spring', summer: 'Summer', autumn: 'Autumn', winter: 'Winter' },
  weather: { sunny: 'Sunny', rainy: 'Rainy' },
  dayFormat: (year, season, day) => `Year ${year} · ${season} Day ${day}`,
  hudMenu: 'Menu',
  hudPause: 'Pause',
  hudPlay: 'Play',
  hudFast: '2× Speed',
  hudToggleWeather: 'Weather',
  hudSleep: 'Sleep / Next Day',
  hudBuildMode: 'Build [B]',
  hudSandboxBadge: 'Sandbox Brush',
  hudControlsHint: 'WASD / Click Move · Left-Click Work/Talk · 1-8 Tools · E Bag · R Residents · M Market',
  hudGold: 'Gold',
  hudStamina: 'Stamina',
  hudGazetteTitle: 'Town Feed',
  hudExpand: 'Show',
  hudCollapse: 'Hide',
}
