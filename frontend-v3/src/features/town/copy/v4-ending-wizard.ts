export interface TownCopyV4EndingWizard {
    endingModalTitle: string
    endingTrueCulprit: { title: string; body: string }
    endingLuckyArrest: { title: string; body: string }
    endingWrongAccusation: { title: string; body: string }
    endingPeacefulPact: { title: string; body: string }
    endingCulpritEscaped: { title: string; body: string }
    endingTruthReveal: (culprit: string, motive: string) => string
    endingStatsLine: (clues: number, total: number, checks: number, day: number) => string
    endingForkBtn: string
    endingContinueBtn: string
    wizardStudioTitle: string
    wizardQuickStartBtn: string
    wizardRandomBtn: string
    wizardTabMode: string
    wizardTabStory: string
    wizardTabCast: string
    wizardTabRules: string
    wizardPlayModes: Record<'trpg' | 'aquarium' | 'sandbox', { title: string; desc: string }>
    wizardArtStyleLabel: string
    wizardArtStyles: Array<{ id: string; label: string; prompt: string }>
    wizardCustomStylePlaceholder: string
    wizardDoomPaceLabel: string
    wizardDoomPaces: Array<{ ticks: number; label: string }>
    wizardScenarioSourceLabel: string
    wizardScenarioBuiltin: string
    wizardScenarioCustom: string
    wizardScenarioDfAdv: string
    wizardScenarioPromptPlaceholder: string
    wizardScenarioGenBtn: string
    wizardScenarioTitleLabel: string
    wizardScenarioHookLabel: string
    wizardScenarioEditPresetBtn: string
    wizardScenarioPhasesLabel: string
    wizardNoDfAdventures: string
    wizardLoreTitle: string
    wizardLoreSub: string
    wizardLoreSummary: (entries: number, dfBooks: number) => string
    wizardLoreLinkedDfLabel: string
    wizardLoreManualBtn: string
    wizardLoreAiBtn: string
    wizardLoreImportBtn: string
    wizardLoreDfToggle: string
    wizardLoreEntryTitlePlaceholder: string
    wizardLoreEntryKwPlaceholder: string
    wizardLoreEntryBodyPlaceholder: string
    wizardLoreAiTopicPlaceholder: string
    wizardLoreAddEntryBtn: string
    wizardLoreEmpty: string
    wizardCustomNpcTitle: string
    wizardCustomNpcNamePlaceholder: string
    wizardCustomNpcRolePlaceholder: string
    wizardCustomNpcPersonaPlaceholder: string
    wizardCustomNpcAddBtn: string
    wizardAvatarStatsLabel: string
    wizardRuleSystemLabel: string
    wizardRuleSystems: Record<'d20' | 'd100' | 'narrative', { title: string; desc: string }>
}

