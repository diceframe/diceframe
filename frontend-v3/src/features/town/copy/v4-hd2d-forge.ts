export interface TownCopyV4Hd2dForge {
    // HD-2D Native World Forge Studio
    hd2dForgeTitle: string
    hd2dForgeSub: string
    hd2dForgeTabTerrain: string
    hd2dForgeTabTemplates: string
    hd2dForgeTabBuildings: string
    hd2dForgeTabProps: string
    hd2dForgeTabVault: string
    hd2dForgeApplyWorldBtn: string
    hd2dForgeWorldAppliedToast: string
    hd2dForgeTimeLabel: string
    hd2dForgeWeatherLabel: string
    hd2dForgeWeatherSunny: string
    hd2dForgeWeatherRainy: string
    hd2dForgeBuildHint: string
    hd2dForgeBuiltListTitle: string
    hd2dForgeBuiltEmpty: string
    hd2dForgePlaceNowBtn: string
    hd2dForgePropHint: string
    hd2dForgeOpenLiveConsoleBtn: string
    hd2dMapTemplates: Record<string, { label: string; desc: string }>
    hd2dTemplateHint: string
    hd2dTemplateSaveTitle: string
    hd2dTemplateNamePlaceholder: string
    hd2dTemplateDescPlaceholder: string
    hd2dTemplateSaveBtn: string
    hd2dTemplateApplyBtn: string
    hd2dTemplateAppliedToast: string
    hd2dTemplateSavedToast: string
    hd2dTemplateDeletedToast: string
    hd2dTemplateClearBtn: string
    hd2dTemplateClearedToast: string
    hd2dTemplateBuiltinTag: string
    hd2dTemplateCustomTag: string
    hd2dTemplateCounts: (buildings: number, props: number) => string
    hd2dBuildCustomNamePlaceholder: string
    hd2dRotateHint: (deg: number) => string
    hd2dPropRenameBtn: string
    hd2dPropRenamedToast: string
    wizardMapTemplateLabel: string
    wizardMapTemplateNone: string
    wizardTemplateUniversalTab: string
    browseAllSkinsBtn: (count: number) => string
    skinGalleryTitle: string
    skinGallerySub: string
    skinGalleryActiveTag: string
    hd2dForgePropCatAll: string
    hd2dForgePropCatLights: string
    hd2dForgePropCatCivic: string
    hd2dForgePropCatCamp: string
    hd2dForgePropCatCraft: string
}

