export interface TownCopyV4Core {
    themeLabel: string
    themeObsidian: string
    themeParchment: string
    soundLabel: string
    soundOn: string
    soundOff: string
    aiSetupBtn: string
    aiSetupTitle: string
    aiSetupSubtitle: string
    aiLlmLabel: string
    aiImageGenLabel: string
    aiReadyBadge: string
    aiNotConfiguredBadge: string
    aiDisabledBadge: string
    aiTabRouting: string
    aiTabProviders: string
    aiOpenFullSettingsBtn: string
    aiSelectProviderLabel: string
    aiSelectProviderPlaceholder: string
    aiEnableImageGenLabel: string
    aiSaveRoutingBtn: string
    aiAddProviderBtn: string
    aiDeleteProviderBtn: string
    aiDeleteProviderConfirm: string
    aiKeySavedPlaceholder: string
    aiModelsListLabel: string
    aiNoProvidersHint: string
    aiProviderModelsCount: (n: number) => string
    aiKeyPresentBadge: string
    aiKeyMissingBadge: string
    aiSaveProviderBtn: string
    aiQuickAddTitle: string
    aiProviderNameLabel: string
    aiBaseUrlLabel: string
    aiApiKeyLabel: string
    aiApiFormatLabel: string
    aiLlmModelLabel: string
    aiImageModelLabel: string
    aiSaveApplyBtn: string
    aiTestBtn: string
    aiTestOk: string
    aiTestFail: string
    aiSavedToast: string
    aiOfflineFallbackHint: string
    aiImageFallbackTitle: string
    aiImageFallbackDesc: string
    doomClockLabel: string
    doomClockRemaining: (rem: number, total: number) => string
    aquariumBadge: string
    interactPromptKey: string
    interactTalkBtn: string
    interactCheckBtn: string
    onboardingTitle: string
    onboardingSteps: [string, string, string]
    onboardingDismissBtn: string
    hotbarDice: string
    hotbarForge: string
    diceModalTitle: string
    diceModalSubtitle: string
    diceTargetLabel: string
    diceSkillLabel: string
    diceApproachPlaceholder: string
    diceRollBtn: string
    diceRolling: string
    diceAccuseTab: string
    diceCheckTab: string
    diceAccuseTitle: string
    diceAccuseSelectLabel: string
    diceAccuseMotivePlaceholder: string
    diceAccuseSubmitBtn: string
    dicePeacePactOption: string
    diceLogTitle: string
    diceNoLogsYet: string
    skills: Record<'perception' | 'insight' | 'persuasion' | 'stealth', { label: string; desc: string }>
    outcomes: Record<'crit_success' | 'success' | 'failure' | 'crit_failure', string>
    clueKeys: Record<string, string>
    motiveKeys: Record<string, string>
}

