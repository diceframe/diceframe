import type { TownPropKind } from '../types'

export interface TownCopyV4PropsArt {
    forgePropKinds: Record<TownPropKind, { label: string; desc: string }>
    forgePropPlacedList: string
    forgePropRemoveBtn: string
    propPlacedToast: string
    propTooCloseToast: string
    // ArtGen (Seedream 5.5 transparent PNG), Token Sprite Mode & Optional Step 5 Forge
    plotImageUpdatedToast: string
    plotImageClearedToast: string
    plotClearImgBtn: string
    uploadFailedToast: string
    artGenNeedConfigToast: string
    artGenWorkingToast: string
    artGenFailedToast: string
    artGenSuccessToast: string
    aiGenPortraitBtn: string
    aiGenSprite21Btn: string
    artExtraPromptLabel: string
    artExtraPromptPlaceholder: string
    aiGenMapBtn: string
    aiGenPropBtn: string
    aiGenBuildingBtn: string
    tokenModeLabel: string
    tokenModeHint: string
    advancedSpriteToggle: string
    copySpritePromptBtn: string
    copySpritePromptToast: string
    wizardTabForgeOptional: string
    wizardForgeOptionalBanner: string
}

export const zhV4PropsArt: TownCopyV4PropsArt = {
    forgePropKinds: {
      // 12 Buildable 3D Buildings (auto-sync into AI locations!)
      build_cottage: { label: '民居小屋', desc: '可掀屋顶与暖灯室内，建好即注册为新地点' },
      build_tavern: { label: '酒馆茶楼', desc: '双开大门、厅堂桌椅与门廊灯笼，居民社交聚点' },
      build_smithy: { label: '锻造铁匠铺', desc: '石墙烟囱、炭火炉灶、铁砧与兵器架' },
      build_archive: { label: '藏书阁 / 书院', desc: '双排高书架、烛火书案，适合查案与研读典籍' },
      build_store: { label: '杂货商铺', desc: '绿白遮雨篷、货柜与货箱，激活镇内商贸氛围' },
      build_council: { label: '议事厅 / 衙门', desc: '大跨度石基大厅，适合投票审判与公议密谈' },
      build_watchtower: { label: '瞭望钟楼', desc: '高耸尖顶石塔与铁艺风标，俯瞰全镇地标' },
      build_apothecary: { label: '药铺 / 炼金屋', desc: '冒着微光的草药釜与药柜，医治与秘药工坊' },
      build_shrine: { label: '神殿 / 祠堂', desc: '供奉烛火祭坛与祈愿红毯，神秘气息据点' },
      build_dockhouse: { label: '码头货栈', desc: '木构临水仓棚，堆满橡木桶与远航货箱' },
      build_hut: { label: '茅草木棚', desc: '斜坡草顶原木棚屋，适合荒野与海岛营地' },
      build_gatehouse: { label: '石砌门楼', desc: '平顶城垛石构关隘，守卫全镇出入口' },
      // 20 Interactive 3D World Props
      campfire: { label: '暖光篝火', desc: '入夜燃起跳动火苗与大片暖晕，吸引居民围坐' },
      lantern_post: { label: '铁艺灯柱', desc: '黄昏与夜晚自动亮起守夜灯火' },
      wind_lantern: { label: '朱漆风灯柱', desc: '高挑红柱垂挂暖黄大灯笼，夜市与庭院点睛' },
      brazier: { label: '铁制火盆', desc: '石基三足烈焰火盆，守城门楼与广场常备' },
      bench: { label: '木质长椅', desc: '供居民停歇闲聊的街边长凳' },
      stall: { label: '市集货摊', desc: '红白布篷与瓜果篮筐，点亮市集烟火气' },
      noticeboard: { label: '镇心告示牌', desc: '立在广场口的木框公告牌，扩散传闻与布告' },
      stone_well: { label: '石砌水井', desc: '带斜坡木棚与吊桶的古朴水井' },
      statue: { label: '守护石雕', desc: '石阶基座上的镇心纪念雕像' },
      stone_table: { label: '石桌茶座', desc: '四方石凳配清茶瓷壶，庭院雅聚必备' },
      flower_bed: { label: '石框花坛', desc: '随世界主题自动切换花色的精致草药花圃' },
      altar: { label: '祈愿石坛', desc: '铺红绸、点双烛的户外小型祭坛，入夜微光' },
      camp_tent: { label: '旅人帐篷', desc: '人字帆布营帐，适合野外哨卡与求生营地' },
      supply_crate: { label: '补给木箱', desc: '铁箍加固的堆叠探险物资箱' },
      barrel_stack: { label: '橡木酒桶堆', desc: '酒馆门前与码头常见的三叠木桶' },
      signpost: { label: '岔路路标', desc: '双向木牌指路柱，点缀街口与林道' },
      drying_rack: { label: '晾晒木架', desc: '悬挂布匹与海货的渔村生活架' },
      wooden_boat: { label: '停泊木舟', desc: '搁浅在岸边或渡口的带桨小渔船' },
      haystack: { label: '金黄草垛', desc: '田园村口与农庄常见的堆叠干草堆' },
      wood_fence: { label: '木质栅栏', desc: '模块化两格围栏，轻松圈出院落与防线' },
    },
    forgePropPlacedList: '已落地实体道具',
    forgePropRemoveBtn: '拆除',
    propPlacedToast: '实体道具已落地到小镇实景中！',
    propTooCloseToast: '此处与已有道具距离过近，请换一处空地摆放',
    plotImageUpdatedToast: '建筑贴图已更新并同步至小镇实景！',
    plotImageClearedToast: '已恢复该建筑的原始底图外观',
    plotClearImgBtn: '恢复原状',
    uploadFailedToast: '图片上传失败，请确认图片格式（PNG/JPG/WEBP）及登录状态',
    artGenNeedConfigToast: '请先在 DiceFrame「设置 → AI 服务商」或右上角「配置 AI」绑定图像生成模型（如 Seedream / Gemini / GPT Image）',
    artGenWorkingToast: '正在调用生图模型绘制，请稍候…',
    artGenFailedToast: 'AI 生图失败，请检查图像模型配置或网络状态',
    artGenSuccessToast: 'AI 图像已生成并自动载入！',
    aiGenPortraitBtn: 'AI 生成头像',
    aiGenSprite21Btn: 'AI 生成角色动画',
    artExtraPromptLabel: '外观/服饰附加要求（AI 生图选填）',
    artExtraPromptPlaceholder: '如：银色高马尾、青白古风长袍、腰间佩剑、手持油纸伞…',
    aiGenMapBtn: 'AI 生成 2K 俯视地图',
    aiGenPropBtn: 'AI 生成透明道具图',
    aiGenBuildingBtn: 'AI 生成透明建筑',
    tokenModeLabel: '使用「头像立牌棋子」模式（免角色动画图，单张头像即可上场走路）',
    tokenModeHint: '普通玩家只需传一张头像即可本色行走，完全无需准备 21 帧精灵表。',
    advancedSpriteToggle: '进阶：自定义角色行走动画（可选）',
    copySpritePromptBtn: '复制生图 Prompt',
    copySpritePromptToast: '已复制 21 帧标准生图提示词，可贴到 Seedream / Gemini / ChatGPT 出图后直接拖回！',
    wizardTabForgeOptional: '5. 地图精修 (可选)',
    wizardForgeOptionalBanner: '此步骤完全可选：可直接点左下角「生成并入住」秒开，也可在这里提前修路网、框选房间与摆放初始道具。',
}

