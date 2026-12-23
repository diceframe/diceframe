export interface TownCopyV4Hd2dGames {
    scenarioHud: Record<
      string,
      {
        onboardingSteps: [string, string, string]
        feedBtn: string
        feedTitle: string
        tabAll: string
        tabDrama: string
        tabChecks: string
        emptyHint: string
        chronicleLabel: string
        cozyStatusLabel?: string
        cozyResidentsCount?: (count: number) => string
      }
    >
    hd2dTopologyLabel: string
    hd2dTopologies: Record<string, { label: string; desc: string }>
    hd2dBuildHouseBtn: string
    hd2dBuildHintOk: string
    hd2dBuildHintBlocked: string
    hd2dHouseBuiltToast: string
    werewolfTitle: string
    werewolfPhases: Record<string, string>
    werewolfRoles: Record<string, string>
    werewolfNextPhaseBtn: string
    werewolfToggleHideBtn: (hidden: boolean) => string
    werewolfResetBtn: string
    werewolfWinnerBanner: (winner: string) => string
    werewolfAliveCount: (alive: number, total: number) => string
    werewolfExiledTag: string
    werewolfFallenTag: string
    werewolfLogLabels: Record<string, string>
    battleRoyaleTitle: string
    battleRoyaleTideLabel: (ring: number, max: number) => string
    battleRoyaleAdvanceBtn: string
    battleRoyaleResetBtn: string
    battleRoyaleAliveCount: (alive: number, total: number) => string
    battleRoyaleWinnerBanner: (name: string) => string
    battleRoyaleLogLabels: Record<string, string>
}