export const zhV4EndingWizard: TownCopyV4EndingWizard = {
    endingModalTitle: '终局纪事卷轴',
    endingTrueCulprit: {
      title: '真相大白 · 完美结案',
      body: '人证物证俱全，幕后之人无从抵赖。晨雾散去，小镇在你的见证下重归安宁。',
    },
    endingLuckyArrest: {
      title: '险中破局 · 虽胜犹疑',
      body: '你的直觉命中了真正元凶，但因证据尚有缺口，镇上依然流传着不少未解的窃窃私语。',
    },
    endingWrongAccusation: {
      title: '冤案铸成 · 暗影遁逃',
      body: '无辜者蒙受指责，而真正的始作俑者趁乱抹去了最后痕迹，消失在暮色之中。',
    },
    endingPeacefulPact: {
      title: '化干戈为玉帛 · 和平契约',
      body: '你没有将任何人推上审判台，而是促成各方立下新约，让秘密化作共建小镇的契机。',
    },
    endingCulpritEscaped: {
      title: '危机倒计时归零 · 线索中断',
      body: '最后钟声敲响，幕后之人抢先一步带走关键物件，留下满城悬疑等待下一次轮回。',
    },
    endingTruthReveal: (culprit, motive) => `命运种子真相：幕后之人是「${culprit}」 · 核心动机：${motive}`,
    endingStatsLine: (clues, total, checks, day) => `第 ${day} 日结案 · 发现线索 ${clues}/${total} · 共掷骰 ${checks} 次`,
    endingForkBtn: '以此结局分叉新时间线',
    endingContinueBtn: '继续留在小镇游玩',
    wizardStudioTitle: '世界创建工坊 · 打造你的专属小镇',
    wizardQuickStartBtn: '一键开局',
    wizardRandomBtn: '随机灵感',
    wizardTabMode: '1. 世界与地形',
    wizardTabStory: '3. 剧本与世界观',
    wizardTabCast: '2. 居民定制',
    wizardTabRules: '4. 玩法与规则',
    wizardPlayModes: {
      trpg: { title: 'TRPG 跑团破案', desc: '启用命运种子、危机倒计时、技能检定与多结局卷轴' },
      aquarium: { title: '自由漫游观察', desc: '不设危机倒计时，轻松欣赏 AI 居民自主社交、八卦与日常演化' },
      sandbox: { title: 'GM 造物沙盒', desc: '无限资源自由升级建筑、替换贴图与编写世界事件' },
    },
    wizardArtStyleLabel: '美术风格预设（供生图提示词与场景基调使用）',
    wizardArtStyles: [
      { id: 'watercolor_rpg', label: '手绘水彩 RPG', prompt: 'Hand-painted warm storybook watercolor RPG town, crisp linework' },
      { id: 'ink_wuxia', label: '国风青绿水墨', prompt: 'Traditional Chinese blue-green ink wash town, lantern glow, Jiangnan canals' },
      { id: 'cozy_ghibli', label: '清新吉卜力田园', prompt: 'Sunlit lush pastoral village, painted clouds, cozy wooden roofs' },
      { id: 'steampunk_brass', label: '维多利亚黄铜蒸汽', prompt: 'Gaslamp brass clockwork cobblestone town, warm amber fog' },
      { id: 'dark_gothic', label: '克苏鲁迷雾海港', prompt: 'Misty coastal gothic harbor town, weathered stone piers, oil lanterns' },
    ],
    wizardCustomStylePlaceholder: '（可选）自定义画风补充描述...',
    wizardDoomPaceLabel: '危机倒计时节奏',
    wizardDoomPaces: [
      { ticks: 8, label: '紧凑 (8 刻)' },
      { ticks: 12, label: '标准 (12 刻)' },
      { ticks: 18, label: '舒缓 (18 刻)' },
      { ticks: 0, label: '不限时（自由漫游）' },
    ],
    wizardScenarioSourceLabel: '开局剧本',
    wizardScenarioBuiltin: '内置主题剧本',
    wizardScenarioCustom: '一句话定制 / AI 生成',
    wizardScenarioDfAdv: '导入 DF 冒险包',
    wizardScenarioPromptPlaceholder: '输入一句话灵感，例如：暴雨封桥之夜，镇上古钟楼的青铜钥匙不翼而飞...',
    wizardScenarioGenBtn: '生成剧本大纲',
    wizardScenarioTitleLabel: '剧本标题',
    wizardScenarioHookLabel: '开局悬念 / 导语',
    wizardScenarioEditPresetBtn: '微调文案',
    wizardScenarioPhasesLabel: '剧本阶段',
    wizardNoDfAdventures: '当前未检测到 DF 冒险包，可直接使用内置或自定义剧本。',
    wizardLoreTitle: '世界书（背景设定词条）',
    wizardLoreSub: '居民对话与剧情推演时会自动检索相关词条作为背景知识。',
    wizardLoreSummary: (entries, dfBooks) =>
      dfBooks > 0 ? `${entries} 条词条 · ${dfBooks} 本 DF 世界书` : `${entries} 条词条`,
    wizardLoreLinkedDfLabel: '已关联 DF 世界书',
    wizardLoreManualBtn: '手写',
    wizardLoreAiBtn: 'AI 生成',
    wizardLoreImportBtn: '导入文件',
    wizardLoreDfToggle: 'DF 世界书',
    wizardLoreEntryTitlePlaceholder: '词条标题（如：青云渡夜禁）',
    wizardLoreEntryKwPlaceholder: '触发关键词（逗号分隔）',
    wizardLoreEntryBodyPlaceholder: '设定正文内容，居民对话与剧情推演时会自动检索注入...',
    wizardLoreAiTopicPlaceholder: '输入世界观主题词（如：蒸汽钟表渔村）',
    wizardLoreAddEntryBtn: '添加词条',
    wizardLoreEmpty: '暂未添加词条，可直接开局或点击上方补充。',
    wizardCustomNpcTitle: '自定义新增居民（可选，将与初始居民同台演出）',
    wizardCustomNpcNamePlaceholder: '居民姓名',
    wizardCustomNpcRolePlaceholder: '身份头衔（如：钟表匠）',
    wizardCustomNpcPersonaPlaceholder: '性格与隐藏秘密...',
    wizardCustomNpcAddBtn: '加入小镇名册',
    wizardAvatarStatsLabel: '化身初始技能加值（1–5）',
    wizardRuleSystemLabel: '检定规则引擎',
    wizardRuleSystems: {
      d20: { title: '经典 d20', desc: '1d20 + 技能加值 vs 难度 DC，20 大成功 / 1 大失败' },
      d100: { title: '百面骰 d100', desc: '投掷 1–100 低于技能阈值成功，01–05 大成功 / 96–100 大失败' },
      narrative: { title: '纯叙事免掷骰', desc: '弱化数值，按专长自动推进剧情线索' },
    },
}

