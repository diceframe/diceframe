export interface TownCopyDialogue {
  dialoguePlaceholder: string
  dialogueSend: string
  dialogueTrade: string
  dialogueGift: string
  dialogueContract: string
  dialogueClose: string
  contractHeader: string
  contractSeal: string
  contractTermsLabel: string
  contractPayoutLabel: string
  contractDurationLabel: string
  contractSign: string
  contractDecline: string
  contractSignedNotice: (name: string) => string
  items: Record<string, string>
  roles: Record<string, string>
  personalities: Record<string, string>
  greetings: Record<string, string>
  structures: Record<string, string>
  toasts: {
    noStamina: string
    needSeed: string
    needSoil: string
    cannotPlantHere: string
    harvested: (item: string, qty: number) => string
    watered: string
    tilled: string
    placed: (item: string) => string
    blockedTile: string
    sold: (item: string, gold: number) => string
    bought: (item: string, gold: number) => string
    notEnoughGold: string
    notEnoughItems: string
    crafted: (item: string) => string
    gifted: (npc: string) => string
    newDay: (day: number, payout: number) => string
    recoveredStamina: (amount: number) => string
  }
  npcReplies: {
    priceInquiry: (item: string, price: number) => string
    contractPrompt: (item: string, payout: number) => string
    friendlyChat: (name: string) => string
    rainComment: string
    nightComment: string
  }
  initialGazette: string[]
}

