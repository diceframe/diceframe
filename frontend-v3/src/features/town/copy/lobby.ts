export interface TownCopyLobby {
  brandTitle: string
  brandSubtitle: string
  backToDiceframe: string
  lobbyContinue: string
  lobbyNewTown: string
  lobbyJoinFriend: string
  lobbySettings: string
  lobbySavesTitle: string
  lobbyEmptyHint: string
  lobbyDeleteConfirm: string
  lobbyDelete: string
  lobbyEnter: string
  lobbyOfficialBadge: string
  lobbySeedLabel: string
  lobbySeedPlaceholder: string
  lobbyRandomSeed: string
  lobbyTownNameLabel: string
  lobbyTownNameDefault: string
  lobbyThemeLabel: string
  lobbyBiomeLabel: string
  lobbyLorebooksOptional: string
  lobbyCreateConfirm: string
  questTrackerTitle: string
  questAllDone: string
  questCompletedToast: (title: string, gold: number) => string
  welcomeGotIt: string
  caravanBannerArrived: (name: string) => string
  caravanCountdown: (name: string, days: number) => string
  caravanBidTitle: string
  caravanBidLabel: string
  caravanBidSubmit: string
  caravanWonToast: (earned: number, playerBid: number, rivalBid: number) => string
  caravanLostToast: (playerBid: number, rivalBid: number) => string
  projectHeader: string
  projectProgress: (wood: number, reqWood: number, gold: number, reqGold: number) => string
  projectNamePlaceholder: string
  projectContributeBtn: string
  projectCompletedBadge: (name: string) => string
  dfBridgeTitle: string
  dfImportCharacterTitle: string
  dfImportCharacterEmpty: string
  dfImportCharacterBtn: string
  dfImportCharacterDone: (name: string) => string
  dfLorebooksTitle: string
  dfLorebooksEmpty: string
  dfLorebooksSaved: string
  foodDiminishedHint: string
  dialogueAiBadgeLlm: (model: string, loreHits: number) => string
  dialogueAiBadgeFallback: string
  dialogueSending: string
  toolUpgradeTitle: string
  toolUpgradeBtn: (nextLevel: number, gold: number, ore: number) => string
  toolUpgradeMax: string
  toolUpgradedToast: (level: number) => string
  fishedToast: (item: string) => string
  minedToast: (item: string, qty: number) => string
  mailboxTitle: string
  mailboxEmpty: string
  mailboxClaimBtn: string
  mailboxClaimedToast: (gold: number) => string
  mailNotes: Record<string, string>
  shareTitle: string
  shareDesc: string
  shareEnableBtn: string
  shareCopyBtn: string
  shareDisableBtn: string
  shareCopiedToast: string
  onlinePeersBadge: (count: number) => string
  exportNpcBtn: string
  exportNpcToast: (name: string) => string
  fishHintTag: string
}

