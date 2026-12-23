export interface TownCopyV4Story {
    // Phase 2: Multi-Scenario State Machines & Deep Social Links
    scenarioKindLabel: string
    scenarioKinds: Record<'mystery' | 'council_vote' | 'relic_hunt' | 'werewolf' | 'battle_royale' | 'slice_of_life', { title: string; desc: string }>
    scenarioConsoleTabTitle: string
    confrontTitle: string
    confrontNoClues: string
    confrontSelectClue: string
    confrontBtn: string
    confrontClearedBadge: string
    confrontBonusBadge: (n: number) => string
    confrontOutcomeLabels: Record<string, string>
    councilTitle: string
    councilTopics: Record<string, string>
    councilPhases: Record<string, string>
    councilNextPhaseBtn: string
    councilResetBtn: string
    councilLobbyBtn: string
    councilLobbySuccess: string
    councilLobbyFail: string
    councilReasonLabels: Record<string, string>
    councilWinnerBanner: (name: string) => string
    relicTitle: string
    relicNames: Record<string, string>
    relicHolderLabel: string
    relicTradeBtn: string
    relicStealBtn: string
    relicAllyBtn: string
    relicOwnedBadge: string
    relicActionSuccess: string
    relicActionFail: string
    relicNotEnoughGold: string
    socialActionsTitle: string
    socialPossessBtn: string
    socialUnpossessBtn: string
    socialFollowBtn: string
    socialUnfollowBtn: string
    socialAppointTitle: string
    socialAppointBtn: string
    socialCancelAppointBtn: string
    socialPossessedToast: (name: string) => string
    socialUnpossessedToast: string
    socialFollowToast: (name: string) => string
    socialAppointToast: string
    // Phase 3: Smart Auto-Walkable, Drag-Box Rooms & World Props
    forgeAutoRoadBtn: string
    forgeAutoRoadToast: (pct: number, rooms: number) => string
    forgeBrushBoxLabel: string
    forgeRoomNamePlaceholder: string
    forgeRoomIndoorLabel: string
    forgeRoomCount: (n: number) => string
    forgeTabProps: string
    forgePropsHint: string
}