export const enV4PropsArt: TownCopyV4PropsArt = {
    forgePropKinds: {
      build_cottage: { label: 'Cottage', desc: 'Cozy 3D house with peel-away roof & auto-registered AI location' },
      build_tavern: { label: 'Tavern Hall', desc: 'Lively timber hall with tables, counter & porch lanterns' },
      build_smithy: { label: 'Blacksmith Forge', desc: 'Stone forge with chimney, glowing hearth, anvil & weapon rack' },
      build_archive: { label: 'Library Archive', desc: 'Twin bookshelves & candlelit scholar desk for research' },
      build_store: { label: 'General Store', desc: 'Striped awning merchant shop with supply crates & counter' },
      build_council: { label: 'Council Hall', desc: 'Grand stone-foundation hall for town debates & trials' },
      build_watchtower: { label: 'Watchtower', desc: 'Tall spire tower overlooking the entire settlement' },
      build_apothecary: { label: 'Apothecary', desc: 'Herbalist clinic with glowing cauldron & medicine shelves' },
      build_shrine: { label: 'Shrine / Chapel', desc: 'Sacred sanctuary with candlelit altar & ceremonial rug' },
      build_dockhouse: { label: 'Dock Warehouse', desc: 'Timber waterfront boathouse stocked with barrels & cargo' },
      build_hut: { label: 'Thatch Hut', desc: 'Pitched thatch-roof cabin ideal for frontier or island camps' },
      build_gatehouse: { label: 'Stone Gatehouse', desc: 'Crenellated stone bastion guarding town approaches' },
      campfire: { label: 'Campfire', desc: 'Flickering hearth with warm night glow that draws residents' },
      lantern_post: { label: 'Lantern Post', desc: 'Iron streetlamp illuminating dusk & night pathways' },
      wind_lantern: { label: 'Festival Lantern', desc: 'Tall lacquered pillar with warm hanging silk lantern' },
      brazier: { label: 'Fire Brazier', desc: 'Iron firebowl on stone plinth for gates & plazas' },
      bench: { label: 'Wooden Bench', desc: 'Cozy roadside bench for resting and gossip' },
      stall: { label: 'Market Stall', desc: 'Canopied merchant stall stocked with fresh goods' },
      noticeboard: { label: 'Notice Board', desc: 'Wooden plaza board spreading town bulletins & rumors' },
      stone_well: { label: 'Stone Well', desc: 'Canopied village well with hanging wooden bucket' },
      statue: { label: 'Guardian Statue', desc: 'Carved stone monument on a stepped plaza plinth' },
      stone_table: { label: 'Stone Tea Table', desc: 'Courtyard stone table with four stools & teapot' },
      flower_bed: { label: 'Flower Planter', desc: 'Stone-edged garden bed adapting blossoms to world theme' },
      altar: { label: 'Votive Altar', desc: 'Outdoor stone shrine altar with glowing candles' },
      camp_tent: { label: 'Adventurer Tent', desc: 'A-frame canvas camp tent for scouts & survivors' },
      supply_crate: { label: 'Supply Crates', desc: 'Iron-banded expedition supply stack' },
      barrel_stack: { label: 'Oak Barrels', desc: 'Stacked iron-hooped barrels for taverns & docks' },
      signpost: { label: 'Crossroad Signpost', desc: 'Directional wooden signpost for trails & lanes' },
      drying_rack: { label: 'Drying Rack', desc: 'Timber drying frame with hanging cloth & provisions' },
      wooden_boat: { label: 'Wooden Skiff', desc: 'Beached wooden rowboat with resting oar' },
      haystack: { label: 'Haystack', desc: 'Golden farm hay mound for pastoral outskirts' },
      wood_fence: { label: 'Timber Fence', desc: 'Modular 2-tile fence rail for yards & perimeters' },
    },
    forgePropPlacedList: 'Placed World Props',
    forgePropRemoveBtn: 'Remove',
    propPlacedToast: 'World prop placed live on the map!',
    propTooCloseToast: 'Too close to another prop—pick a clearer spot.',
    plotImageUpdatedToast: 'Building overlay updated live on the map!',
    plotImageClearedToast: 'Reverted building back to original base map art.',
    plotClearImgBtn: 'Revert',
    uploadFailedToast: 'Image upload failed—check image format and sign-in status.',
    artGenNeedConfigToast: 'Bind an ImageGen model first in DiceFrame Settings or the top-right AI Setup panel.',
    artGenWorkingToast: 'Generating artwork via ImageGen model, please wait…',
    artGenFailedToast: 'AI image generation failed—check your ImageGen provider settings.',
    artGenSuccessToast: 'AI artwork generated and applied!',
    aiGenPortraitBtn: 'AI Portrait',
    aiGenSprite21Btn: 'AI Walk Anim',
    artExtraPromptLabel: 'Appearance / Outfit Extra Notes (Optional for AI Art)',
    artExtraPromptPlaceholder: 'e.g. silver ponytail, emerald hooded cloak, satchel, holding lantern…',
    aiGenMapBtn: 'AI 2K Map',
    aiGenPropBtn: 'AI Transparent Prop',
    aiGenBuildingBtn: 'AI Building',
    tokenModeLabel: 'Use Portrait Token Piece (walk immediately with any single portrait)',
    tokenModeHint: 'Upload any single portrait to walk immediately as a brass-framed RPG token.',
    advancedSpriteToggle: 'Advanced: Custom Walk Animation (Optional)',
    copySpritePromptBtn: 'Copy AI Prompt',
    copySpritePromptToast: 'Copied standard 21-frame prompt for Seedream / Gemini / ChatGPT!',
    wizardTabForgeOptional: '5. Map Forge (Optional)',
    wizardForgeOptionalBanner: 'Optional step: skip straight into the town anytime, or pre-detect roads, label indoor rooms & place props before launch.',
}
