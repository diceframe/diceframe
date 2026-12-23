export interface TownCopyV4WorldFeed {
    forgeTabStudioZones: string
    // v6 Stage B & C: Seed-Driven Procedural Map + Cross-Save Asset Library & .zip Packs
    mapModeLabel: string
    mapModePreset: string
    mapModeProcedural: string
    mapModeProceduralDesc: string
    proceduralRerollBtn: string
    proceduralWaterLabels: Record<string, string>
    librarySectionTitle: string
    libraryUploadBuildingBtn: string
    libraryUploadPropBtn: string
    libraryImportPackBtn: string
    libraryExportPackBtn: string
    libraryEmptyHint: string
    libraryAddedToast: string
    packImportedToast: (name: string) => string
    packImportFailedToast: string
    assetPackSelectLabel: string
    assetPackDefaultOption: string
    hd2dPitchLabel: string
    hd2dStreetBtn: string
    hd2dOverlookBtn: string
    hd2dRenderModeHd2d: string
    hd2dRenderModeClassic2d: string
    hd2dRoofPeekHint: string
    hd2dPlacePropBtn: string
    hd2dPlaceCancelBtn: string
    hd2dPlaceHintOk: string
    hd2dPlaceHintBlocked: string
    trpgFeedBtn: string
    trpgFeedTitle: string
    trpgFeedTabAll: string
    trpgFeedTabDrama: string
    trpgFeedTabChecks: string
    trpgFeedEmpty: string
    feedDayDivider: (day: number) => string
    autoPaceRunning: (speed: number) => string
    autoPacePaused: string
    triggerCauseLabels: Record<string, string>
    formatWorldEffect: (effect: {
      type: string
      actorName?: string
      targetName?: string
      locationName?: string
      detail?: string
    }) => string
    formatScenarioBeat: (beat: {
      kind: string
      phase?: string
      eventKey?: string
      actorName?: string
      targetName?: string
      detail?: string
      winner?: string
      round?: number
    }) => string
}