export const zhDialogue: TownCopyDialogue = {
  dialoguePlaceholder: '输入想说的话，比如询问行情、闲聊或谈供货合作…',
  dialogueSend: '发送',
  dialogueTrade: '打开集市',
  dialogueGift: '赠礼 (+好感)',
  dialogueContract: '拟定合作契约',
  dialogueClose: '告辞 [ESC]',
  contractHeader: '晨雾镇正式合作契约',
  contractSeal: '权威账本见证',
  contractTermsLabel: '约定条款',
  contractPayoutLabel: '每日固定分红 / 货款',
  contractDurationLabel: '履约期限',
  contractSign: '签字生效',
  contractDecline: '再考虑一下',
  contractSignedNotice: (name) => `已与 ${name} 签订合作契约并写入小镇账本！`,
  items: {
    seed_wheat: '黄金麦种',
    seed_berry: '晨露浆果种',
    wheat: '黄金小麦',
    berry: '晨露浆果',
    bread: '窑炉麦包',
    ale: '精酿麦酒',
    grilled_fish: '炭烤溪鱼',
    carp_feast: '锦鲤盛宴',
    iron_ore: '粗铁矿石',
    silver_ore: '秘银矿石',
    crystal: '星辉水晶',
    steel_ingot: '精炼钢锭',
    river_fish: '清溪河鱼',
    golden_carp: '金鳞锦鲤',
    wood: '原木',
    fence: '木栅栏',
    brew_barrel: '橡木酿酒桶',
    lamp: '铸铁暖光路灯',
    flower_pot: '陶土花盆',
    shop_stall: '自营木货摊',
  },
  roles: {
    smith: '铁匠铺主理人',
    innkeeper: '晨雾酒馆老板娘',
    merchant: '野心竞争商人',
    apprentice: '怀揣创业梦的学徒',
  },
  personalities: {
    smith: '手艺精湛、直爽重信诺，长期缺优质矿石与农具订单。',
    innkeeper: '消息灵通、精明热心，每晚酒馆都是全镇八卦与商机中心。',
    merchant: '嗅觉敏锐的对手商人，会紧盯高利润品类并随时准备抢单。',
    apprentice: '勤奋肯干但兜里没钱，愿意签长期帮工合同攒创业本金。',
  },
  greetings: {
    smith: '“叮当——正好歇口气！你这把锄头还顺手吗？最近铁矿涨得厉害，有好货源记得先找我。”',
    innkeeper: '“欢迎光临晨雾酒馆！听说北方商队这几天高价收精酿麦酒，手里有麦子可别贱卖了。”',
    merchant: '“呵，新来的农场主？晨雾镇的生意可没那么好做，咱们市场见真章。”',
    apprentice: '“早安！如果你地里忙不过来，或者缺人跑腿供货，给我开份合理工钱我就干！”',
  },
  structures: {
    farmhouse: '你的农舍',
    smithy: '艾琳铁匠铺',
    tavern: '晨雾酒馆',
    general_store: '杂货与集市',
    mine_entrance: '黑岩矿洞',
    notice_board: '小镇公告板',
  },
  toasts: {
    noStamina: '体力见底了！吃点浆果或点击右上角「入睡结算」迎接明天。',
    needSeed: '行囊里没有这种种子了，去集市 [M] 买一些吧。',
    needSoil: '需要先用「铁锄 [1]」把草地开垦成农田才能播种。',
    cannotPlantHere: '这块地已经被占用或无法耕种。',
    harvested: (item, qty) => `收获了 ${item} ×${qty}！`,
    watered: '农田已浇透水，明天作物会茁壮成长。',
    tilled: '开垦了一块松软的耕地。',
    placed: (item) => `已在领地摆放：${item}`,
    blockedTile: '这里有障碍物或水面，无法摆放。',
    sold: (item, gold) => `卖出 ${item}，收入 +${gold}G`,
    bought: (item, gold) => `购入 ${item}，花费 -${gold}G`,
    notEnoughGold: '金币不足！',
    notEnoughItems: '所需材料不足！',
    crafted: (item) => `制作成功：${item} ×1`,
    gifted: (npc) => `${npc} 开心收下了你的礼物，信任度提升了！`,
    newDay: (day, payout) =>
      payout > 0
        ? `新的一天（第 ${day} 日）到来！农田已结算，契约分红到账 +${payout}G。`
        : `清晨降临（第 ${day} 日），体力已完全恢复！`,
    recoveredStamina: (amount) => `品尝了美味浆果，恢复体力 +${amount}`,
  },
  npcReplies: {
    priceInquiry: (item, price) => `“按今天集市行情，${item} 大约能卖到 ${price}G 一份。要是赶上商队进镇还能再涨一截！”`,
    contractPrompt: (item, payout) => `“行啊，信得过你！如果你愿意长期合作，我可以按日结给你 ${payout}G（重点围绕 ${item} 业务）。点下方「拟定合作契约」咱们正式签字！”`,
    friendlyChat: (name) => `“今天镇上风挺舒服的。对了，${name} 最近一直在盘算怎么扩大生意，咱们回头酒馆接着聊！”`,
    rainComment: '“这场雨下得正是时候，今天省得自己一桶桶浇地了，快进屋暖暖吧。”',
    nightComment: '“天色不早了，路灯都亮起来啦。晚上来酒馆转转，大家都在那儿聊白天的买卖呢。”',
  },
  initialGazette: [
    '欢迎入住晨雾镇！先用铁锄 [1] 开垦农舍旁的草地，播下麦种并浇水吧。',
    '北方商队预告：近期精酿麦酒与晨露浆果收购需求旺盛。',
    '艾琳铁匠铺与晨雾酒馆已开门迎客，走近居民点击即可对话或拟定长期契约。',
  ],
}