export const zhV4Core: TownCopyV4Core = {
    themeLabel: '界面配色',
    themeObsidian: '深墨鎏金',
    themeParchment: '暖羊皮白昼',
    soundLabel: '音效开关',
    soundOn: '开启',
    soundOff: '静音',
    aiSetupBtn: 'AI 与生图配置',
    aiSetupTitle: '世界志 · AI 服务商与生图引导',
    aiSetupSubtitle: '直接复用 DiceFrame 统一服务商目录（ai_providers），无需跳出小镇即可完成配置与连通测试。',
    aiLlmLabel: '文本对话 / 剧本大模型 (LLM)',
    aiImageGenLabel: '美术素材生图接口 (ImageGen)',
    aiReadyBadge: '已就绪',
    aiNotConfiguredBadge: '未配置',
    aiDisabledBadge: '已停用',
    aiTabRouting: '模型分配',
    aiTabProviders: '服务商目录',
    aiOpenFullSettingsBtn: 'DiceFrame 完整设置',
    aiSelectProviderLabel: '绑定服务商',
    aiSelectProviderPlaceholder: '请选择服务商…',
    aiEnableImageGenLabel: '启用 AI 生图（立绘 / 21 帧行走图 / 道具）',
    aiSaveRoutingBtn: '保存模型分配',
    aiAddProviderBtn: '新增服务商',
    aiDeleteProviderBtn: '删除服务商',
    aiDeleteProviderConfirm: '确定删除该服务商？与其绑定的模型引用和密钥将同步清理。',
    aiKeySavedPlaceholder: '已保存密钥（留空保持不变）',
    aiModelsListLabel: '常用模型列表（逗号分隔，供下拉速选）',
    aiNoProvidersHint: '尚未登记服务商，请先在「服务商目录」添加对话或生图服务商。',
    aiProviderModelsCount: (n) => `${n} 个模型`,
    aiKeyPresentBadge: '已配密钥',
    aiKeyMissingBadge: '无密钥',
    aiSaveProviderBtn: '保存服务商',
    aiQuickAddTitle: '服务商连接与凭据（共享 ai_providers 目录）',
    aiProviderNameLabel: '服务商名称',
    aiBaseUrlLabel: '接口地址 (Base URL)',
    aiApiKeyLabel: 'API 密钥（本地模型可留空）',
    aiApiFormatLabel: '协议格式',
    aiLlmModelLabel: '主文本模型名',
    aiImageModelLabel: '生图模型名（可选）',
    aiSaveApplyBtn: '保存并启用',
    aiTestBtn: '测试连通',
    aiTestOk: '连通正常！',
    aiTestFail: '无法连接，请检查地址与密钥',
    aiSavedToast: 'AI 服务商配置已保存并生效',
    aiOfflineFallbackHint: '未配置 LLM 时仍可正常游玩离线剧本、掷骰检定、种田建造与造镇工坊。',
    aiImageFallbackTitle: '尚未配置生图 API？完全不影响造镇',
    aiImageFallbackDesc: '你可以随时在「造镇工坊」中下载 21 帧姿势参考图，用网页生图工具出图后直接拖拽上传，后端将自动完成绿幕抠图与脚底对齐。',
    doomClockLabel: '危机倒计时',
    doomClockRemaining: (rem, total) => `剩余 ${rem}/${total} 刻`,
    aquariumBadge: '自由漫游模式',
    interactPromptKey: 'E',
    interactTalkBtn: '交谈',
    interactCheckBtn: '检定',
    onboardingTitle: '欢迎来到 DiceFrame 世界志',
    onboardingSteps: [
      '1. 点击下方「化身」进入城镇，用 WASD 漫步并按 [E] 与附近居民交谈或发起检定',
      '2. 在「掷骰检定」中用侦查/洞悉/话术/潜行挖出命运种子隐藏线索，并正式指认真凶',
      '3. 打开「造镇工坊」可实时切换 HD-2D 地形拓扑与昼夜气候，或在 3D 场景空地直接建房与摆放灯火摆件',
    ],
    onboardingDismissBtn: '知道了',
    hotbarDice: '掷骰检定',
    hotbarForge: '造镇工坊',
    diceModalTitle: 'TRPG 行动检定与对质台',
    diceModalSubtitle: '每次检定都会真实改写角色信任、线索揭示与危机倒计时。',
    diceTargetLabel: '检定目标',
    diceSkillLabel: '选择技能',
    diceApproachPlaceholder: '（可选）简述你的行动手法，如：借倒茶之机观察袖口墨迹...',
    diceRollBtn: '掷骰检定',
    diceRolling: '骰子滚动中...',
    diceAccuseTab: '正式指认对质',
    diceCheckTab: '技能调查检定',
    diceAccuseTitle: '揭晓命运种子真相 · 发起终局对质',
    diceAccuseSelectLabel: '指认幕后之人（或选择达成和平契约）',
    diceAccuseMotivePlaceholder: '写下你的推理结论或动机陈述...',
    diceAccuseSubmitBtn: '敲定终局裁决',
    dicePeacePactOption: '不指认任何人 · 促成小镇和平契约',
    diceLogTitle: '近期检定记录',
    diceNoLogsYet: '尚未进行任何检定。靠近角色按 [E] 或直接在此发起调查！',
    skills: {
      perception: { label: '侦查', desc: '搜寻环境物证、足迹与暗格' },
      insight: { label: '洞悉', desc: '看穿谎言、微表情与隐藏心声' },
      persuasion: { label: '话术', desc: '套话、说服与提升居民信任' },
      stealth: { label: '潜行', desc: '暗中尾随、窃听与排查不在场证明' },
    },
    outcomes: {
      crit_success: '大成功！',
      success: '检定成功',
      failure: '检定失败',
      crit_failure: '大失败！',
    },
    clueKeys: {
      clue_nervous_alibi: '你在对方的证词里捕捉到了前后矛盾的时间破绽。',
      clue_midnight_sighting: '目击者低声透露：昨夜子时曾见过一道熟悉的身影匆匆离去。',
      clue_cleared_alibi: '暗中查证后发现此人确有可靠不在场证明，可排除首要嫌疑。',
      clue_physical_trace: '你在现场角落发现了一枚沾有特殊颜料/泥痕的关键物证！',
    },
    motiveKeys: {
      stolen_ledger: '私藏伪造账簿',
      broken_oath: '旧日违约背盟',
      hidden_heirloom: '失落传家信物',
      smuggled_relic: '私运禁物秘宝',
      secret_pact: '地下暗约交易',
    },
}