export const zhV4Hd2dGames: TownCopyV4Hd2dGames = {
    scenarioHud: {
      mystery: {
        onboardingSteps: [
          '1. 点击下方「化身」进入城镇，用 WASD 漫步并按 [E] 与附近居民交谈或发起检定',
          '2. 在「掷骰检定」中用侦查/洞悉/话术/潜行挖出命运种子隐藏线索，并正式指认真凶',
          '3. 打开「造镇工坊」可实时切换 HD-2D 地形拓扑与昼夜气候，或在 3D 场景空地直接建房与摆放灯火摆件',
        ],
        feedBtn: '跑团实况',
        feedTitle: '跑团实况剧场',
        tabAll: '全部',
        tabDrama: '对白演戏',
        tabChecks: '骰子与线索',
        emptyHint: '暂无演戏记录，推进一刻或让角色自由互动吧。',
        chronicleLabel: '卷宗',
      },
      slice_of_life: {
        onboardingSteps: [
          '1. 点击下方「化身」漫步小镇，用 WASD 闲逛并按 [E] 找邻里闲聊串门',
          '2. 打开右上角「小镇日常」可随时围观居民买菜、品茶与闲话家常，无倒计时也不必破案',
          '3. 打开「造镇工坊」可自由切换昼夜气候、建屋种花与布置庭院灯火摆件',
        ],
        feedBtn: '小镇日常',
        feedTitle: '小镇日常实录',
        tabAll: '全部',
        tabDrama: '邻里闲谈',
        tabChecks: '见闻趣事',
        emptyHint: '街坊们正悠闲歇息，推进一刻看看大家在聊什么吧。',
        chronicleLabel: '纪事',
        cozyStatusLabel: '无倒计时 · 自由漫游与日常互动',
        cozyResidentsCount: (n) => `${n} 位镇民悠闲生活`,
      },
      werewolf: {
        onboardingSteps: [
          '1. 白天围观居民私下串联试探，也可点击下方「化身」亲自走近套话',
          '2. 在右侧「狼人杀实况」查看存活座位、推进黄昏投票放逐与暗夜行动',
          '3. 随时点击任意居民查看其立场发言与怀疑链条，找出隐藏的狼影',
        ],
        feedBtn: '狼人杀实况',
        feedTitle: '雪夜狼人杀实况',
        tabAll: '全部',
        tabDrama: '串联试探',
        tabChecks: '投票与夜动',
        emptyHint: '风雪初起，推进一刻观看居民们如何试探站队吧。',
        chronicleLabel: '局情',
      },
      battle_royale: {
        onboardingSteps: [
          '1. 留意五圈涨潮缩圈与冲岸补给，点击下方「化身」亦可亲自探索荒岛',
          '2. 在右侧「生存战况」查看幸存者装备与状态，推进涨潮并追踪结盟或冲突',
          '3. 撑到终圈救援船靠岸，见证最后登船的胜者诞生',
        ],
        feedBtn: '生存战况',
        feedTitle: '荒岛生存战况',
        tabAll: '全部',
        tabDrama: '遭遇交锋',
        tabChecks: '补给与缩圈',
        emptyHint: '海浪拍岸，推进一刻观看求生者搜刮与对峙吧。',
        chronicleLabel: '战报',
      },
      council_vote: {
        onboardingSteps: [
          '1. 点击下方「化身」走街串巷，按 [E] 与选民攀谈游说拉票',
          '2. 在右侧「议事实况」查看候选人与选民内心盘算，推进演说与公开投票',
          '3. 引导镇上民意风向，促成你支持的议案赢得终局表决',
        ],
        feedBtn: '议事实况',
        feedTitle: '议事公投实况',
        tabAll: '全部',
        tabDrama: '游说演说',
        tabChecks: '票型与事件',
        emptyHint: '议事将启，推进一刻听听各路候选人与选民怎么说吧。',
        chronicleLabel: '议案',
      },
      relic_hunt: {
        onboardingSteps: [
          '1. 留意镇上风声与居民行踪，打探全镇唯一的核心秘宝落在谁的口袋',
          '2. 在右侧「秘宝追踪」查看当前持有者，选择交易换取、潜行顺走或结盟共守',
          '3. 在多方暗中角力中运筹帷幄，决定秘宝的最终归属',
        ],
        feedBtn: '秘宝追踪',
        feedTitle: '唯一秘宝追踪',
        tabAll: '全部',
        tabDrama: '暗中博弈',
        tabChecks: '秘宝流转',
        emptyHint: '风声四起，推进一刻打听秘宝的最新动向吧。',
        chronicleLabel: '秘闻',
      },
    },
    hd2dTopologyLabel: 'HD-2D 种子地形拓扑（决定河流、海岛与街道格局）',
    hd2dTopologies: {
      river_valley: { label: '河谷渡口', desc: '青石河道穿镇而过，木桥连通两岸街坊' },
      snow_hollow: { label: '雪山林村', desc: '覆雪冰溪环抱暖灯村落，漫天飘雪' },
      island_ring: { label: '孤悬荒岛', desc: '碧海白沙环形海岛，中央高地与椰林营地' },
      peninsula: { label: '海岸半岛', desc: '三面环海的岬角渔镇，栈桥深入外海' },
      twin_rivers: { label: '双河交汇', desc: '两条水巷交叉汇聚成中心岛屿广场' },
      ring_town: { label: '环镇大道', desc: '棋盘环路串联多座院落与市集广场' },
    },
    hd2dBuildHouseBtn: '3D建房',
    hd2dBuildHintOk: '绿框空地可建房 · 左键落成 3D 建筑',
    hd2dBuildHintBlocked: '红框不可建房（距河道/道路/已有建筑过近）',
    hd2dHouseBuiltToast: '新 3D 建筑已拔地而起！悬停屋顶即可透视室内',
    werewolfTitle: '雪夜狼人杀局 · 实况控制台',
    werewolfPhases: {
      day_social: '白天 · 自由社交试探',
      dusk_vote: '黄昏 · 议事放逐投票',
      night_action: '暗夜 · 狼人出没与守卫',
      dawn_report: '黎明 · 昨夜战报揭晓',
    },
    werewolfRoles: {
      werewolf: '狼人',
      seer: '预言家',
      guard: '守卫',
      witch: '女巫',
      villager: '村民',
      hidden: '未知身份',
    },
    werewolfNextPhaseBtn: '推进下一阶段',
    werewolfToggleHideBtn: (hidden) => (hidden ? '上帝视角：显示身份' : '隐藏身份（沉浸推理）'),
    werewolfResetBtn: '重开一局',
    werewolfWinnerBanner: (winner) => (winner === 'wolves_win' ? '狼人阵营获胜！暗夜笼罩了村庄' : '好人阵营获胜！全员狼人已被放逐'),
    werewolfAliveCount: (alive, total) => `存活 ${alive}/${total}`,
    werewolfExiledTag: '投票放逐',
    werewolfFallenTag: '昨夜遇害',
    werewolfLogLabels: {
      vote_exile: '黄昏放逐',
      night_attack: '暗夜遇袭',
      peaceful_night: '平安夜（守卫成功）',
    },
    battleRoyaleTitle: '荒岛涨潮大逃杀 · 实况控制台',
    battleRoyaleTideLabel: (ring, max) => `海潮缩圈 · 第 ${ring}/${max} 圈`,
    battleRoyaleAdvanceBtn: '推进涨潮与交锋',
    battleRoyaleResetBtn: '重置荒岛战局',
    battleRoyaleAliveCount: (alive, total) => `幸存 ${alive}/${total}`,
    battleRoyaleWinnerBanner: (name) => `救援船抵达！「${name}」成为最终生还者`,
    battleRoyaleLogLabels: {
      supply_claimed: '拾获补给',
      skirmish: '正面交锋',
      eliminated: '击败淘汰',
      boat_escape: '乘船生还',
    },
}

