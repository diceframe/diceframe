export interface TownCopyV4Forge {
    forgeTitle: string
    forgeSubtitle: string
    forgeTabPlots: string
    forgeTabMap: string
    forgeTabSprite: string
    forgeTabZones: string
    forgePlotLevel: (lv: number, max: number) => string
    forgePlotUpgradeBtn: string
    forgePlotReplaceImgBtn: string
    forgePlotCustomTag: string
    forgeMapUploadBtn: string
    forgeMapBrushWalkable: string
    forgeMapBrushErase: string
    forgeMapBrushSize: string
    forgeMapZoneNameLabel: string
    forgeMapSaveBtn: string
    forgeMapHint: string
    forgeMapSavedToast: string
    forgeSpritePreviewTitle: string
    forgeSpritePlayDir: Record<'left' | 'right' | 'down' | 'up', string>
    forgeSpriteUploadBtn: string
    forgeSpriteApplyAvatarBtn: string
    forgeZonesTitle: string
    forgeZoneActiveBadge: string
    forgeZoneSwitchBtn: string
    forgeZoneNames: Record<string, string>
    forgeVisitorTitle: string
    forgeVisitorNamePlaceholder: string
    forgeVisitorOriginPlaceholder: string
    forgeVisitorNotePlaceholder: string
    forgeVisitorInviteBtn: string
    forgeVisitorEmpty: string
    forgeVisitorDaysLeft: (days: number) => string
    customUploadPortraitBtn: string
    customUploadSpriteBtn: string
    downloadTemplate21Btn: string
    customOpeningMapBtn: string
    customOpeningMapClearBtn: string
    customOpeningMapBadge: string
    openingAtmosphereLabel: string
    openingAtmospheres: Array<{ id: string; label: string; weather: 'sunny' | 'rainy'; minutes: number }>
}

export const zhV4Forge: TownCopyV4Forge = {
    forgeTitle: '造镇工坊 · 局部替换 · 地图涂抹 · 多区域',
    forgeSubtitle: '无需重画整张大图：支持单独替换某栋建筑、15 秒手涂可行走道路生成 map.tmj、四向预览 21 帧立绘与跨区切换。',
    forgeTabPlots: '建筑局部替换',
    forgeTabMap: '自定义地图与路网',
    forgeTabSprite: '21 帧立绘预览',
    forgeTabZones: '多区域与串门',
    forgePlotLevel: (lv, max) => `Lv.${lv} / ${max}`,
    forgePlotUpgradeBtn: '升级建筑',
    forgePlotReplaceImgBtn: '上传/替换贴图',
    forgePlotCustomTag: '已替换局部贴图',
    forgeMapUploadBtn: '选择自定义底图 (PNG/JPG)',
    forgeMapBrushWalkable: '绿色路网画笔',
    forgeMapBrushErase: '橡皮擦（墙体/障碍）',
    forgeMapBrushSize: '笔刷大小',
    forgeMapZoneNameLabel: '区域名称',
    forgeMapSaveBtn: '生成 map.tmj 并应用',
    forgeMapHint: '在底图上直接用绿色画笔涂出居民与化身可以行走的道路和广场，点击保存即可自动生成标准 Tiled map.tmj！',
    forgeMapSavedToast: '自定义地图与行走路网已保存并切换生效！',
    forgeSpritePreviewTitle: '21 帧四方向实时行走预览（保存前即可检视动作）',
    forgeSpritePlayDir: { left: '向左走', right: '向右走', down: '向下走', up: '向上走' },
    forgeSpriteUploadBtn: '上传 21 帧绿幕图并自动抠图',
    forgeSpriteApplyAvatarBtn: '设为我的化身皮肤',
    forgeZonesTitle: '多区域地图册（大地图 ↔ 室内秘境 / 自定义区）',
    forgeZoneActiveBadge: '当前所在',
    forgeZoneSwitchBtn: '前往该区域',
    forgeZoneNames: {
      zoneMain: '主城镇大地图',
      zoneSanctuary: '室内私密据点 / 秘境',
      zoneCustom: '自定义扩建区域',
    },
    forgeVisitorTitle: '异步串门旅人卡（欢迎好友角色来做客 3 天）',
    forgeVisitorNamePlaceholder: '旅人姓名',
    forgeVisitorOriginPlaceholder: '来自哪个小镇',
    forgeVisitorNotePlaceholder: '随行口信或旅途见闻...',
    forgeVisitorInviteBtn: '接待来访旅人',
    forgeVisitorEmpty: '暂无来访旅人。填写旅人卡即可邀请好友角色来镇上留宿并写下见闻早报！',
    forgeVisitorDaysLeft: (days) => `剩余作客 ${days} 天`,
    customUploadPortraitBtn: '上传头像',
    customUploadSpriteBtn: '上传 21 帧图',
    downloadTemplate21Btn: '下载 21 帧模板',
    customOpeningMapBtn: '上传自定义世界地图 (PNG/JPG)',
    customOpeningMapClearBtn: '恢复内置地图',
    customOpeningMapBadge: '自定义底图已加载',
    openingAtmosphereLabel: '开局时辰与天气（真实作用于场景雨效、光影与剧情氛围）',
    openingAtmospheres: [
      { id: 'morning_sun', label: '清晨晴光 · 07:30', weather: 'sunny', minutes: 450 },
      { id: 'noon_sun', label: '午后暖阳 · 14:00', weather: 'sunny', minutes: 840 },
      { id: 'dusk_rain', label: '暮色细雨 · 18:30', weather: 'rainy', minutes: 1110 },
      { id: 'night_rain', label: '深夜雨夜 · 22:00', weather: 'rainy', minutes: 1320 },
    ],
}

