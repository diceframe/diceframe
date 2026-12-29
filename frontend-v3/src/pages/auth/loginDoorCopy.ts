import ptBRLocale from '@/i18n/locales/pt-BR.json'

export interface LoginDoorScene {
  id: string
  index: string
  tag: string
  title: string
  description: string
  image: string
  focusPosition: string
}

export interface LoginDoorCopy {
  eyebrow: string
  welcomeTitle: string
  customTag: string
  customTitle: string
  customDescription: string
  scenes: LoginDoorScene[]
}

const zhCN: LoginDoorCopy = {
  eyebrow: '今晚推开哪一扇门',
  welcomeTitle: '欢迎回到游戏桌',
  customTag: '自定义背景',
  customTitle: '属于你的冒险序幕',
  customDescription: '你已在外观设置中自定义了登录画卷。随时可回到设置更换，或点选下方切换内置世界。',
  scenes: [
    {
      id: 'citadel',
      index: '01',
      tag: '雪山王城',
      title: '群峰之上，灯火长明',
      description: '推开石桥尽头的拱门。规则、记忆与角色命运在同一张桌上自然生长。',
      image: '/v2-assets/ui/campaign-mountain-city.jpg',
      focusPosition: 'center center',
    },
    {
      id: 'harbor',
      index: '02',
      tag: '雾港诡秘',
      title: '潮声与孤灯之后',
      description: '旧码头的雾气尚未散去。每一次掷骰与追问，都在揭开深藏的真相。',
      image: '/v2-assets/ui/rules/rule-freeform-coc-harbor.webp',
      focusPosition: '38% center',
    },
    {
      id: 'mountains',
      index: '03',
      tag: '烟雨江湖',
      title: '云深绝壁，剑影听风',
      description: '踏过青苔石阶，山阁孤灯正待来客。恩怨、秘辛与抉择皆由你亲手落笔。',
      image: '/v2-assets/ui/rules/rule-freeform-wuxia-mountains.webp',
      focusPosition: '32% center',
    },
    {
      id: 'skyline',
      index: '04',
      tag: '霓虹天穹',
      title: '雨夜天台，信号将启',
      description: '霓虹映过湿冷的钢骨与云层。集结小队，潜入高墙背后的暗流与传奇。',
      image: '/v2-assets/ui/rules/rule-freeform-cyberpunk-rooftops.webp',
      focusPosition: '36% center',
    },
  ],
}

const en: LoginDoorCopy = {
  eyebrow: 'CHOOSE YOUR THRESHOLD TONIGHT',
  welcomeTitle: 'Welcome back to the table',
  customTag: 'Custom Art',
  customTitle: 'Your Table, Your Overture',
  customDescription: 'Showing your custom login backdrop from Appearance settings. Change it anytime or preview built-in scenes.',
  scenes: [
    {
      id: 'citadel',
      index: '01',
      tag: 'High Citadel',
      title: 'Where Lanterns Guard the Peaks',
      description: 'Step across the stone bridge. Rules, living memory, and character arcs unfold at one table.',
      image: '/v2-assets/ui/campaign-mountain-city.jpg',
      focusPosition: 'center center',
    },
    {
      id: 'harbor',
      index: '02',
      tag: 'Misty Harbor',
      title: 'Beyond the Fog and Pier Lamp',
      description: 'The tide holds quiet secrets. Every roll and question pulls another thread into the light.',
      image: '/v2-assets/ui/rules/rule-freeform-coc-harbor.webp',
      focusPosition: '38% center',
    },
    {
      id: 'mountains',
      index: '03',
      tag: 'Cloud Peaks',
      title: 'Pavilion Above the Mist',
      description: 'Climb the rain-slick steps to a cliffside lantern. Oaths, rivalries, and legends await.',
      image: '/v2-assets/ui/rules/rule-freeform-wuxia-mountains.webp',
      focusPosition: '32% center',
    },
    {
      id: 'skyline',
      index: '04',
      tag: 'Neon Skyline',
      title: 'Rain Over the Upper Spires',
      description: 'Signals shimmer across wet steel and low clouds. Gather your crew and claim the night.',
      image: '/v2-assets/ui/rules/rule-freeform-cyberpunk-rooftops.webp',
      focusPosition: '36% center',
    },
  ],
}

const ja: LoginDoorCopy = {
  eyebrow: '今夜、どの扉を開くか',
  welcomeTitle: 'テーブルへようこそ',
  customTag: 'カスタム背景',
  customTitle: 'あなただけの冒険の幕開け',
  customDescription: '外観設定で選んだログイン背景を表示しています。設定からいつでも差し替えできます。',
  scenes: [
    {
      id: 'citadel',
      index: '01',
      tag: '雪峰の王都',
      title: '連峰の上に灯る物語',
      description: '石橋の先の門をくぐれば、記憶とルール、仲間の軌跡がひとつの卓で息づきます。',
      image: '/v2-assets/ui/campaign-mountain-city.jpg',
      focusPosition: 'center center',
    },
    {
      id: 'harbor',
      index: '02',
      tag: '霧の港町',
      title: '潮騒と孤灯の向こう側',
      description: '古い桟橋に立ち込める霧。一度のダイスと問いかけが、隠された真実を手繰り寄せます。',
      image: '/v2-assets/ui/rules/rule-freeform-coc-harbor.webp',
      focusPosition: '38% center',
    },
    {
      id: 'mountains',
      index: '03',
      tag: '雲海の楼閣',
      title: '絶壁の灯、風を聴く',
      description: '苔むす石段を登った先で、誓いと宿命の新たな一幕が静かに幕を開けます。',
      image: '/v2-assets/ui/rules/rule-freeform-wuxia-mountains.webp',
      focusPosition: '32% center',
    },
    {
      id: 'skyline',
      index: '04',
      tag: 'ネオンの摩天楼',
      title: '雨夜の屋上、信号が灯る',
      description: '濡れた鉄骨と雲海を照らす光。仲間を集め、高層都市の深層へ踏み出しましょう。',
      image: '/v2-assets/ui/rules/rule-freeform-cyberpunk-rooftops.webp',
      focusPosition: '36% center',
    },
  ],
}

