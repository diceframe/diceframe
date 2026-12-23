export interface TownCopyV4Cast {
    castRosterTitle: (n: number) => string
    castAddBlankBtn: string
    castAiGenBtn: string
    castImportDfBtn: string
    castDfPickerTitle: string
    castDfSearchPlaceholder: string
    castDfAddBtn: string
    castDfAddedBadge: string
    castDfEmptyHint: string
    castDfNoMatch: string
    castDfImportedToast: (name: string) => string
    castPickTemplateBtn: string
    castTplTabBuiltin: string
    castTplTabDf: string
    castTplAllWorlds: string
    castTplSearchPlaceholder: string
    castTplAppliedToast: (name: string) => string
    castClearAllBtn: string
    castRestoreDefaultBtn: string
    castEmptyHint: string
    castEditTitle: string
    castNameLabel: string
    castRoleLabel: string
    castPersonaLabel: string
    castGreetingLabel: string
    castAvatarLabel: string
    castSpriteLabel: string
    castDeleteBtn: string
    fateSeedExplainTitle: string
    fateSeedExplainBody: string
    worldSummaryMapLabel: string
    worldSummaryCastLabel: string
    worldSummaryLoreLabel: string
    worldSummaryAtmosLabel: string
    inspectorCustomizeBtn: string
    inspectorSaveBtn: string
    storytellerLabel: string
    storytellers: Record<'peaceful' | 'dramatic' | 'randy', { title: string; desc: string }>
    castForgeEnsembleBtn: string
    bulletinTabTitle: string
    bulletinTitlePlaceholder: string
    bulletinContentPlaceholder: string
    bulletinAnonLabel: string
    bulletinPostBtn: string
    bulletinPostedToast: string
    bulletinEmpty: string
    bulletinReadCount: (n: number) => string
    traitLabels: Record<string, string>
    goalLabels: Record<string, string>
    coreBeliefsTitle: string
}

export const zhV4Cast: TownCopyV4Cast = {
    castRosterTitle: (n) => `全镇居民阵容（共 ${n} 人 · 点击任意角色即可编辑姓名/头像/人设/行走图）`,
    castAddBlankBtn: '新建原创角色',
    castAiGenBtn: 'AI 灵感生成 1 人',
    castImportDfBtn: '导入 DF 角色卡',
    castDfPickerTitle: '从 DiceFrame 角色库导入居民',
    castDfSearchPlaceholder: '搜索角色名、职业或背景…',
    castDfAddBtn: '加入名录',
    castDfAddedBadge: '已加入',
    castDfEmptyHint: '暂无可导入的 DiceFrame 角色卡，请先在主界面「角色库」创建角色卡。',
    castDfNoMatch: '没有找到匹配的角色卡',
    castDfImportedToast: (name) => `已导入 DF 角色「${name}」到居民名录`,
    castPickTemplateBtn: '选择角色模板',
    castTplTabBuiltin: '预设角色模板',
    castTplTabDf: 'DF 角色卡',
    castTplAllWorlds: '全部世界',
    castTplSearchPlaceholder: '搜索模板姓名、身份或设定…',
    castTplAppliedToast: (name) => `已套用角色模板「${name}」`,
    castClearAllBtn: '清空从零自建',
    castRestoreDefaultBtn: '恢复默认阵容',
    castEmptyHint: '当前居民为空！点击「新建原创角色」或「AI 灵感生成 1 人」打造完全属于你的小镇阵容。',
    castEditTitle: '正在自定义角色',
    castNameLabel: '角色姓名',
    castRoleLabel: '身份头衔',
    castPersonaLabel: '性格设定与隐藏秘密',
    castGreetingLabel: '初见开场白',
    castAvatarLabel: '角色头像（支持上传任意图片自动居中裁剪）',
    castSpriteLabel: '21 帧行走形象（可选内置或上传绿幕图自动抠图）',
    castDeleteBtn: '移出本镇',
    fateSeedExplainTitle: '命运种子到底决定什么？',
    fateSeedExplainBody: '命运种子决定本局的幕后真凶归属、4 条隐藏线索埋藏在哪些居民与物件上，以及随机突发事件的分支走向。相同种子可复现同一桩悬案，换一个种子即开启全新真相。',
    worldSummaryMapLabel: '世界地图',
    worldSummaryCastLabel: '入驻居民',
    worldSummaryLoreLabel: '世界观词条',
    worldSummaryAtmosLabel: '开局氛围',
    inspectorCustomizeBtn: '换头像 / 换皮肤',
    inspectorSaveBtn: '保存档案修改',
    storytellerLabel: '叙事导演人格（决定世界随机事件节奏与突发连锁反应）',
    storytellers: {
      peaceful: { title: '田园慢热', desc: '温和日常为主，偶发集市热潮与友善访客，适合休闲观景' },
      dramatic: { title: '悬疑递进', desc: '节奏层层升温，暴雨迫使避雨撞面、匿名信与猜忌逐步爆发' },
      randy: { title: '兰迪·极度随机', desc: '彻底不可预测！天气骤变、飞来横财、突发绝交与神秘谣言随机降临' },
    },
    castForgeEnsembleBtn: '一键随机生成全镇群像',
    bulletinTabTitle: '镇心物理公告栏 & 匿名书信',
    bulletinTitlePlaceholder: '告示或匿名信标题（如：昨夜桥头异响）',
    bulletinContentPlaceholder: '写下公告、线索或钓鱼假情报——居民路过阅读后才会记入脑中并传谣...',
    bulletinAnonLabel: '以「匿名」张贴（猜忌者会怀疑真伪，八卦者会添油加醋）',
    bulletinPostBtn: '张贴上墙',
    bulletinPostedToast: '已张贴到镇心公告栏！居民路过阅读后将产生连锁反应',
    bulletinEmpty: '公告栏暂空。贴一张公开告示或匿名假情报，观察居民如何读到并四处传播！',
    bulletinReadCount: (n) => `已有 ${n} 位居民路过读过`,
    traitLabels: {
      gossiper: '八卦狂',
      secretive: '深藏不露',
      hotheaded: '暴脾气',
      frugal: '精打细算',
      romantic: '多情浪漫',
      night_owl: '夜猫子',
      curious: '好奇宝宝',
      loyal: '重情重义',
      skeptic: '多疑谨慎',
      generous: '豪爽大方',
    },
    goalLabels: {
      gather_rumor: '打探全镇风声',
      earn_gold: '经营生计攒钱',
      protect_secret: '暗中守住秘密',
      seek_ally: '寻找可信同盟',
      inspect_square: '巡看广场告示',
      rest_indoors: '回屋歇息避雨',
      keep_appointment: '前往约见地点赴约',
    },
    coreBeliefsTitle: '夜间反思 · 核心信念',
}