export const enV4Core: TownCopyV4Core = {
    themeLabel: 'UI Theme',
    themeObsidian: 'Obsidian Brass',
    themeParchment: 'Parchment Daylight',
    soundLabel: 'Audio',
    soundOn: 'On',
    soundOff: 'Muted',
    aiSetupBtn: 'AI & ImageGen Setup',
    aiSetupTitle: 'Worlds · AI Provider & ImageGen Guide',
    aiSetupSubtitle: 'Uses DiceFrame canonical ai_providers catalog directly—configure & test connectivity without leaving /town.',
    aiLlmLabel: 'Dialogue & Scenario LLM',
    aiImageGenLabel: 'Art ImageGen API',
    aiReadyBadge: 'Ready',
    aiNotConfiguredBadge: 'Not Configured',
    aiDisabledBadge: 'Disabled',
    aiTabRouting: 'Model Routing',
    aiTabProviders: 'Providers',
    aiOpenFullSettingsBtn: 'Full Settings',
    aiSelectProviderLabel: 'Provider',
    aiSelectProviderPlaceholder: 'Select a provider…',
    aiEnableImageGenLabel: 'Enable AI ImageGen (Portraits / 21-Frame / Props)',
    aiSaveRoutingBtn: 'Save Model Routing',
    aiAddProviderBtn: 'Add Provider',
    aiDeleteProviderBtn: 'Delete Provider',
    aiDeleteProviderConfirm: 'Delete this provider? Linked model references and credentials will also be cleared.',
    aiKeySavedPlaceholder: 'Key saved (leave blank to keep)',
    aiModelsListLabel: 'Saved Models (comma-separated for quick pick)',
    aiNoProvidersHint: 'No providers yet—add one in the Providers tab first.',
    aiProviderModelsCount: (n) => `${n} models`,
    aiKeyPresentBadge: 'Key set',
    aiKeyMissingBadge: 'No key',
    aiSaveProviderBtn: 'Save Provider',
    aiQuickAddTitle: 'Provider Connection & Credentials (Shared ai_providers)',
    aiProviderNameLabel: 'Provider Name',
    aiBaseUrlLabel: 'Base URL',
    aiApiKeyLabel: 'API Key (Optional for local endpoints)',
    aiApiFormatLabel: 'API Format',
    aiLlmModelLabel: 'Main LLM Model',
    aiImageModelLabel: 'ImageGen Model (Optional)',
    aiSaveApplyBtn: 'Save & Activate',
    aiTestBtn: 'Test Connection',
    aiTestOk: 'Connection verified!',
    aiTestFail: 'Unreachable—check Base URL and API Key',
    aiSavedToast: 'AI provider settings saved',
    aiOfflineFallbackHint: 'Even without an LLM configured, offline scenarios, dice checks, farming, and World Forge work out of the box.',
    aiImageFallbackTitle: 'No ImageGen API configured? You can still craft everything',
    aiImageFallbackDesc: 'Download the 21-frame pose template in World Forge, generate art in any web tool, and drop it here for automatic green-screen removal & foot alignment.',
    doomClockLabel: 'Doom Clock',
    doomClockRemaining: (rem, total) => `${rem}/${total} ticks left`,
    aquariumBadge: 'Free Roam Mode',
    interactPromptKey: 'E',
    interactTalkBtn: 'Talk',
    interactCheckBtn: 'Roll Check',
    onboardingTitle: 'Welcome to DiceFrame Worlds',
    onboardingSteps: [
      '1. Click Avatar below, walk with WASD, and press [E] near residents to talk or roll a skill check',
      '2. Use Dice Check (Perception / Insight / Persuasion / Stealth) to uncover Fate Seed clues and accuse the culprit',
      '3. Open World Forge to switch HD-2D terrain topologies & weather live, or construct 3D buildings and lights directly on the map',
    ],
    onboardingDismissBtn: 'Got it',
    hotbarDice: 'Dice Check',
    hotbarForge: 'World Forge',
    diceModalTitle: 'TRPG Skill Check & Confrontation Stage',
    diceModalSubtitle: 'Every check leaves real marks on resident trust, clues, and the Doom Clock.',
    diceTargetLabel: 'Target',
    diceSkillLabel: 'Skill',
    diceApproachPlaceholder: '(Optional) Describe how you approach the check...',
    diceRollBtn: 'Roll Dice',
    diceRolling: 'Rolling...',
    diceAccuseTab: 'Formal Accusation',
    diceCheckTab: 'Skill Check',
    diceAccuseTitle: 'Unveil the Fate Seed · Final Confrontation',
    diceAccuseSelectLabel: 'Accuse the Culprit (or Propose a Peaceful Pact)',
    diceAccuseMotivePlaceholder: 'Write your deduction or motive statement...',
    diceAccuseSubmitBtn: 'Deliver Verdict',
    dicePeacePactOption: 'Accuse Nobody · Broker a Peaceful Pact',
    diceLogTitle: 'Recent Check Log',
    diceNoLogsYet: 'No checks rolled yet. Approach someone and press [E] or roll right here!',
    skills: {
      perception: { label: 'Perception', desc: 'Spot physical traces, footprints & hidden caches' },
      insight: { label: 'Insight', desc: 'Read lies, micro-expressions & hidden thoughts' },
      persuasion: { label: 'Persuasion', desc: 'Coax secrets and build resident trust' },
      stealth: { label: 'Stealth', desc: 'Shadow suspects and verify alibis quietly' },
    },
    outcomes: {
      crit_success: 'CRITICAL SUCCESS!',
      success: 'Success',
      failure: 'Failure',
      crit_failure: 'CRITICAL FAILURE!',
    },
    clueKeys: {
      clue_nervous_alibi: 'You caught a glaring timeline contradiction in their alibi.',
      clue_midnight_sighting: 'A witness whispers they saw a familiar silhouette slip away at midnight.',
      clue_cleared_alibi: 'Quiet verification confirms a solid alibi—likely a red herring.',
      clue_physical_trace: 'You uncovered a crucial physical trace tucked at the scene!',
    },
    motiveKeys: {
      stolen_ledger: 'Forged Ledger Cover-up',
      broken_oath: 'Broken Old Oath',
      hidden_heirloom: 'Missing Heirloom',
      smuggled_relic: 'Smuggled Relic',
      secret_pact: 'Underground Pact',
    },
}