export const enV4Forge: TownCopyV4Forge = {
    forgeTitle: 'World Forge · Partial Swaps · Map Painter · Multi-Zone',
    forgeSubtitle: 'Replace single buildings without redrawing the 2K map, paint walkable map.tmj roads in 15s, preview 21-frame walk cycles, and expand zones.',
    forgeTabPlots: 'Building Plots',
    forgeTabMap: 'Map & Road Painter',
    forgeTabSprite: '21-Frame Studio',
    forgeTabZones: 'Zones & Visitors',
    forgePlotLevel: (lv, max) => `Lv.${lv} / ${max}`,
    forgePlotUpgradeBtn: 'Upgrade Plot',
    forgePlotReplaceImgBtn: 'Swap Building PNG',
    forgePlotCustomTag: 'Custom Override Active',
    forgeMapUploadBtn: 'Choose Map Image (PNG/JPG)',
    forgeMapBrushWalkable: 'Walkable Road Brush',
    forgeMapBrushErase: 'Eraser (Obstacle)',
    forgeMapBrushSize: 'Brush Size',
    forgeMapZoneNameLabel: 'Zone Name',
    forgeMapSaveBtn: 'Export map.tmj & Apply',
    forgeMapHint: 'Paint green over walkable streets and plazas directly on your map image, then save to generate a real Tiled map.tmj!',
    forgeMapSavedToast: 'Custom map & walkable map.tmj saved and activated!',
    forgeSpritePreviewTitle: 'Live 21-Frame 4-Direction Walk Preview',
    forgeSpritePlayDir: { left: 'Walk Left', right: 'Walk Right', down: 'Walk Down', up: 'Walk Up' },
    forgeSpriteUploadBtn: 'Upload 21-Frame Green-Screen PNG',
    forgeSpriteApplyAvatarBtn: 'Equip on My Avatar',
    forgeZonesTitle: 'Multi-Zone Atlas (Overworld <-> Interior / Custom)',
    forgeZoneActiveBadge: 'Active',
    forgeZoneSwitchBtn: 'Travel Here',
    forgeZoneNames: {
      zoneMain: 'Main Overworld Town',
      zoneSanctuary: 'Interior Sanctuary / Hideout',
      zoneCustom: 'Custom Expanded Zone',
    },
    forgeVisitorTitle: 'Async Visiting Traveler Card (3-Day Stay)',
    forgeVisitorNamePlaceholder: 'Traveler name',
    forgeVisitorOriginPlaceholder: 'Home town',
    forgeVisitorNotePlaceholder: 'Travel note or greeting...',
    forgeVisitorInviteBtn: 'Welcome Visitor',
    forgeVisitorEmpty: 'No visitors currently in town. Send a traveler card to host a guest!',
    forgeVisitorDaysLeft: (days) => `${days}d stay left`,
    customUploadPortraitBtn: 'Upload Portrait',
    customUploadSpriteBtn: 'Upload 21-Frame',
    downloadTemplate21Btn: '21-Frame Template',
    customOpeningMapBtn: 'Upload Custom World Map (PNG/JPG)',
    customOpeningMapClearBtn: 'Use Built-In Map',
    customOpeningMapBadge: 'Custom Map Ready',
    openingAtmosphereLabel: 'Opening Time & Weather (drives live rain, lighting & drama tone)',
    openingAtmospheres: [
      { id: 'morning_sun', label: 'Morning Sun · 07:30', weather: 'sunny', minutes: 450 },
      { id: 'noon_sun', label: 'Afternoon Glow · 14:00', weather: 'sunny', minutes: 840 },
      { id: 'dusk_rain', label: 'Dusk Rain · 18:30', weather: 'rainy', minutes: 1110 },
      { id: 'night_rain', label: 'Midnight Storm · 22:00', weather: 'rainy', minutes: 1320 },
    ],
}
