export interface TownCopyV2 {
    playSim: string
    pauseSim: string
    nextBeat: string
    paceHint: (speed: number) => string
    runningBadge: string
    pausedBadge: string
    worldIntroBtn: string
    worldIntroTitle: string
    godDirectorBtn: string
    enterAvatarBtn: string
    exitAvatarBtn: string
    marketDockBtn: string
    menuDockBtn: string
    mindBadge: string
    followCamBtn: string
    followingBadge: string
    unfollowCamBtn: string
    liveFeedTitle: string
    liveFeedEmpty: string
    liveFeedToggle: string
    inspectorTabs: {
      live: string
      relations: string
      director: string
      avatar: string
    }
    whisperLabel: string
    whisperPlaceholder: string
    whisperSendBtn: string
    whisperSentToast: (name: string) => string
    editProfileTitle: string
    editRoleLabel: string
    editPersonalityLabel: string
    saveProfileBtn: string
    profileSavedToast: (name: string) => string
    sandboxOpenBtn: string
    sandboxTitle: string
    sandboxSubtitle: string
    sandboxDisguiseLabel: string
    sandboxDisguises: string[]
    sandboxInputPlaceholder: string
    sandboxSendBtn: string
    sandboxResetBtn: string
    godEventsTitle: string
    godEventsSubtitle: string
    godEventCards: Array<{ kind: string; title: string; desc: string; tone: string }>
    customEventPlaceholder: string
    noRelationsYet: string
    noSpeechYet: string
    noMemoriesYet: string
    regionNames: Record<string, string>
    stageListening: string
    avatarBarHint: string
    avatarModeToastOn: string
    avatarModeToastOff: string
    zoomReset: string
    liveModeBtn: string
    replayModeBtn: string
    replayScrubLabel: (idx: number, total: number) => string
    replayEmpty: string
    forkTimelineBtn: string
    forkedToast: (name: string) => string
    cluesTitle: string
    cluesLocked: string
    clueUnlockedToast: (title: string) => string
    needsLabels: { energy: string; social: string; curiosity: string; peace: string }
    dfInviteBtn: string
    dfImportModalTitle: string
    dfImportModalSub: string
    wardrobePickLabel: string
    customSpriteTitle: string
    customSpriteDesc: string
    customSpriteDownloadTpl: string
    customSpriteCopyPrompt: string
    customSpriteUploadBtn: string
    customSpriteReady: string
    customSpriteCopiedToast: string
    avatarSkinLabel: string
    lobbyFeaturedTitle: string
    lobbyFeaturedSub: string
    lobbyPlayWorldBtn: string
    lobbyResumeWorldBtn: string
    lobbyCustomizeWorldBtn: string
    lobbyContinueLatestLabel: string
    lobbyWorldsSectionLabel: string
    lobbySavedTimelinesTitle: string
    lobbySaveMeta: (day: number, npcCount: number, seed: string) => string
    lobbyEmptyCtaBtn: string
    lobbyAiOnline: string
    lobbyAiOffline: string
    lobbyBrandV3Title: string
    lobbyBrandV3Sub: string
    castCountBadge: (n: number) => string
    castListTitle: string
    backToLobbyBtn: string
    interactHint: (name: string) => string
    hoveredObjectToast: (name: string, desc: string) => string
    speakingBadge: string
    codexTabCast: string
    codexTabClues: string
    codexTabChronicle: string
    hotbarAvatar: string
    hotbarExitAvatar: string
    hotbarDirector: string
    hotbarCards: string
    hotbarClues: string
    uiScaleLabel: string
    uiScaleReset: string
    displaySettingsBtn: string
    talkingToLabel: (name: string) => string
    avatarWalkGuide: string
    minimizeStageBtn: string
    expandStageBtn: string
    spritePromptBuilder: (name: string, desc: string) => string
}