export const zhV4Story: TownCopyV4Story = {
    scenarioKindLabel: '核心规则剧本状态机（决定全镇的博弈目标与核心玩法）',
    scenarioKinds: {
      mystery: { title: 'TRPG 悬疑破案', desc: '线索搜查 + 出示证物当面质证 + 真凶暗中贴匿名信栽赃反侦察' },
      werewolf: { title: '雪夜狼人杀局', desc: '白天社交试探 → 黄昏放逐投票 → 暗夜猎杀与守卫 → 黎明结算' },
      battle_royale: { title: '荒岛涨潮大逃杀', desc: '5 圈海潮逐步吞没海滩，补给漂流交锋直至救援船抵达' },
      council_vote: { title: '议事公投博弈', desc: '白天游说拉票 → 演说 → 公开投票（可见选民心里盘算）→ 终局裁决' },
      relic_hunt: { title: '唯一秘宝争夺', desc: '全镇仅 1 件核心秘宝落入居民口袋，可交易换取、潜行顺走或结盟共守' },
      slice_of_life: { title: '悠闲日常慢生活', desc: '无倒计时、无凶案淘汰；喝茶逛集、种田造镇、围炉夜话的治愈慢节奏' },
    },
    scenarioConsoleTabTitle: '剧本博弈台',
    confrontTitle: '出示证物当面质证',
    confrontNoClues: '尚未发现线索：先按 [2] 掷骰搜查角色或物件拿到证物，即可回来当面摊牌！',
    confrontSelectClue: '选择要出示的已发现证物',
    confrontBtn: '当面出示证物',
    confrontClearedBadge: '已核实不在场证明',
    confrontBonusBadge: (n) => `质证破防优势 +${n}`,
    confrontOutcomeLabels: {
      culprit_shaken: '神色骤变露出致命破绽！（后续指证获得大幅优势）',
      culprit_deflected: '强作镇定岔开话题，但眼神已有动摇',
      alibi_confirmed: '坦然亮出人证物证，已洗清嫌疑',
    },
    councilTitle: '全镇议事公投博弈',
    councilTopics: {
      curfew_decree: '议题：是否推行子时宵禁令',
      bridge_toll: '议题：渡口石桥修缮与过桥税归属',
      festival_steward: '议题：推举灯会总管执事',
      archive_key: '议题：宗卷阁密匙保管权归属',
    },
    councilPhases: {
      campaign: '第一阶段 · 白天拉票',
      speeches: '第二阶段 · 广场演说',
      voting: '第三阶段 · 公开唱票',
      verdict: '第四阶段 · 终局裁决',
    },
    councilNextPhaseBtn: '推进至下一议程',
    councilResetBtn: '发起新一轮公投',
    councilLobbyBtn: '游说此人投票',
    councilLobbySuccess: '游说成功！对方已暗中承诺改投你支持的候选人',
    councilLobbyFail: '游说未果，对方仍坚持自己原本的盘算',
    councilReasonLabels: {
      persuaded_by_player: '被你白天说服拉票',
      self_interest: '暗中为自己谋权',
      skeptic_protest: '怀疑其他人别有用心',
      loyal_friend: '念及平日交情相挺',
    },
    councilWinnerBanner: (name) => `本轮公投胜出执事：${name}（裁决已自动张贴至镇心公告栏）`,
    relicTitle: '唯一稀缺秘宝争夺',
    relicNames: {
      jade_seal: '青云古玉印',
      brass_astrolabe: '黄铜星盘秘仪',
      starlight_compass: '星辉罗盘',
      crimson_key: '赤金密库钥匙',
    },
    relicHolderLabel: '当前秘密持有者',
    relicTradeBtn: '80G 交涉换取（游说）',
    relicStealBtn: '暗中顺走（潜行）',
    relicAllyBtn: '结盟共保秘宝（洞察）',
    relicOwnedBadge: '唯一秘宝已落入你手中！',
    relicActionSuccess: '行动得手！秘宝归属格局已改写',
    relicActionFail: '行动败露或交涉失败，持有者警觉大增！',
    relicNotEnoughGold: '金币不足 80G，可尝试潜行顺走或说服结盟',
    socialActionsTitle: '化身深度互动（附身 / 结伴 / 约见）',
    socialPossessBtn: '附身亲演此人',
    socialUnpossessBtn: '退出附身还原',
    socialFollowBtn: '邀其同行跟我走',
    socialUnfollowBtn: '结束结伴同行',
    socialAppointTitle: '定时定点约见碰头',
    socialAppointBtn: '约定此处碰头',
    socialCancelAppointBtn: '取消约见',
    socialPossessedToast: (name) => `已附身接管「${name}」，现在你可以以 TA 的身份漫步全镇！`,
    socialUnpossessedToast: '已退出附身，恢复你的本尊化身',
    socialFollowToast: (name) => `「${name}」已答应与你结伴同行，开启化身模式走动即可看见 TA 跟在身旁！`,
    socialAppointToast: '已定下约见！对方已调整日程立刻赶往约定地点',
    forgeAutoRoadBtn: '一键智能识别道路',
    forgeAutoRoadToast: (pct, rooms) => `智能提取完成：可行走道路占比 ${pct}%，并推断出 ${rooms} 处建筑区域`,
    forgeBrushBoxLabel: '拖拽框选建筑区',
    forgeRoomNamePlaceholder: '输入建筑/房间名称（如：临河茶楼）',
    forgeRoomIndoorLabel: '室内避雨区',
    forgeRoomCount: (n) => `已标注建筑区 (${n})`,
    forgeTabProps: '实体道具摆放',
    forgePropsHint: '选择下方道具原型，点击右侧地图任意道路/广场空地即可实景落地（自动防堵门防堆叠，篝火与灯柱在夜晚会真实发光）',
}