export const zhV4Hd2dForge: TownCopyV4Hd2dForge = {
    hd2dForgeTitle: 'HD-2D 造镇工坊 · 地图模板 · 3D 建房 · 摆件资产',
    hd2dForgeSub: '新建筑落成后会自动注册为 AI 居民可前往的真实地点，也可将当前地图布局保存为可复用的地图模板。',
    hd2dForgeTabTerrain: '地形与气候',
    hd2dForgeTabTemplates: '地图模板',
    hd2dForgeTabBuildings: '3D 建房',
    hd2dForgeTabProps: '3D 摆件',
    hd2dForgeTabVault: '素材库与串门',
    hd2dForgeApplyWorldBtn: '应用地形与气候',
    hd2dForgeWorldAppliedToast: 'HD-2D 地形拓扑与气候已实时重绘并保存！',
    hd2dForgeTimeLabel: '昼夜时刻（实时光影与街灯）',
    hd2dForgeWeatherLabel: '天气系统',
    hd2dForgeWeatherSunny: '晴朗',
    hd2dForgeWeatherRainy: '细雨',
    hd2dForgeBuildHint: '共有 12 种主题自适应 3D 建筑：可先填入自定义地名，点放置回到 3D 地图（按 R 旋转朝向），落成后 AI 居民会自动识别并造访！',
    hd2dForgeBuiltListTitle: '已建 3D 建筑（已同步为 AI 地点）',
    hd2dForgeBuiltEmpty: '暂未自建新建筑。选择上方任意原型，回到 3D 空地即可建造！',
    hd2dForgePlaceNowBtn: '去 3D 放置',
    hd2dForgePropHint: '共有 20 种 3D 场景摆件（含真实点光源灯火、水井、雕像、营帐与木舟），按 R 键可旋转 90° 朝向。',
    hd2dForgeOpenLiveConsoleBtn: '打开右侧跑团实况控制台',
    hd2dMapTemplates: {
      tplGrandMarket: { label: '繁华环城集市', desc: '环镇大道配商铺、药铺、钟楼、水井与灯笼货摊群' },
      tplFrontierFort: { label: '河谷守望要塞', desc: '石砌门楼、瞭望钟楼、议事厅、铁匠铺与营帐火盆防线' },
      tplSanctuaryGrove: { label: '幽静圣堂庭院', desc: '雪谷神殿、藏书阁、药铺配祭坛、石雕、茶座与花坛' },
      tplCastawayHarbor: { label: '环岛补给港湾', desc: '灯塔钟楼、码头货栈、双茅屋、木舟、篝火与求生帐篷' },
      tplTwilightFair: { label: '双河夜市灯会', desc: '双河交汇配酒馆、神殿、杂货铺与成排风灯夜市' },
      tplBlankPeninsula: { label: '海岸空白画布', desc: '清爽无多余摆件的半岛地形，适合从零自由造镇' },
    },
    hd2dTemplateHint: '一键套用精选格局模板，或用新建筑/摆件改好当前地图后保存为自己的专属模板，随时复用到任意存档。',
    hd2dTemplateSaveTitle: '将当前地图布局保存为新模板',
    hd2dTemplateNamePlaceholder: '模板名称（如：我的古风夜市 / 狼人杀堡垒）',
    hd2dTemplateDescPlaceholder: '简短说明布局特点（选填）',
    hd2dTemplateSaveBtn: '保存为模板',
    hd2dTemplateApplyBtn: '套用模板',
    hd2dTemplateAppliedToast: '地图模板已套用！新建筑已同步为 AI 地点',
    hd2dTemplateSavedToast: '已保存为可复用地图模板！',
    hd2dTemplateDeletedToast: '已删除自定义地图模板',
    hd2dTemplateClearBtn: '清空当前自建与摆件',
    hd2dTemplateClearedToast: '已清空当前区域所有自建建筑与摆件',
    hd2dTemplateBuiltinTag: '内置模板',
    hd2dTemplateCustomTag: '我的模板',
    hd2dTemplateCounts: (b, p) => `${b} 座建筑 · ${p} 件摆件`,
    hd2dBuildCustomNamePlaceholder: '自定义建筑名（留空使用默认名，如：醉仙楼）',
    hd2dRotateHint: (deg) => `朝向 ${deg}°（按 R 旋转）`,
    hd2dPropRenameBtn: '改名',
    hd2dPropRenamedToast: '名称已更新并同步至 AI 地点！',
    wizardMapTemplateLabel: '开局地图布局模板（可选，含预设 3D 建筑与摆件）',
    wizardMapTemplateNone: '默认自然格局（不额外预置）',
    wizardTemplateUniversalTab: '通用角色',
    browseAllSkinsBtn: (n) => `浏览全部形象 (${n})`,
    skinGalleryTitle: '选择角色形象',
    skinGallerySub: '悬停可预览角色动态，点击一键套用角色动画与配套头像',
    skinGalleryActiveTag: '当前',
    hd2dForgePropCatAll: '全部 (20)',
    hd2dForgePropCatLights: '灯火照明',
    hd2dForgePropCatCivic: '城镇地标',
    hd2dForgePropCatCamp: '营地航海',
    hd2dForgePropCatCraft: '市集农作',
}