export const zhV2: TownCopyV2 = {
    playSim: '演绎',
    pauseSim: '暂停',
    nextBeat: '下一幕',
    paceHint: (speed) => `对话与世界节奏 ${speed}x · 点击切换 0.5x / 1x / 2x`,
    runningBadge: '演化中',
    pausedBadge: '已暂停',
    worldIntroBtn: '世界观',
    worldIntroTitle: '当前世界剧本与剧目脉络',
    godDirectorBtn: '上帝导演',
    enterAvatarBtn: '进入化身',
    exitAvatarBtn: '回到上帝视角',
    marketDockBtn: '集市经营',
    menuDockBtn: '手账菜单',
    mindBadge: '心里',
    followCamBtn: '跟随镜头',
    followingBadge: '跟随中',
    unfollowCamBtn: '取消跟随',
    liveFeedTitle: '全镇动态',
    liveFeedEmpty: '点击上方「演绎」或「下一幕」，观察镇民自主相遇、飙戏与八卦扩散。',
    liveFeedToggle: '动态',
    inspectorTabs: {
      live: '实况对白',
      relations: '关系记忆',
      director: '导演干预',
      avatar: '化身互动',
    },
    whisperLabel: '私密耳语 / 托梦（下一幕立即触发）',
    whisperPlaceholder: '例如：你忽然怀疑柜台后的账本少了一页，立刻找人对质…',
    whisperSendBtn: '送出耳语',
    whisperSentToast: (name) => `已向 ${name} 托梦耳语！下一幕将优先上演 TA 的反应。`,
    editProfileTitle: '实时热改角色人设',
    editRoleLabel: '身份头衔',
    editPersonalityLabel: '性格与隐藏动机',
    saveProfileBtn: '保存人设',
    profileSavedToast: (name) => `${name} 的人设与动机已实时生效！`,
    sandboxOpenBtn: '架空对话（不污染主线）',
    sandboxTitle: '架空沙盒对话',
    sandboxSubtitle: '携带该角色此刻全部实时记忆与内心戏，伪装任意身份单独试探，绝不改变主线存档。',
    sandboxDisguiseLabel: '伪装身份',
    sandboxDisguises: ['陌生旅人', '旧日故人', '暗访密探', '竞争宿敌', '神秘送信人'],
    sandboxInputPlaceholder: '以伪装身份向 TA 发问或试探…',
    sandboxSendBtn: '试探',
    sandboxResetBtn: '清空会话',
    godEventsTitle: '上帝导演台 · 世界事件卡',
    godEventsSubtitle: '一键空投突发变故，全镇居民记忆同步刷新并在下一幕立刻发酵。',
    godEventCards: [
      { kind: 'anonymous_letter', title: '神秘匿名信', desc: '有人在广场布告栏钉下一封没有落款的密信，全镇议论纷纷', tone: 'indigo' },
      { kind: 'secret_rumor', title: '午夜惊天秘闻', desc: '酒馆传出劲爆流言，宿敌与旧情人各自心虚试探', tone: 'rose' },
      { kind: 'blessing_rain', title: '骤雨封桥', desc: '大雨倾盆浇透农田，镇民聚在檐下与酒馆低声密谈', tone: 'sky' },
      { kind: 'caravan_now', title: '商队提前入镇', desc: '大商队突然抵达集市，立刻开启密封逆向竞价', tone: 'amber' },
      { kind: 'festival_now', title: '提前开启庆典', desc: '张灯结彩举办斗酒/丰收庆典，提交珍品争夺金奖', tone: 'emerald' },
      { kind: 'gold_rush', title: '矿脉暴涨潮', desc: '铁矿与晶石行情一夜飙升，商会与铁匠铺争相抢货', tone: 'violet' },
    ],
    customEventPlaceholder: '（可选）自定义匿名信或秘闻内容，留空则使用默认剧本…',
    noRelationsYet: '尚未建立显著关系网，继续演绎将自然演化出盟友与宿敌。',
    noSpeechYet: '该居民暂未在本场留下台词记录。',
    noMemoriesYet: '暂无记忆条目。',
    regionNames: {
      farmhouse: '小院农舍',
      farm: '溪畔田园',
      bridge: '拱桥渡口',
      river_bank: '清溪河岸',
      tavern: '酒馆茶楼',
      smithy: '锻造工坊',
      plaza: '中央广场',
      store: '市集商铺',
      mine: '山谷矿洞',
    },
    stageListening: '点击任意居民头像跟随观察，或点「下一幕」立刻推进剧情',
    avatarBarHint: '化身模式：WASD/点击地图移动 · 点击河岸钓鱼 · 点击矿洞下矿 · 点击农田耕作',
    avatarModeToastOn: '已切入「化身模式」！用 WASD 或点击地面以 4 方向动画自由走动、进屋与角色面对面交谈。',
    avatarModeToastOff: '已回到「上帝观剧视角」，可自由拖拽缩放俯瞰全镇众生相。',
    zoomReset: '适应全图',
    liveModeBtn: '运行模式',
    replayModeBtn: '回放模式',
    replayScrubLabel: (idx, total) => `历史回放 · 第 ${idx} / ${total} 幕`,
    replayEmpty: '先运行几幕剧情即可随时拖动时间轴回放精彩瞬间。',
    forkTimelineBtn: '分叉新时间线',
    forkedToast: (name) => `已创建平行时间线「${name}」！可尝试不同的上帝干预走向。`,
    cluesTitle: '本场核心线索与秘密',
    cluesLocked: '尚未揭晓 · 继续演进或试探角色解锁',
    clueUnlockedToast: (title) => `解锁关键线索：「${title}」！`,
    needsLabels: { energy: '精力', social: '社交', curiosity: '好奇', peace: '安宁' },
    dfInviteBtn: '邀请 DF 角色卡',
    dfImportModalTitle: 'DiceFrame 角色卡入驻 · 21 帧 4 向形象工坊',
    dfImportModalSub: '将你收藏的 OC / 酒馆卡只读导入当前活世界，立绘 100% 沿用原卡，地图小人支持内置 21 帧素体或上传自定义 21 帧绿幕图自动抠图。',
    wardrobePickLabel: '选择 21 帧 4 方向走路素体（零费用即选即用）',
    customSpriteTitle: '进阶：上传专属 21 帧绿幕走路表（自动绿幕抠图）',
    customSpriteDesc: '下载 21 帧标准姿势骨架图 + 复制提示词，用网页 Gemini 或任意图生图模型 1 次生成，拖入下方即自动抠绿幕裁切生效！',
    customSpriteDownloadTpl: '下载 21 帧骨架参考图',
    customSpriteCopyPrompt: '复制 21 帧生成提示词',
    customSpriteUploadBtn: '上传 21 帧绿幕 PNG',
    customSpriteReady: '专属 21 帧精灵已抠图就绪！',
    customSpriteCopiedToast: '已复制 21 帧精灵图生成提示词！',
    avatarSkinLabel: '切换化身 21 帧外观',
    lobbyFeaturedTitle: '走进一座活着的世界',
    lobbyFeaturedSub: '挑选示范世界即刻启程，或自由定制地形、居民群像与世界书。',
    lobbyPlayWorldBtn: '快速开局',
    lobbyResumeWorldBtn: '继续此世界',
    lobbyCustomizeWorldBtn: '自定义创建',
    lobbyContinueLatestLabel: '继续上次旅程',
    lobbyWorldsSectionLabel: '精选示范世界',
    lobbySavedTimelinesTitle: '我的时间线存档',
    lobbySaveMeta: (day, npcCount, seed) => `第 ${day} 天 · ${npcCount} 位居民 · #${seed}`,
    lobbyEmptyCtaBtn: '创建你的第一座小镇',
    lobbyAiOnline: 'AI 已就绪',
    lobbyAiOffline: '配置 AI',
    lobbyBrandV3Title: '世界志',
    lobbyBrandV3Sub: 'DiceFrame Worlds',
    castCountBadge: (n) => `${n} 位居民`,
    castListTitle: '角色列表',
    backToLobbyBtn: '切换世界',
    interactHint: (name) => `点击前往交互：${name}`,
    hoveredObjectToast: (name, desc) => `【${name}】${desc}`,
    speakingBadge: '对话中',
    codexTabCast: '居民名录',
    codexTabClues: '卷宗线索',
    codexTabChronicle: '世界手记',
    hotbarAvatar: '化身入世',
    hotbarExitAvatar: '退出化身',
    hotbarDirector: '神谕导演',
    hotbarCards: '角色卡',
    hotbarClues: '卷宗',
    uiScaleLabel: '界面缩放',
    uiScaleReset: '重置',
    displaySettingsBtn: '显示设置',
    talkingToLabel: (name) => `对话对象：${name}`,
    avatarWalkGuide: 'WASD / 方向键移动 · 点击地面寻路 · 点击场景互动',
    minimizeStageBtn: '收起台词',
    expandStageBtn: '展开对白',
    spritePromptBuilder: (name, desc) =>
      [
        '参考示例图片（reference-21frame.png），绘制一张清晰的游戏角色精灵图（spritesheet）。',
        `角色名称：${name}`,
        `角色外观与设定：${desc}`,
        '要求：采用 Q 版风格，严格按照 6列×5行 网格排列在纯绿色背景（#00B000）上，无文字、无网格线。',
        '第1行向左走6帧；第2行向下走6帧；第3行向上走6帧；第4行前3列为正/背/左站立待机图；第5行空白。宽高比 1:1。',
      ].join('\n'),
}