export const zhV4WorldFeed: TownCopyV4WorldFeed = {
    forgeTabStudioZones: '立绘与素材库',
    mapModeLabel: '世界地图生成方式',
    mapModePreset: '精选官方底图',
    mapModeProcedural: '种子随机 2K 拼装地图（每次换种子重构河流/道路/建筑）',
    mapModeProceduralDesc: '根据当前命运种子实时合成清爽不花的 2K 专属手绘地图，同步吐出 100% 精准防穿墙路网与建筑避雨区！',
    proceduralRerollBtn: '换个随机地形格局',
    proceduralWaterLabels: {
      vertical_river: '纵贯溪河',
      horizontal_river: '横江渡口',
      curved_river: '蜿蜒水巷',
      lake_bay: '湖畔半岛',
    },
    librarySectionTitle: '跨存档个人素材库 & 社区素材包 (.zip)',
    libraryUploadBuildingBtn: '入库新建筑 (PNG)',
    libraryUploadPropBtn: '入库新道具 (PNG)',
    libraryImportPackBtn: '导入社区素材包 (.zip)',
    libraryExportPackBtn: '导出我的素材库 (.zip)',
    libraryEmptyHint: '暂未沉淀个人素材。上传单件透明建筑/道具，或导入社区 .zip 素材包，即可在所有存档和种子随机地图中永久复用！',
    libraryAddedToast: '已沉淀到你的跨存档素材库！所有新旧存档均可复用',
    packImportedToast: (name) => `已导入素材包「${name}」！现在可用于建造与种子随机造镇`,
    packImportFailedToast: '素材包导入失败，请确认 .zip 内含 terrain/buildings/props PNG 素材',
    assetPackSelectLabel: '选用已导入的社区素材包（可选）',
    assetPackDefaultOption: '默认内置手绘母库',
    hd2dPitchLabel: '俯角',
    hd2dStreetBtn: '街景',
    hd2dOverlookBtn: '俯视',
    hd2dRenderModeHd2d: 'HD-2D',
    hd2dRenderModeClassic2d: '2D底图',
    hd2dRoofPeekHint: '悬停屋顶可透视室内',
    hd2dPlacePropBtn: '3D摆件',
    hd2dPlaceCancelBtn: '完成摆放',
    hd2dPlaceHintOk: '绿格可放置 · 左键落地',
    hd2dPlaceHintBlocked: '红格不可放置（河道或墙体）',
    trpgFeedBtn: '跑团实况',
    trpgFeedTitle: '跑团实况剧场',
    trpgFeedTabAll: '全部',
    trpgFeedTabDrama: '对白演戏',
    trpgFeedTabChecks: '骰子与线索',
    trpgFeedEmpty: '暂无演戏记录，推进一刻或让角色自由互动吧。',
    feedDayDivider: (day) => `第 ${day} 天`,
    autoPaceRunning: (speed) => `自动演进中（${speed}x）· 看戏即可，随时可化身或点按钮介入`,
    autoPacePaused: '已暂停演进 · 点击左上播放键或步进键继续',
    triggerCauseLabels: {
      god_whisper: '神谕触发',
      continuing_chat: '续聊前话',
      scheduled_meetup: '赴约碰头',
      weather_shelter: '雨中避雨',
      bulletin_rumor: '公告传闻',
      personal_goal: '循志相遇',
      daily_encounter: '街巷偶遇',
    },
    formatWorldEffect: (eff) => {
      if (eff.type === 'schedule_meetup') {
        return `达成约定：${eff.actorName || ''}${eff.targetName ? `与${eff.targetName}` : ''}约好 ${eff.detail || ''} 于${eff.locationName || ''}碰头`
      }
      if (eff.type === 'post_bulletin') {
        return `张贴公告：${eff.actorName || ''}在公告板贴出了「${eff.detail || ''}」`
      }
      if (eff.type === 'verify_rumor') {
        return `核实传闻：${eff.detail || ''}`
      }
      if (eff.type === 'move_goal') {
        return `动身前往：${eff.actorName || ''}决定前往${eff.locationName || eff.detail || ''}`
      }
      return eff.detail || ''
    },
    formatScenarioBeat: (beat) => {
      if (beat.kind === 'slice_of_life') {
        const map: Record<string, string> = {
          morning_market: `早市开摊：${beat.actorName || '镇民'}摆出今早新鲜货色`,
          midday_tea: `午后茶歇：${beat.actorName || '镇民'}泡起热茶招徕邻里闲话`,
          afternoon_craft: `午后手作：${beat.actorName || '镇民'}在街角忙活起手艺活`,
          evening_hearth: `傍晚围炉：${beat.actorName || '镇民'}点亮灯火，邻里陆续聚拢`,
        }
        return map[beat.eventKey || ''] || '小镇日常自然流转中'
      }
      if (beat.kind === 'werewolf') {
        if (beat.eventKey === 'vote_exile') return `黄昏表决：${beat.actorName || ''}被投票放逐`
        if (beat.eventKey === 'night_attack') return `黎明噩耗：${beat.actorName || ''}在昨夜倒下`
        if (beat.eventKey === 'peaceful_night') return `第 ${beat.round || 1} 夜平安度过`
        if (beat.phase === 'dusk_vote') return '黄昏钟响，全镇进入公开投票阶段'
        return `狼人杀自动推进至第 ${beat.round || 1} 轮`
      }
      if (beat.kind === 'council_vote') {
        if (beat.eventKey === 'verdict' && beat.actorName) return `议会表决落锤：${beat.actorName} 赢得本轮授权`
        if (beat.eventKey === 'new_round') return `议会开启第 ${beat.round || 1} 轮新议题`
        return `议会推进至「${beat.phase || ''}」阶段`
      }
      if (beat.kind === 'battle_royale') {
        if (beat.winner) return `荒岛终局：${beat.winner} 成功登上救援船！`
        if (beat.eventKey === 'eliminated') return `涨潮交锋：${beat.actorName || ''} 淘汰了 ${beat.targetName || ''}`
        return `潮水涨至第 ${beat.round || 1} 圈，求生者被迫聚拢`
      }
      return ''
    },
}