export const enV4EndingWizard: TownCopyV4EndingWizard = {
    endingModalTitle: 'Chronicle Ending Scroll',
    endingTrueCulprit: {
      title: 'Truth Unveiled · Masterpiece Resolution',
      body: 'With airtight evidence and witness testimony, the culprit yields and peace returns to town.',
    },
    endingLuckyArrest: {
      title: 'Bold Accusation · Fragile Victory',
      body: 'Your instincts nailed the real instigator, though lingering gaps leave whispers in the alleys.',
    },
    endingWrongAccusation: {
      title: 'Wrongful Verdict · Shadow Escapes',
      body: 'An innocent resident bears the blame while the true mastermind slips quietly into the dusk.',
    },
    endingPeacefulPact: {
      title: 'Reconciliation · Peaceful Pact',
      body: 'Instead of condemnation, you forged a new covenant turning old secrets into shared renewal.',
    },
    endingCulpritEscaped: {
      title: 'Doom Clock Expired · Cold Trail',
      body: 'As the final bell tolls, the mastermind vanishes with the key evidence—awaiting a new timeline.',
    },
    endingTruthReveal: (culprit, motive) => `Fate Seed Truth: Culprit is "${culprit}" · Motive: ${motive}`,
    endingStatsLine: (clues, total, checks, day) => `Resolved Day ${day} · Clues ${clues}/${total} · ${checks} checks rolled`,
    endingForkBtn: 'Fork New Timeline from Here',
    endingContinueBtn: 'Keep Playing in Town',
    wizardStudioTitle: 'World Creation Studio · Craft Your Living Town',
    wizardQuickStartBtn: '1-Click Launch',
    wizardRandomBtn: 'Random Spark',
    wizardTabMode: '1. World & Map',
    wizardTabStory: '3. Scenario & Lore',
    wizardTabCast: '2. Custom Cast',
    wizardTabRules: '4. Seed & Rules',
    wizardPlayModes: {
      trpg: { title: 'TRPG Mystery Run', desc: 'Fate Seed, Doom Clock, skill checks & multi-ending chronicle' },
      aquarium: { title: 'Free Roam', desc: 'No countdown—relax and watch AI residents socialize & evolve' },
      sandbox: { title: 'GM Sandbox', desc: 'Free building upgrades, partial art swaps & world events' },
    },
    wizardArtStyleLabel: 'Art Style Preset (guides tone & imagegen prompts)',
    wizardArtStyles: [
      { id: 'watercolor_rpg', label: 'Watercolor RPG', prompt: 'Hand-painted warm storybook watercolor RPG town, crisp linework' },
      { id: 'ink_wuxia', label: 'Ink Wash Jiangnan', prompt: 'Traditional Chinese blue-green ink wash town, lantern glow, canals' },
      { id: 'cozy_ghibli', label: 'Pastoral Storybook', prompt: 'Sunlit lush pastoral village, painted clouds, cozy wooden roofs' },
      { id: 'steampunk_brass', label: 'Brass Clockwork', prompt: 'Gaslamp brass clockwork cobblestone town, warm amber fog' },
      { id: 'dark_gothic', label: 'Misty Coastal Harbor', prompt: 'Misty coastal gothic harbor town, weathered stone piers, oil lanterns' },
    ],
    wizardCustomStylePlaceholder: '(Optional) Extra art style notes...',
    wizardDoomPaceLabel: 'Doom Clock Pace',
    wizardDoomPaces: [
      { ticks: 8, label: 'Brisk (8 ticks)' },
      { ticks: 12, label: 'Standard (12 ticks)' },
      { ticks: 18, label: 'Relaxed (18 ticks)' },
      { ticks: 0, label: 'No Limit (Free Roam)' },
    ],
    wizardScenarioSourceLabel: 'Opening Scenario',
    wizardScenarioBuiltin: 'Built-in Theme',
    wizardScenarioCustom: '1-Sentence / AI Custom',
    wizardScenarioDfAdv: 'DF Adventure Package',
    wizardScenarioPromptPlaceholder: 'One sentence premise, e.g., On a stormy night, the belltower bronze key vanishes...',
    wizardScenarioGenBtn: 'Generate Scenario',
    wizardScenarioTitleLabel: 'Scenario Title',
    wizardScenarioHookLabel: 'Opening Hook',
    wizardScenarioEditPresetBtn: 'Tweak Text',
    wizardScenarioPhasesLabel: 'Scenario Phases',
    wizardNoDfAdventures: 'No DF adventure packages found locally—use a built-in or custom scenario.',
    wizardLoreTitle: 'Worldbook & Lore',
    wizardLoreSub: 'Relevant entries are automatically retrieved into resident dialogue and world events.',
    wizardLoreSummary: (entries, dfBooks) =>
      dfBooks > 0 ? `${entries} entries · ${dfBooks} DF lorebooks` : `${entries} entries`,
    wizardLoreLinkedDfLabel: 'Linked DF Lorebooks',
    wizardLoreManualBtn: 'Write',
    wizardLoreAiBtn: 'AI Generate',
    wizardLoreImportBtn: 'Import File',
    wizardLoreDfToggle: 'DF Lorebooks',
    wizardLoreEntryTitlePlaceholder: 'Entry title (e.g., Harbor Curfew)',
    wizardLoreEntryKwPlaceholder: 'Keywords (comma-separated)',
    wizardLoreEntryBodyPlaceholder: 'World lore body—automatically retrieved during resident dialogue & simulation...',
    wizardLoreAiTopicPlaceholder: 'World topic (e.g., Clockwork Fishing Hamlet)',
    wizardLoreAddEntryBtn: 'Add Entry',
    wizardLoreEmpty: 'No custom lore entries yet—start as is or add entries above.',
    wizardCustomNpcTitle: 'Add Custom Residents (Optional)',
    wizardCustomNpcNamePlaceholder: 'Resident name',
    wizardCustomNpcRolePlaceholder: 'Role title (e.g., Watchmaker)',
    wizardCustomNpcPersonaPlaceholder: 'Personality & secret...',
    wizardCustomNpcAddBtn: 'Add Resident',
    wizardAvatarStatsLabel: 'Avatar Starting Skill Modifiers (1-5)',
    wizardRuleSystemLabel: 'Skill Check Rule System',
    wizardRuleSystems: {
      d20: { title: 'Classic d20', desc: '1d20 + skill mod vs DC; nat 20 crit / nat 1 fumble' },
      d100: { title: 'Percentile d100', desc: 'Roll 1-100 under skill threshold; 1-5 crit / 96-100 fumble' },
      narrative: { title: 'Narrative Flow', desc: 'Dice-free dramatic beats driven by specialization' },
    },
}