export const enV2: TownCopyV2 = {
    playSim: 'Play',
    pauseSim: 'Pause',
    nextBeat: 'Next Scene',
    paceHint: (speed) => `Dialogue and world pace ${speed}x · click to cycle 0.5x / 1x / 2x`,
    runningBadge: 'Live',
    pausedBadge: 'Paused',
    worldIntroBtn: 'World Lore',
    worldIntroTitle: 'Current World Scenario & Story Arc',
    godDirectorBtn: 'Director',
    enterAvatarBtn: 'Enter Avatar',
    exitAvatarBtn: 'Observer View',
    marketDockBtn: 'Market',
    menuDockBtn: 'Journal',
    mindBadge: 'Mind',
    followCamBtn: 'Follow',
    followingBadge: 'Following',
    unfollowCamBtn: 'Unfollow',
    liveFeedTitle: 'Town Feed',
    liveFeedEmpty: 'Press Play or Next Scene to watch residents meet, clash, and spread gossip autonomously.',
    liveFeedToggle: 'Feed',
    inspectorTabs: {
      live: 'Live & Lines',
      relations: 'Relations',
      director: 'Director',
      avatar: 'Interact',
    },
    whisperLabel: 'Private Whisper / Impulse (triggers on next scene)',
    whisperPlaceholder: 'e.g. You suddenly suspect a missing page from the ledger—confront someone...',
    whisperSendBtn: 'Send Whisper',
    whisperSentToast: (name) => `Whispered to ${name}! They will act on it in the next scene.`,
    editProfileTitle: 'Hot-Edit Character Persona',
    editRoleLabel: 'Role Title',
    editPersonalityLabel: 'Personality & Hidden Motive',
    saveProfileBtn: 'Save Persona',
    profileSavedToast: (name) => `Updated ${name}'s persona live!`,
    sandboxOpenBtn: 'Sandbox Chat (Isolated)',
    sandboxTitle: 'Isolated Sandbox Chat',
    sandboxSubtitle: 'Chat using this character’s real live memories under any disguise without altering the main save.',
    sandboxDisguiseLabel: 'Disguise',
    sandboxDisguises: ['Strange Traveler', 'Old Acquaintance', 'Undercover Scout', 'Business Rival', 'Mystery Courier'],
    sandboxInputPlaceholder: 'Question or test them in disguise...',
    sandboxSendBtn: 'Ask',
    sandboxResetBtn: 'Clear Chat',
    godEventsTitle: 'God Director · World Event Cards',
    godEventsSubtitle: 'Drop a sudden twist into town—every resident remembers it and reacts on the next beat.',
    godEventCards: [
      { kind: 'anonymous_letter', title: 'Anonymous Letter', desc: 'A sealed unsigned letter appears on the square notice board', tone: 'indigo' },
      { kind: 'secret_rumor', title: 'Midnight Rumor', desc: 'A shocking rumor sweeps the tavern and sets rivals on edge', tone: 'rose' },
      { kind: 'blessing_rain', title: 'Sudden Downpour', desc: 'Heavy rain drenches crops and drives residents indoors to whisper', tone: 'sky' },
      { kind: 'caravan_now', title: 'Early Caravan', desc: 'Merchant caravan arrives early—sealed reverse auction opens', tone: 'amber' },
      { kind: 'festival_now', title: 'Early Festival', desc: 'Lanterns light up for the grand contest—submit your finest item', tone: 'emerald' },
      { kind: 'gold_rush', title: 'Mineral Boom', desc: 'Ore and crystal prices surge overnight across town', tone: 'violet' },
    ],
    customEventPlaceholder: '(Optional) Custom rumor or letter text—leave blank for default drama...',
    noRelationsYet: 'No major ties yet—keep watching as alliances and rivalries emerge.',
    noSpeechYet: 'No recorded dialogue lines yet.',
    noMemoriesYet: 'No memory notes yet.',
    regionNames: {
      farmhouse: 'Farmhouse',
      farm: 'Farm Plots',
      bridge: 'Canal Bridge',
      river_bank: 'River Bank',
      tavern: 'Tavern',
      smithy: 'Forge',
      plaza: 'Town Square',
      store: 'Market Store',
      mine: 'Deep Mine',
    },
    stageListening: 'Click any resident portrait to follow, or press Next Scene to advance the story',
    avatarBarHint: 'Avatar Mode: WASD/Click to walk · Click river to fish · Click mine to delve · Click farm to tend',
    avatarModeToastOn: 'Entered Avatar Mode! Walk smoothly in 4 directions with WASD or click, enter interiors, and talk face-to-face.',
    avatarModeToastOff: 'Returned to God Observer View—pan, zoom, and direct the living town.',
    zoomReset: 'Fit Map',
    liveModeBtn: 'Live',
    replayModeBtn: 'Replay',
    replayScrubLabel: (idx, total) => `Timeline Replay · Scene ${idx} / ${total}`,
    replayEmpty: 'Run a few scenes first to scrub and replay any moment in history.',
    forkTimelineBtn: 'Fork Timeline',
    forkedToast: (name) => `Created parallel timeline "${name}"!`,
    cluesTitle: 'Key Clues & Secrets',
    cluesLocked: 'Undiscovered · Watch or interrogate residents to uncover',
    clueUnlockedToast: (title) => `Clue Unlocked: "${title}"!`,
    needsLabels: { energy: 'Energy', social: 'Social', curiosity: 'Curiosity', peace: 'Peace' },
    dfInviteBtn: 'Invite DF Card',
    dfImportModalTitle: 'DiceFrame Character Card Studio · 21-Frame 4-Dir Sprites',
    dfImportModalSub: 'Import any OC / SillyTavern card read-only. Portrait uses your card artwork; map avatar supports 13 built-in 21-frame skins or auto-chromakeyed custom 21-frame uploads.',
    wardrobePickLabel: 'Pick a Built-In 21-Frame 4-Direction Sprite Skin (Zero Cost)',
    customSpriteTitle: 'Custom: Upload 21-Frame Green-Screen Spritesheet (Auto Chromakey)',
    customSpriteDesc: 'Download the 21-frame pose skeleton + copy prompt, generate once in Gemini or any image model, and upload here for instant automatic green-screen removal!',
    customSpriteDownloadTpl: 'Download 21-Frame Skeleton',
    customSpriteCopyPrompt: 'Copy 21-Frame Prompt',
    customSpriteUploadBtn: 'Upload 21-Frame Green-Screen PNG',
    customSpriteReady: 'Custom 21-frame spritesheet ready!',
    customSpriteCopiedToast: 'Copied 21-frame spritesheet prompt!',
    avatarSkinLabel: 'Switch Avatar 21-Frame Skin',
    lobbyFeaturedTitle: 'Step Into a Living World',
    lobbyFeaturedSub: 'Launch a curated world in one click, or craft custom terrain, residents, and lorebooks.',
    lobbyPlayWorldBtn: 'Quick Start',
    lobbyResumeWorldBtn: 'Continue World',
    lobbyCustomizeWorldBtn: 'Customize',
    lobbyContinueLatestLabel: 'Continue Latest',
    lobbyWorldsSectionLabel: 'Featured Worlds',
    lobbySavedTimelinesTitle: 'Your Saved Timelines',
    lobbySaveMeta: (day, npcCount, seed) => `Day ${day} · ${npcCount} residents · #${seed}`,
    lobbyEmptyCtaBtn: 'Create Your First Town',
    lobbyAiOnline: 'AI Ready',
    lobbyAiOffline: 'Setup AI',
    lobbyBrandV3Title: 'Worlds',
    lobbyBrandV3Sub: 'DiceFrame Living Sandbox',
    castCountBadge: (n) => `${n} residents`,
    castListTitle: 'Cast Roster',
    backToLobbyBtn: 'Worlds',
    interactHint: (name) => `Click to interact: ${name}`,
    hoveredObjectToast: (name, desc) => `[${name}] ${desc}`,
    speakingBadge: 'Speaking',
    codexTabCast: 'Residents',
    codexTabClues: 'Case Clues',
    codexTabChronicle: 'Chronicle',
    hotbarAvatar: 'Avatar',
    hotbarExitAvatar: 'Observe',
    hotbarDirector: 'Director',
    hotbarCards: 'DF Cards',
    hotbarClues: 'Clues',
    uiScaleLabel: 'UI Scale',
    uiScaleReset: 'Reset',
    displaySettingsBtn: 'Display Settings',
    talkingToLabel: (name) => `Speaking with ${name}`,
    avatarWalkGuide: 'WASD / Arrows to walk · Click ground to pathfind · Click objects to interact',
    minimizeStageBtn: 'Hide Stage',
    expandStageBtn: 'Show Dialogue',
    spritePromptBuilder: (name, desc) =>
      [
        'Using reference-21frame.png as the exact pose layout, draw a crisp 21-frame chibi RPG character spritesheet.',
        `Character Name: ${name}`,
        `Appearance & Persona: ${desc}`,
        'Strict 6x5 grid on pure chroma green (#00B000), no text or gridlines, 1:1 aspect ratio.',
        'Row 1: 6 frames walk left; Row 2: 6 frames walk down; Row 3: 6 frames walk up; Row 4 cols 1-3: idle down/up/left; Row 5: blank.',
      ].join('\n'),
}