export const enV4Cast: TownCopyV4Cast = {
    castRosterTitle: (n) => `Full Town Roster (${n} residents · click anyone to edit name, portrait, persona & sprite)`,
    castAddBlankBtn: 'New Original Character',
    castAiGenBtn: 'AI Spark 1 Resident',
    castImportDfBtn: 'Import DF Card',
    castDfPickerTitle: 'Import Residents from DiceFrame Cards',
    castDfSearchPlaceholder: 'Search by name, class, or background…',
    castDfAddBtn: 'Add to Cast',
    castDfAddedBadge: 'Added',
    castDfEmptyHint: 'No DiceFrame character cards found yet. Create one in the main Character Library first.',
    castDfNoMatch: 'No matching character cards',
    castDfImportedToast: (name) => `Imported DF card "${name}" into cast roster`,
    castPickTemplateBtn: 'Pick Template',
    castTplTabBuiltin: 'Preset Templates',
    castTplTabDf: 'DF Cards',
    castTplAllWorlds: 'All Worlds',
    castTplSearchPlaceholder: 'Search template name, role, or bio…',
    castTplAppliedToast: (name) => `Applied character template "${name}"`,
    castClearAllBtn: 'Clear & Build From Scratch',
    castRestoreDefaultBtn: 'Restore Defaults',
    castEmptyHint: 'Roster is empty! Add your own original characters or click AI Spark to build from scratch.',
    castEditTitle: 'Customizing Resident',
    castNameLabel: 'Name',
    castRoleLabel: 'Role Title',
    castPersonaLabel: 'Personality & Secret',
    castGreetingLabel: 'Opening Greeting',
    castAvatarLabel: 'Portrait (upload any image for auto square crop)',
    castSpriteLabel: '21-Frame Walk Sprite (pick built-in or upload green-screen)',
    castDeleteBtn: 'Remove',
    fateSeedExplainTitle: 'What Does Fate Seed Actually Control?',
    fateSeedExplainBody: 'Fate Seed deterministically assigns the culprit, hides the 4 investigation clues across residents & objects, and branches random drama twists. Share a seed to replay the same mystery, or reroll for a brand-new truth.',
    worldSummaryMapLabel: 'World Map',
    worldSummaryCastLabel: 'Residents',
    worldSummaryLoreLabel: 'Lore Entries',
    worldSummaryAtmosLabel: 'Atmosphere',
    inspectorCustomizeBtn: 'Swap Portrait / Sprite',
    inspectorSaveBtn: 'Save Profile',
    storytellerLabel: 'AI Storyteller Personality (paces organic random world twists)',
    storytellers: {
      peaceful: { title: 'Peaceful Pastoral', desc: 'Cozy rhythms, gentle weather shifts, and friendly visitors' },
      dramatic: { title: 'Dramatic Arc', desc: 'Escalating tension: sudden rain shelters, anonymous tips & rivalries' },
      randy: { title: 'Randy Chaos', desc: 'Pure unpredictability—storms, windfalls, sudden feuds & wild rumors' },
    },
    castForgeEnsembleBtn: 'Roll Full Original Cast',
    bulletinTabTitle: 'Town Bulletin Board & Anonymous Notes',
    bulletinTitlePlaceholder: 'Notice or anonymous letter title...',
    bulletinContentPlaceholder: 'Post a notice, clue, or bait rumor—residents only learn it after walking past and reading...',
    bulletinAnonLabel: 'Post Anonymously (skeptics doubt it, gossipers amplify it)',
    bulletinPostBtn: 'Pin to Board',
    bulletinPostedToast: 'Pinned to the town square bulletin board!',
    bulletinEmpty: 'Board is empty. Pin a public notice or anonymous bait rumor and watch residents spread it!',
    bulletinReadCount: (n) => `Read by ${n} resident(s)`,
    traitLabels: {
      gossiper: 'Gossiper',
      secretive: 'Secretive',
      hotheaded: 'Hotheaded',
      frugal: 'Frugal',
      romantic: 'Romantic',
      night_owl: 'Night Owl',
      curious: 'Curious',
      loyal: 'Loyal',
      skeptic: 'Skeptic',
      generous: 'Generous',
    },
    goalLabels: {
      gather_rumor: 'Gathering town rumors',
      earn_gold: 'Saving up gold',
      protect_secret: 'Guarding a secret',
      seek_ally: 'Seeking a trusted ally',
      inspect_square: 'Checking the square board',
      rest_indoors: 'Sheltering & resting indoors',
      keep_appointment: 'Heading to scheduled rendezvous',
    },
    coreBeliefsTitle: 'Nightly Reflections · Core Beliefs',
}