export const zhLobby: TownCopyLobby = {
  brandTitle: '世界志 · 晨雾镇',
  brandSubtitle: 'DiceFrame 生态 AI 模拟小镇样板间',
  backToDiceframe: '返回 DiceFrame',
  lobbyContinue: '继续小镇生活',
  lobbyNewTown: '创建 / 种子造镇',
  lobbyJoinFriend: '加入好友小镇',
  lobbySettings: '美术与模型说明',
  lobbySavesTitle: '我的小镇存档',
  lobbyEmptyHint: '还没有创建小镇，点击上方按钮开启第一块领地。',
  lobbyDeleteConfirm: '确定删除这座小镇存档吗？',
  lobbyDelete: '删除',
  lobbyEnter: '进入小镇',
  lobbyOfficialBadge: '官方示范',
  lobbySeedLabel: '地图种子码',
  lobbySeedPlaceholder: '留空或输入任意字符，如 MIST-2026',
  lobbyRandomSeed: '随机种子',
  lobbyTownNameLabel: '小镇名称',
  lobbyTownNameDefault: '晨雾镇',
  lobbyThemeLabel: '世界题材与风貌模板',
  lobbyBiomeLabel: '地形风貌',
  lobbyLorebooksOptional: '绑定 DiceFrame 世界书（可选，对话自动注入设定）',
  lobbyCreateConfirm: '生成并入住',
  questTrackerTitle: '当前目标',
  questAllDone: '新手目标全部达成！自由扩建与竞标称霸全镇吧。',
  questCompletedToast: (title, gold) => `目标达成「${title}」！奖励 +${gold}G`,
  welcomeGotIt: '明白，开始打理领地！',
  caravanBannerArrived: (name) => `${name} 已进镇！按 [M] 参与密封竞价抢大单`,
  caravanCountdown: (name, days) => `${name} 还有 ${days} 天进镇收购`,
  caravanBidTitle: '商队密封逆向竞标（报价比竞争对手更低即中标）',
  caravanBidLabel: '你的单价报价（G）',
  caravanBidSubmit: '提交密封报价',
  caravanWonToast: (earned, playerBid, rivalBid) => `竞标大胜！你报价 ${playerBid}G 击败对手 ${rivalBid}G，入账 +${earned}G！`,
  caravanLostToast: (playerBid, rivalBid) => `竞争对手以 ${rivalBid}G 抢走了大单（你的报价 ${playerBid}G），下次更狠一点！`,
  projectHeader: '全镇复兴冠名工程',
  projectProgress: (wood, reqWood, gold, reqGold) => `建材 ${wood}/${reqWood} · 资金 ${gold}/${reqGold}G`,
  projectNamePlaceholder: '输入建成后的永久冠名…',
  projectContributeBtn: '捐助 4 原木 + 40G',
  projectCompletedBadge: (name) => `已竣工并永久冠名「${name}」`,
  dfBridgeTitle: 'DiceFrame 生态联动（只读无污染）',
  dfImportCharacterTitle: '从 DF 角色卡库邀请居民入住',
  dfImportCharacterEmpty: '当前 DF 角色卡库暂无卡片，去 DF「角色」页导入 ST 卡或新建角色卡即可邀请！',
  dfImportCharacterBtn: '邀请入住',
  dfImportCharacterDone: (name) => `${name} 已从 DiceFrame 角色卡搬入小镇！`,
  dfLorebooksTitle: '绑定 DF 世界书作为小镇背景百科',
  dfLorebooksEmpty: '当前 DF 尚无世界书，前往 DF「世界资料」创建后即可勾选绑定。',
  dfLorebooksSaved: '小镇世界书绑定已更新！',
  foodDiminishedHint: '（近期吃腻了同类食物，体力回复减半）',
  dialogueAiBadgeLlm: (model, loreHits) => (loreHits > 0 ? `DF AI · ${model} · 世界书×${loreHits}` : `DF AI · ${model}`),
  dialogueAiBadgeFallback: '本地规则响应（在 DF 设置配好模型即自动切换真 AI）',
  dialogueSending: '对方正在思考…',
  toolUpgradeTitle: '铁匠工坊 · 农具升级',
  toolUpgradeBtn: (lvl, gold, ore) => `升级至 Lv.${lvl}（消耗 ${gold}G + ${ore} 铁矿）`,
  toolUpgradeMax: '已锻造至最高级大师农具（劳作体力消耗减半 + 采矿翻倍）',
  toolUpgradedToast: (lvl) => `农具已升级至 Lv.${lvl}！劳作更省力、挖矿产量提升！`,
  fishedToast: (item) => `钓到了一尾新鲜的 ${item}！`,
  minedToast: (item, qty) => `敲下矿石：${item} ×${qty}！`,
  mailboxTitle: '居民来信与馈赠',
  mailboxEmpty: '信箱里暂无未读来信，过几天邻居们会给你写信或送物资。',
  mailboxClaimBtn: '查收赠礼',
  mailboxClaimedToast: (gold) => `已查收居民来信与物资（+${gold}G）！`,
  mailNotes: {
    tip_rival: '听说对手商人在暗中炒高热门商品，顺手送你点物资备战！',
    rain_gift: '雨天路滑不用浇地，送你几份储备材料，晚上客栈/酒馆见！',
  },
  shareTitle: '好友联机（复用 DF 单端口 9876 / 隧道）',
  shareDesc: '开启后复制分享链接发给好友（局域网或开启 DF 隧道穿透即可），好友免登录直接全屏进镇实时同步。',
  shareEnableBtn: '开启联机分享',
  shareCopyBtn: '复制邀请链接',
  shareDisableBtn: '关闭联机',
  shareCopiedToast: '好友联机链接已复制到剪贴板！',
  onlinePeersBadge: (count) => `在线 ${count} 人`,
  exportNpcBtn: '导出 DF 角色卡',
  exportNpcToast: (name) => `已将 ${name} 导出为 DiceFrame 角色卡 JSON！`,
  fishHintTag: '点击水边可钓鱼 · 点击矿洞/矿石可挖矿',
}