export const enV4Hd2dGames: TownCopyV4Hd2dGames = {
    scenarioHud: {
      mystery: {
        onboardingSteps: [
          '1. Click Avatar below, walk with WASD, and press [E] near residents to talk or roll a skill check',
          '2. Use Dice Check (Perception / Insight / Persuasion / Stealth) to uncover Fate Seed clues and accuse the culprit',
          '3. Open World Forge to switch HD-2D terrain topologies & weather live, or construct 3D buildings and lights directly on the map',
        ],
        feedBtn: 'Live Script',
        feedTitle: 'Live TRPG Theater',
        tabAll: 'All',
        tabDrama: 'Dialogue',
        tabChecks: 'Dice & Clues',
        emptyHint: 'No scenes yet. Advance a tick to watch the cast act.',
        chronicleLabel: 'Case',
      },
      slice_of_life: {
        onboardingSteps: [
          '1. Click Avatar below to stroll around town with WASD and press [E] to chat with neighbors',
          '2. Open Town Life on the top right to enjoy everyday chatter and cozy scenes—no doom clock, no mystery required',
          '3. Open World Forge anytime to change time/weather, build cozy homes, and decorate the streets',
        ],
        feedBtn: 'Town Life',
        feedTitle: 'Cozy Town Journal',
        tabAll: 'All',
        tabDrama: 'Chitchat',
        tabChecks: 'Moments',
        emptyHint: 'Townsfolk are taking it easy. Advance a tick to listen in.',
        chronicleLabel: 'Journal',
        cozyStatusLabel: 'No doom clock · Relaxed slice-of-life sandbox',
        cozyResidentsCount: (n) => `${n} residents living peacefully`,
      },
      werewolf: {
        onboardingSteps: [
          '1. Watch residents form alliances by day, or enter Avatar mode to question suspects face-to-face',
          '2. Use the Werewolf panel on the right to inspect seats, call dusk votes, and advance night actions',
          '3. Click any resident to trace their alibis and suspicions until the wolves are caught',
        ],
        feedBtn: 'Werewolf',
        feedTitle: 'Werewolf Console',
        tabAll: 'All',
        tabDrama: 'Debates',
        tabChecks: 'Votes & Night',
        emptyHint: 'Snow falls softly. Advance a tick to watch residents test each other.',
        chronicleLabel: 'Briefing',
      },
      battle_royale: {
        onboardingSteps: [
          '1. Track the 5-ring rising tide and supply drops, or enter Avatar mode to explore the island yourself',
          '2. Open Survival on the right to monitor survivors, advance the tide ring, and follow clashes',
          '3. Outlast the tide until the rescue boat arrives for the final survivor',
        ],
        feedBtn: 'Survival',
        feedTitle: 'Battle Royale Feed',
        tabAll: 'All',
        tabDrama: 'Encounters',
        tabChecks: 'Supplies & Tide',
        emptyHint: 'Waves rise around the island. Advance a tick to see who moves first.',
        chronicleLabel: 'Report',
      },
      council_vote: {
        onboardingSteps: [
          '1. Enter Avatar mode to stroll through town and press [E] to lobby voters',
          '2. Open Council on the right to see candidates, voter thoughts, and advance speeches & voting',
          '3. Sway public opinion to carry your favored motion at the final ballot',
        ],
        feedBtn: 'Council',
        feedTitle: 'Council Chamber',
        tabAll: 'All',
        tabDrama: 'Speeches',
        tabChecks: 'Ballots & News',
        emptyHint: 'The council is gathering. Advance a tick to hear the first pitches.',
        chronicleLabel: 'Docket',
      },
      relic_hunt: {
        onboardingSteps: [
          '1. Follow town whispers to uncover who currently holds the single coveted relic',
          '2. Open Relic Hunt on the right to trade for it, steal it quietly, or form a defensive pact',
          '3. Outmaneuver rival factions to decide the relic’s final keeper',
        ],
        feedBtn: 'Relic Hunt',
        feedTitle: 'Relic Hunt Feed',
        tabAll: 'All',
        tabDrama: 'Intrigues',
        tabChecks: 'Relic Moves',
        emptyHint: 'Rumors swirl across town. Advance a tick to track the relic.',
        chronicleLabel: 'Lore',
      },
    },
    hd2dTopologyLabel: 'HD-2D Seed Terrain Topology (Rivers, Island & Streets)',
    hd2dTopologies: {
      river_valley: { label: 'River Valley', desc: 'Canal winds through town with wooden bridges' },
      snow_hollow: { label: 'Snow Hollow', desc: 'Icy stream & snow-dusted village with live snowfall' },
      island_ring: { label: 'Island Ring', desc: 'Tropical sand beach surrounded by azure ocean' },
      peninsula: { label: 'Peninsula', desc: 'Coastal headland bordered by open sea on 3 sides' },
      twin_rivers: { label: 'Twin Rivers', desc: 'Crossing waterways framing a central plaza island' },
      ring_town: { label: 'Ring Boulevard', desc: 'Looping cobblestone avenue connecting courtyards' },
    },
    hd2dBuildHouseBtn: '3D Build',
    hd2dBuildHintOk: 'Green lot clear · Click to construct 3D building',
    hd2dBuildHintBlocked: 'Lot blocked (too close to water, road, or building)',
    hd2dHouseBuiltToast: 'New 3D building constructed! Hover its roof to peek inside.',
    werewolfTitle: 'Werewolf Council · Live Control',
    werewolfPhases: {
      day_social: 'Day · Social Investigation',
      dusk_vote: 'Dusk · Exile Ballot',
      night_action: 'Night · Wolves & Guard',
      dawn_report: 'Dawn · Night Report',
    },
    werewolfRoles: {
      werewolf: 'Werewolf',
      seer: 'Seer',
      guard: 'Guard',
      witch: 'Witch',
      villager: 'Villager',
      hidden: 'Hidden Role',
    },
    werewolfNextPhaseBtn: 'Advance Phase',
    werewolfToggleHideBtn: (hidden) => (hidden ? 'God View: Reveal Roles' : 'Hide Roles (Mystery Mode)'),
    werewolfResetBtn: 'Restart Match',
    werewolfWinnerBanner: (winner) => (winner === 'wolves_win' ? 'Werewolves Win! Darkness claims the village.' : 'Villagers Win! Every werewolf has been exiled.'),
    werewolfAliveCount: (alive, total) => `Alive ${alive}/${total}`,
    werewolfExiledTag: 'Exiled',
    werewolfFallenTag: 'Fallen',
    werewolfLogLabels: {
      vote_exile: 'Exiled by Vote',
      night_attack: 'Night Attack',
      peaceful_night: 'Peaceful Night (Guarded)',
    },
    battleRoyaleTitle: 'Rising-Tide Battle Royale · Live Control',
    battleRoyaleTideLabel: (ring, max) => `Tide Ring · ${ring}/${max}`,
    battleRoyaleAdvanceBtn: 'Advance Tide & Clash',
    battleRoyaleResetBtn: 'Reset Match',
    battleRoyaleAliveCount: (alive, total) => `Survivors ${alive}/${total}`,
    battleRoyaleWinnerBanner: (name) => `Rescue Boat Arrived! ${name} is the lone champion!`,
    battleRoyaleLogLabels: {
      supply_claimed: 'Supply Found',
      skirmish: 'Skirmish',
      eliminated: 'Eliminated',
      boat_escape: 'Rescued Winner',
    },
}