const de: LoginDoorCopy = {
  eyebrow: 'WELCHE TÜR ÖFFNEST DU HEUTE NACHT',
  welcomeTitle: 'Willkommen zurück am Tisch',
  customTag: 'Eigenes Bild',
  customTitle: 'Dein eigener Auftakt',
  customDescription: 'Zeigt deinen eigenen Login-Hintergrund aus den Darstellungseinstellungen.',
  scenes: [
    {
      id: 'citadel',
      index: '01',
      tag: 'Bergzitadelle',
      title: 'Wo Laternen die Gipfel hüten',
      description: 'Tritt über die Steinbrücke. Regeln, Erinnerung und Schicksale verschmelzen an einem Tisch.',
      image: '/v2-assets/ui/campaign-mountain-city.jpg',
      focusPosition: 'center center',
    },
    {
      id: 'harbor',
      index: '02',
      tag: 'Nebelhafen',
      title: 'Hinter Flut und Hafenlaterne',
      description: 'Dichter Nebel liegt über den alten Kais. Jeder Wurf bringt verborgene Spuren ans Licht.',
      image: '/v2-assets/ui/rules/rule-freeform-coc-harbor.webp',
      focusPosition: '38% center',
    },
    {
      id: 'mountains',
      index: '03',
      tag: 'Wolkengipfel',
      title: 'Pavillon über dem Nebelmeer',
      description: 'Steige die nassen Steinstufen hinauf. Schwüre, Geheimnisse und Legenden warten auf dich.',
      image: '/v2-assets/ui/rules/rule-freeform-wuxia-mountains.webp',
      focusPosition: '32% center',
    },
    {
      id: 'skyline',
      index: '04',
      tag: 'Neonskyline',
      title: 'Regen über den Türmen',
      description: 'Signale spiegeln sich auf nassem Stahl. Sammle deine Crew und erobere die Nacht.',
      image: '/v2-assets/ui/rules/rule-freeform-cyberpunk-rooftops.webp',
      focusPosition: '36% center',
    },
  ],
}

const ru: LoginDoorCopy = {
  eyebrow: 'КАКУЮ ДВЕРЬ ОТКРОЕТЕ СЕГОДНЯ',
  welcomeTitle: 'С возвращением за стол',
  customTag: 'Свой фон',
  customTitle: 'Ваша собственная увертюра',
  customDescription: 'Отображается пользовательский фон из настроек оформления. Его можно сменить в любой момент.',
  scenes: [
    {
      id: 'citadel',
      index: '01',
      tag: 'Горная цитадель',
      title: 'Огни над снежными вершинами',
      description: 'Переступите каменный мост: правила, память мира и судьбы героев оживают за одним столом.',
      image: '/v2-assets/ui/campaign-mountain-city.jpg',
      focusPosition: 'center center',
    },
    {
      id: 'harbor',
      index: '02',
      tag: 'Туманная гавань',
      title: 'За шумом прибоя и фонарём',
      description: 'Над старыми причалами сгущается туман. Каждый бросок приближает к скрытой истине.',
      image: '/v2-assets/ui/rules/rule-freeform-coc-harbor.webp',
      focusPosition: '38% center',
    },
    {
      id: 'mountains',
      index: '03',
      tag: 'Облачные пики',
      title: 'Павильон над морем тумана',
      description: 'Поднимитесь по мокрым ступеням к огням на утёсе — впереди клятвы, тайны и легенды.',
      image: '/v2-assets/ui/rules/rule-freeform-wuxia-mountains.webp',
      focusPosition: '32% center',
    },
    {
      id: 'skyline',
      index: '04',
      tag: 'Неоновый горизонт',
      title: 'Дождь над высотными башнями',
      description: 'Неон отражается в мокрой стали. Соберите отряд и шагните в ночной мегаполис.',
      image: '/v2-assets/ui/rules/rule-freeform-cyberpunk-rooftops.webp',
      focusPosition: '36% center',
    },
  ],
}

const COPY: Record<string, LoginDoorCopy> = { 'zh-CN': zhCN, en, ja, de, ru }

export function loginDoorCopy(locale: string): LoginDoorCopy {
  if (locale === 'pt-BR') return ptBRLocale.loginDoor
  return COPY[locale] || en
}

export const LOGIN_DOOR_FALLBACK_IMAGE = '/v2-assets/ui/campaign-mountain-city.jpg'