export const enDialogue: TownCopyDialogue = {
  dialoguePlaceholder: 'Ask about prices, chat, or pitch a business deal…',
  dialogueSend: 'Send',
  dialogueTrade: 'Market',
  dialogueGift: 'Gift (+Trust)',
  dialogueContract: 'Draft Contract',
  dialogueClose: 'Leave [ESC]',
  contractHeader: 'Mistbrook Authoritative Contract',
  contractSeal: 'Ledger Verified',
  contractTermsLabel: 'Terms',
  contractPayoutLabel: 'Daily Payout',
  contractDurationLabel: 'Duration',
  contractSign: 'Sign & Seal',
  contractDecline: 'Later',
  contractSignedNotice: (name) => `Contract signed with ${name} and committed to ledger!`,
  items: {
    seed_wheat: 'Wheat Seeds',
    seed_berry: 'Mistberry Seeds',
    wheat: 'Golden Wheat',
    berry: 'Mistberry',
    bread: 'Hearth Bread',
    ale: 'Craft Ale',
    grilled_fish: 'Grilled River Fish',
    carp_feast: 'Golden Carp Feast',
    iron_ore: 'Iron Ore',
    silver_ore: 'Silver Ore',
    crystal: 'Starlight Crystal',
    steel_ingot: 'Steel Ingot',
    river_fish: 'River Fish',
    golden_carp: 'Golden Carp',
    wood: 'Timber',
    fence: 'Wood Fence',
    brew_barrel: 'Brew Barrel',
    lamp: 'Street Lamp',
    flower_pot: 'Flower Pot',
    shop_stall: 'Shop Stall',
  },
  roles: {
    smith: 'Master Blacksmith',
    innkeeper: 'Tavern Keeper',
    merchant: 'Rival Merchant',
    apprentice: 'Ambitious Apprentice',
  },
  personalities: {
    smith: 'Skilled and direct; always needs steady ore and tool partnerships.',
    innkeeper: 'Warm and well-informed; hears every rumor and market shift.',
    merchant: 'Sharp competitor tracking high-margin goods across town.',
    apprentice: 'Hardworking and eager to earn startup capital via fair contracts.',
  },
  greetings: {
    smith: '"Clang—good timing! How is your hoe holding up? Bring me ore or steady deals anytime."',
    innkeeper: '"Welcome to the tavern! Word is northern caravans are paying top coin for craft ale."',
    merchant: '"So you are the new homesteader? Let us see who wins the market this season."',
    apprentice: '"Morning! If your farm gets busy, sign a fair daily contract and I will pitch in."',
  },
  structures: {
    farmhouse: 'Your Farmhouse',
    smithy: "Aelin's Smithy",
    tavern: 'Mistbrook Tavern',
    general_store: 'General Market',
    mine_entrance: 'Deepstone Mine',
    notice_board: 'Notice Board',
  },
  toasts: {
    noStamina: 'Out of stamina! Eat berries or sleep to start a fresh day.',
    needSeed: 'Out of seeds! Buy more at the Market [M].',
    needSoil: 'Use the Hoe [1] to till grass before planting.',
    cannotPlantHere: 'Cannot farm on this tile.',
    harvested: (item, qty) => `Harvested ${item} ×${qty}!`,
    watered: 'Watered the plot. Crops will grow overnight.',
    tilled: 'Tilled fresh farmland.',
    placed: (item) => `Placed ${item}.`,
    blockedTile: 'This tile is blocked.',
    sold: (item, gold) => `Sold ${item} for +${gold}G`,
    bought: (item, gold) => `Bought ${item} for -${gold}G`,
    notEnoughGold: 'Not enough gold!',
    notEnoughItems: 'Missing required materials!',
    crafted: (item) => `Crafted ${item} ×1`,
    gifted: (npc) => `${npc} loved your gift! Trust increased.`,
    newDay: (day, payout) =>
      payout > 0
        ? `Day ${day} dawns! Crops updated and contract payout +${payout}G arrived.`
        : `Day ${day} dawns! Your stamina is fully restored.`,
    recoveredStamina: (amount) => `Ate fresh berries (+${amount} stamina).`,
  },
  npcReplies: {
    priceInquiry: (item, price) => `"Current market rate for ${item} is around ${price}G. Caravan days push it higher."`,
    contractPrompt: (item, payout) => `"Sounds fair! I can settle ${payout}G per day around ${item}. Hit Draft Contract to seal it!"`,
    friendlyChat: (name) => `"Nice breeze today. ${name} has been planning a bigger workshop—let us catch up at the tavern tonight!"`,
    rainComment: '"Rain saves us a morning of watering—good weather for brewing indoors."',
    nightComment: '"The lamps are glowing already. Stop by the tavern to hear the evening gossip."',
  },
  initialGazette: [
    'Welcome to Mistbrook! Till grass beside your farmhouse with [1], plant seeds, and water them.',
    'Caravan Watch: High demand expected for Craft Ale and Mistberries.',
    'Talk to residents to trade, gift, or sign authoritative daily contracts.',
  ],
}