export const enV4Story: TownCopyV4Story = {
    scenarioKindLabel: 'Core Scenario Rule Engine (drives the town win condition & drama)',
    scenarioKinds: {
      mystery: { title: 'TRPG Mystery Case', desc: 'Clue checks, face-to-face evidence confrontation & culprit counterplay' },
      werewolf: { title: 'Snow-Night Werewolf', desc: 'Day social probing -> Dusk exile vote -> Night wolves & guard -> Dawn report' },
      battle_royale: { title: 'Rising-Tide Battle Royale', desc: '5-ring ocean tide shrinks the island with supply drops & clashes until rescue' },
      council_vote: { title: 'Council Vote Politics', desc: 'Lobby voters by day -> Speeches -> Public ballot with inner thoughts -> Verdict' },
      relic_hunt: { title: 'Unique Relic Hunt', desc: 'One scarce relic sits in a resident pocket—trade, steal, or forge an alliance' },
      slice_of_life: { title: 'Cozy Slice-of-Life', desc: 'Zero countdowns or eliminations—relaxed tea chats, building & peaceful daily life' },
    },
    scenarioConsoleTabTitle: 'Scenario Engine',
    confrontTitle: 'Face-to-Face Evidence Confrontation',
    confrontNoClues: 'No clues discovered yet—press [2] to investigate residents or objects first!',
    confrontSelectClue: 'Pick a discovered clue to present',
    confrontBtn: 'Present Evidence',
    confrontClearedBadge: 'Alibi Cleared',
    confrontBonusBadge: (n) => `Confrontation Bonus +${n}`,
    confrontOutcomeLabels: {
      culprit_shaken: 'Visibly rattled—major crack in their alibi! (+3 bonus)',
      culprit_deflected: 'Deflected smoothly, though tension rose.',
      alibi_confirmed: 'Solid alibi verified—suspect cleared.',
    },
    councilTitle: 'Town Council Vote Game',
    councilTopics: {
      curfew_decree: 'Motion: Enforce Midnight Curfew',
      bridge_toll: 'Motion: Bridge Repair & Toll Stewardship',
      festival_steward: 'Motion: Elect Lantern Festival Steward',
      archive_key: 'Motion: Custody of the Archive Vault Key',
    },
    councilPhases: {
      campaign: 'Phase 1 · Lobbying',
      speeches: 'Phase 2 · Square Speeches',
      voting: 'Phase 3 · Open Ballots',
      verdict: 'Phase 4 · Final Verdict',
    },
    councilNextPhaseBtn: 'Advance Phase',
    councilResetBtn: 'Start New Council Round',
    councilLobbyBtn: 'Lobby Voter',
    councilLobbySuccess: 'Lobbying succeeded! Voter pledged to back your candidate.',
    councilLobbyFail: 'Unconvinced—the voter sticks to their own plan.',
    councilReasonLabels: {
      persuaded_by_player: 'Persuaded by your lobbying',
      self_interest: 'Backing their own ambition',
      skeptic_protest: 'Doubts the rival candidates',
      loyal_friend: 'Loyal to a trusted friend',
    },
    councilWinnerBanner: (name) => `Elected Council Winner: ${name} (posted to the Town Bulletin Board)`,
    relicTitle: 'Unique Scarce Relic Hunt',
    relicNames: {
      jade_seal: 'Ancient Jade Seal',
      brass_astrolabe: 'Brass Astrolabe',
      starlight_compass: 'Starlight Compass',
      crimson_key: 'Crimson Vault Key',
    },
    relicHolderLabel: 'Current Secret Holder',
    relicTradeBtn: 'Trade 80G (Persuasion)',
    relicStealBtn: 'Pickpocket (Stealth)',
    relicAllyBtn: 'Forge Pact (Insight)',
    relicOwnedBadge: 'You hold the unique relic!',
    relicActionSuccess: 'Success! Relic ownership shifted.',
    relicActionFail: 'Failed! The holder grew suspicious.',
    relicNotEnoughGold: 'Need 80G to trade—try Stealth or Alliance instead.',
    socialActionsTitle: 'Deep Avatar Interactions',
    socialPossessBtn: 'Possess Resident',
    socialUnpossessBtn: 'Exit Possession',
    socialFollowBtn: 'Ask to Follow Me',
    socialUnfollowBtn: 'Stop Following',
    socialAppointTitle: 'Schedule Rendezvous',
    socialAppointBtn: 'Set Meeting Point',
    socialCancelAppointBtn: 'Cancel Meeting',
    socialPossessedToast: (name) => `Now possessing ${name}—walk around town in their shoes!`,
    socialUnpossessedToast: 'Exited possession and returned to your own avatar.',
    socialFollowToast: (name) => `${name} is now following you! Walk in Avatar Mode to explore together.`,
    socialAppointToast: 'Appointment set! Resident is heading to the meeting spot.',
    forgeAutoRoadBtn: 'Auto-Detect Roads',
    forgeAutoRoadToast: (pct, rooms) => `Extracted ${pct}% walkable roads & suggested ${rooms} building zones.`,
    forgeBrushBoxLabel: 'Drag-Box Room',
    forgeRoomNamePlaceholder: 'Building or room name (e.g. Riverside Teahouse)',
    forgeRoomIndoorLabel: 'Indoor Rain Shelter',
    forgeRoomCount: (n) => `Labeled Rooms (${n})`,
    forgeTabProps: 'World Props',
    forgePropsHint: 'Choose a prop archetype and click the map preview to place it live in the world (campfires & lanterns glow at night!).',
}