export const enV4WorldFeed: TownCopyV4WorldFeed = {
    forgeTabStudioZones: 'Library & Zones',
    mapModeLabel: 'World Map Generation Mode',
    mapModePreset: 'Curated Official Map',
    mapModeProcedural: 'Seed-Driven 2K Random Map (new rivers, roads & buildings per seed)',
    mapModeProceduralDesc: 'Synthesizes a clean, uncluttered 2K map directly from your seed with a 100% pixel-accurate walkable TMJ.',
    proceduralRerollBtn: 'Reroll Terrain Layout',
    proceduralWaterLabels: {
      vertical_river: 'North-South River',
      horizontal_river: 'Cross-Town Canal',
      curved_river: 'Winding Creek',
      lake_bay: 'Lakeside Peninsula',
    },
    librarySectionTitle: 'Cross-Save Asset Library & Community Packs (.zip)',
    libraryUploadBuildingBtn: 'Add Building (PNG)',
    libraryUploadPropBtn: 'Add Prop (PNG)',
    libraryImportPackBtn: 'Import Asset Pack (.zip)',
    libraryExportPackBtn: 'Export My Pack (.zip)',
    libraryEmptyHint: 'Your cross-save vault is empty. Add any building/prop PNG or import a community .zip pack to reuse across every town!',
    libraryAddedToast: 'Saved to your cross-save Asset Library!',
    packImportedToast: (name) => `Imported Asset Pack "${name}"! Ready for building & seeded maps.`,
    packImportFailedToast: 'Failed to import pack—ensure .zip contains terrain/buildings/props PNGs.',
    assetPackSelectLabel: 'Use Imported Asset Pack (Optional)',
    assetPackDefaultOption: 'Built-In Modular Library',
    hd2dPitchLabel: 'Pitch',
    hd2dStreetBtn: 'Street',
    hd2dOverlookBtn: 'Overlook',
    hd2dRenderModeHd2d: 'HD-2D',
    hd2dRenderModeClassic2d: '2D Map',
    hd2dRoofPeekHint: 'Hover roof to peek inside',
    hd2dPlacePropBtn: '3D Place',
    hd2dPlaceCancelBtn: 'Done',
    hd2dPlaceHintOk: 'Green tile ready · Click to place',
    hd2dPlaceHintBlocked: 'Blocked tile (water or wall)',
    trpgFeedBtn: 'Live Script',
    trpgFeedTitle: 'Live TRPG Theater',
    trpgFeedTabAll: 'All',
    trpgFeedTabDrama: 'Dialogue',
    trpgFeedTabChecks: 'Dice & Clues',
    trpgFeedEmpty: 'No scenes yet. Advance a tick to watch the cast act.',
    feedDayDivider: (day) => `Day ${day}`,
    autoPaceRunning: (speed) => `Auto-running (${speed}x) · Watch live or intervene anytime`,
    autoPacePaused: 'Paused · Click Play or Step in the top-left to advance',
    triggerCauseLabels: {
      god_whisper: 'Whisper',
      continuing_chat: 'Follow-up',
      scheduled_meetup: 'Meetup',
      weather_shelter: 'Rain Shelter',
      bulletin_rumor: 'Bulletin Rumor',
      personal_goal: 'Personal Goal',
      daily_encounter: 'Passing By',
    },
    formatWorldEffect: (eff) => {
      if (eff.type === 'schedule_meetup') {
        return `Meetup set: ${eff.actorName || ''}${eff.targetName ? ` & ${eff.targetName}` : ''} at ${eff.locationName || ''} (${eff.detail || ''})`
      }
      if (eff.type === 'post_bulletin') {
        return `Posted notice: ${eff.actorName || ''} pinned "${eff.detail || ''}"`
      }
      if (eff.type === 'verify_rumor') {
        return `Rumor checked: ${eff.detail || ''}`
      }
      if (eff.type === 'move_goal') {
        return `Heading out: ${eff.actorName || ''} set off for ${eff.locationName || eff.detail || ''}`
      }
      return eff.detail || ''
    },
    formatScenarioBeat: (beat) => {
      if (beat.kind === 'slice_of_life') {
        const map: Record<string, string> = {
          morning_market: `Morning stalls open: ${beat.actorName || 'A neighbor'} set out fresh goods`,
          midday_tea: `Midday tea: ${beat.actorName || 'A neighbor'} brewed a pot for passersby`,
          afternoon_craft: `Afternoon craft: ${beat.actorName || 'A neighbor'} started workshop chores`,
          evening_hearth: `Evening hearth: ${beat.actorName || 'A neighbor'} lit the warm lanterns`,
        }
        return map[beat.eventKey || ''] || 'Daily town rhythm flows onward'
      }
      if (beat.kind === 'werewolf') {
        if (beat.eventKey === 'vote_exile') return `Dusk ballot: ${beat.actorName || ''} was exiled`
        if (beat.eventKey === 'night_attack') return `Dawn news: ${beat.actorName || ''} fell during the night`
        if (beat.eventKey === 'peaceful_night') return `Night ${beat.round || 1} passed peacefully`
        if (beat.phase === 'dusk_vote') return 'Dusk bell rang — village voting begins'
        return `Werewolf advanced to Round ${beat.round || 1}`
      }
      if (beat.kind === 'council_vote') {
        if (beat.eventKey === 'verdict' && beat.actorName) return `Council verdict: ${beat.actorName} won the mandate`
        if (beat.eventKey === 'new_round') return `Council opened Round ${beat.round || 1}`
        return `Council moved to ${beat.phase || ''}`
      }
      if (beat.kind === 'battle_royale') {
        if (beat.winner) return `Island finale: ${beat.winner} escaped on the rescue boat!`
        if (beat.eventKey === 'eliminated') return `Tide clash: ${beat.actorName || ''} eliminated ${beat.targetName || ''}`
        return `Tide rose to Ring ${beat.round || 1}`
      }
      return ''
    },
}