export const enV4Hd2dForge: TownCopyV4Hd2dForge = {
    hd2dForgeTitle: 'HD-2D World Forge · Templates · 3D Build · Props',
    hd2dForgeSub: 'Every custom building automatically becomes a live AI location, and you can save edited layouts as reusable map templates.',
    hd2dForgeTabTerrain: 'Terrain & Sky',
    hd2dForgeTabTemplates: 'Map Templates',
    hd2dForgeTabBuildings: '3D Buildings',
    hd2dForgeTabProps: '3D Props',
    hd2dForgeTabVault: 'Vault & Visitors',
    hd2dForgeApplyWorldBtn: 'Apply Terrain & Climate',
    hd2dForgeWorldAppliedToast: 'HD-2D world topology and climate updated live!',
    hd2dForgeTimeLabel: 'Time of Day (Live Sun, Moon & Lamps)',
    hd2dForgeWeatherLabel: 'Weather',
    hd2dForgeWeatherSunny: 'Clear',
    hd2dForgeWeatherRainy: 'Rainy',
    hd2dForgeBuildHint: '12 theme-adaptive 3D building archetypes: enter an optional name, press R to rotate in 3D, and AI residents immediately visit what you build!',
    hd2dForgeBuiltListTitle: 'Constructed 3D Buildings (Synced as AI Locations)',
    hd2dForgeBuiltEmpty: 'No custom 3D buildings yet. Pick any archetype above to build on an open lot!',
    hd2dForgePlaceNowBtn: 'Place in 3D',
    hd2dForgePropHint: '20 3D world props (lit campfires, wells, statues, tents, boats & more). Press R to rotate 90° while placing.',
    hd2dForgeOpenLiveConsoleBtn: 'Open Live Theater Console',
    hd2dMapTemplates: {
      tplGrandMarket: { label: 'Grand Ring Market', desc: 'Ring boulevard with store, apothecary, watchtower, well & market stalls' },
      tplFrontierFort: { label: 'Frontier Keep', desc: 'Stone gatehouse, watchtower, council hall, armory forge & scout camp' },
      tplSanctuaryGrove: { label: 'Sanctuary Grove', desc: 'Alpine shrine, library, clinic, votive altar, statue & tea courtyard' },
      tplCastawayHarbor: { label: 'Castaway Harbor', desc: 'Signal lighthouse, boathouse, beach huts, skiff, campfire & tents' },
      tplTwilightFair: { label: 'Twilight Lantern Fair', desc: 'Twin rivers with riverside tavern, shrine, curio shop & lantern market' },
      tplBlankPeninsula: { label: 'Blank Coastal Canvas', desc: 'Clean peninsula with zero extra placements for freeform building' },
    },
    hd2dTemplateHint: 'Apply curated starter layouts in one click, or save your customized map as a reusable template across all saves.',
    hd2dTemplateSaveTitle: 'Save Current Map Layout as Template',
    hd2dTemplateNamePlaceholder: 'Template name (e.g. Night Market / Mystery Keep)',
    hd2dTemplateDescPlaceholder: 'Short layout notes (optional)',
    hd2dTemplateSaveBtn: 'Save Template',
    hd2dTemplateApplyBtn: 'Apply Template',
    hd2dTemplateAppliedToast: 'Map template applied! Custom buildings synced as AI locations.',
    hd2dTemplateSavedToast: 'Saved as a reusable map template!',
    hd2dTemplateDeletedToast: 'Deleted custom map template.',
    hd2dTemplateClearBtn: 'Clear Custom Buildings & Props',
    hd2dTemplateClearedToast: 'Cleared all custom buildings and props in this zone.',
    hd2dTemplateBuiltinTag: 'Built-in',
    hd2dTemplateCustomTag: 'Custom',
    hd2dTemplateCounts: (b, p) => `${b} buildings · ${p} props`,
    hd2dBuildCustomNamePlaceholder: 'Custom building name (optional, e.g. Moonlit Inn)',
    hd2dRotateHint: (deg) => `Facing ${deg}° (Press R to rotate)`,
    hd2dPropRenameBtn: 'Rename',
    hd2dPropRenamedToast: 'Name updated and synced to AI locations!',
    wizardMapTemplateLabel: 'Starter Map Template (Optional, includes preset 3D buildings & props)',
    wizardMapTemplateNone: 'Default Natural Layout (No extra presets)',
    wizardTemplateUniversalTab: 'Universal Cast',
    browseAllSkinsBtn: (n) => `Browse All (${n})`,
    skinGalleryTitle: 'Choose Character Appearance',
    skinGallerySub: 'Hover any character to preview animation; click to apply sprite & matching portrait',
    skinGalleryActiveTag: 'Active',
    hd2dForgePropCatAll: 'All (20)',
    hd2dForgePropCatLights: 'Lights & Fire',
    hd2dForgePropCatCivic: 'Civic & Plaza',
    hd2dForgePropCatCamp: 'Camp & Coast',
    hd2dForgePropCatCraft: 'Market & Craft',
}