export const enLobby: TownCopyLobby = {
  brandTitle: 'Diceframe Worlds · Mistbrook',
  brandSubtitle: 'AI Social Farming Sandbox Prototype',
  backToDiceframe: 'Back to DiceFrame',
  lobbyContinue: 'Continue Town',
  lobbyNewTown: 'New / Seed Town',
  lobbyJoinFriend: 'Join Friend',
  lobbySettings: 'Art & AI Notes',
  lobbySavesTitle: 'Your Towns',
  lobbyEmptyHint: 'No towns yet. Start your first homestead above.',
  lobbyDeleteConfirm: 'Delete this town save permanently?',
  lobbyDelete: 'Delete',
  lobbyEnter: 'Enter Town',
  lobbyOfficialBadge: 'Official Demo',
  lobbySeedLabel: 'World Seed',
  lobbySeedPlaceholder: 'Any text, e.g. MIST-2026',
  lobbyRandomSeed: 'Random Seed',
  lobbyTownNameLabel: 'Town Name',
  lobbyTownNameDefault: 'Mistbrook',
  lobbyThemeLabel: 'World Theme',
  lobbyBiomeLabel: 'Biome',
  lobbyLorebooksOptional: 'Bind DiceFrame Lorebooks (Optional)',
  lobbyCreateConfirm: 'Generate & Move In',
  questTrackerTitle: 'Current Goal',
  questAllDone: 'All starter goals completed! Expand your homestead and win auctions.',
  questCompletedToast: (title, gold) => `Goal complete: ${title} (+${gold}G)!`,
  welcomeGotIt: 'Got it, let us begin!',
  caravanBannerArrived: (name) => `${name} arrived! Press [M] for sealed reverse auction`,
  caravanCountdown: (name, days) => `${name} arrives in ${days} day(s)`,
  caravanBidTitle: 'Sealed Reverse Auction (Undercut your rival to win)',
  caravanBidLabel: 'Your Unit Bid (G)',
  caravanBidSubmit: 'Submit Sealed Bid',
  caravanWonToast: (earned, playerBid, rivalBid) => `Won auction! Your ${playerBid}G beat rival ${rivalBid}G (+${earned}G)!`,
  caravanLostToast: (playerBid, rivalBid) => `Rival won with ${rivalBid}G vs your ${playerBid}G.`,
  projectHeader: 'Town Restoration & Naming Project',
  projectProgress: (wood, reqWood, gold, reqGold) => `Timber ${wood}/${reqWood} · Gold ${gold}/${reqGold}G`,
  projectNamePlaceholder: 'Custom monument name…',
  projectContributeBtn: 'Contribute 4 Timber + 40G',
  projectCompletedBadge: (name) => `Completed & Named "${name}"`,
  dfBridgeTitle: 'DiceFrame Ecosystem Bridges (Read-Only)',
  dfImportCharacterTitle: 'Invite Residents from DF Character Cards',
  dfImportCharacterEmpty: 'No DF character cards found yet. Add or import ST cards in DiceFrame first.',
  dfImportCharacterBtn: 'Invite',
  dfImportCharacterDone: (name) => `${name} moved into town from your DF card library!`,
  dfLorebooksTitle: 'Bind DF Lorebooks as Town Knowledge',
  dfLorebooksEmpty: 'No DF lorebooks found yet.',
  dfLorebooksSaved: 'Town lorebook bindings updated.',
  foodDiminishedHint: ' (ate the same food recently: halved recovery)',
  dialogueAiBadgeLlm: (model, loreHits) => (loreHits > 0 ? `DF AI · ${model} · Lore×${loreHits}` : `DF AI · ${model}`),
  dialogueAiBadgeFallback: 'Local fallback (configure an AI provider in DF Settings for live LLM)',
  dialogueSending: 'Thinking…',
  toolUpgradeTitle: 'Smithy · Tool Upgrade',
  toolUpgradeBtn: (lvl, gold, ore) => `Upgrade to Lv.${lvl} (${gold}G + ${ore} Ore)`,
  toolUpgradeMax: 'Max Master Tools (half stamina cost & double ore yield)',
  toolUpgradedToast: (lvl) => `Tools upgraded to Lv.${lvl}!`,
  fishedToast: (item) => `Caught a fresh ${item}!`,
  minedToast: (item, qty) => `Mined ${item} ×${qty}!`,
  mailboxTitle: 'Resident Letters & Gifts',
  mailboxEmpty: 'No unread letters yet. Neighbors send tips & gifts every few days.',
  mailboxClaimBtn: 'Claim Gift',
  mailboxClaimedToast: (gold) => `Claimed letter gift (+${gold}G)!`,
  mailNotes: {
    tip_rival: 'Heard the rival merchant is cornering prices—sending some supplies to help!',
    rain_gift: 'Rainy day off from watering—enjoy these extra supplies!',
  },
  shareTitle: 'Multiplayer Share (Single-Port 9876 / Tunnel)',
  shareDesc: 'Share this link over LAN or your active DF tunnel so friends can join full-screen in real time.',
  shareEnableBtn: 'Enable Share Link',
  shareCopyBtn: 'Copy Invite Link',
  shareDisableBtn: 'Disable Share',
  shareCopiedToast: 'Town invite link copied!',
  onlinePeersBadge: (count) => `${count} online`,
  exportNpcBtn: 'Export DF Card',
  exportNpcToast: (name) => `Exported ${name} as a DiceFrame character card JSON!`,
  fishHintTag: 'Click water to fish · Click mine / ore rocks to mine',
}
