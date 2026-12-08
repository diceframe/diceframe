import type { Locale } from '@/i18n'

/**
 * Per-page "what you can do here" guides.
 *
 * These are deliberately short: three items, one line each, describing the
 * controls a first-time user needs on that page. The tour explains the shell
 * once; these guides explain each workspace in place.
 */
export type PageGuideId =
  | 'characters'
  | 'library'
  | 'creator'
  | 'worlds'
  | 'adventures'
  | 'modules'
  | 'lorebook'
  | 'rules'
  | 'memory'
  | 'logs'
  | 'plugins'
  | 'settings'
  | 'create'

export interface PageGuideItem {
  /** Short label for the control or area. */
  title: string
  /** One sentence on what it is for. */
  text: string
}

export interface PageGuideCopy {
  /** Accessible label and the help panel's title. */
  label: string
  /** Search across every page's guide. */
  searchPlaceholder: string
  /** Shown when the search matches nothing. */
  noMatches: string
  pages: Record<PageGuideId, readonly PageGuideItem[]>
}

const zhCN: PageGuideCopy = {
  label: '本页帮助',
  searchPlaceholder: '搜索全部页面的操作…',
  noMatches: '没有匹配的说明',
  pages: {
    characters: [
      { title: '卡库', text: '跨存档的角色卡，可新建，或用「导入角色卡」「导入酒馆卡」导入。' },
      { title: '当前存档', text: '本局角色与 NPC，可改卡、升级、存入卡库。' },
      { title: '修改申请', text: '玩家提交的改卡会先在这里等待主持人批准。' },
    ],
    library: [
      { title: '筛选', text: '按类型、语言、规则与来源收窄内容。' },
      { title: '直接开局', text: '世界与冒险卡片都能一键带入创建流程。' },
      { title: '管理入口', text: '内容包、世界资料与创作工坊都在页面上方。' },
    ],
    creator: [
      { title: '一句话起草', text: '在顶部写下想法，再选冒险、规则、玩法或工具。' },
      { title: '我的作品', text: '继续已创建的草稿，也可以打包导出。' },
      { title: '进阶工具', text: '文本整理与内容包导出收在页面底部。' },
    ],
    worlds: [
      { title: '用于新游戏', text: '把世界带入创建流程，直接开一局。' },
      { title: '编辑世界资料', text: '维护设定条目，玩家与 GM 都会读到。' },
      { title: '克隆世界', text: '内置世界可以先克隆，再自由修改。' },
    ],
    adventures: [
      { title: '新建与导入', text: '手动新建、导入 .dfadventure，或让 AI 先出草稿。' },
      { title: '结构化编辑', text: '打开冒险包编辑章节、步骤与遭遇。' },
      { title: '剧本与文本', text: '剧本导入、文本整理在「更多操作」里。' },
    ],
    modules: [
      { title: '在线市场', text: '搜索并安装内容包，之后可以一键更新。' },
      { title: '我的内容包', text: '查看已装内容包与运行时依赖。' },
      { title: '本地导入', text: '.dfplugin 包与百科数据都从这里导入。' },
    ],
    lorebook: [
      { title: '选择世界与书', text: '顶部切换世界、资料书和语言。' },
      { title: '维护条目', text: '新建、编辑条目，也可以批量整理。' },
      { title: '使用范围', text: '绑定到世界或存档，决定 GM 什么时候读到。' },
    ],
    rules: [
      { title: '规则编辑', text: '属性、骰制、生命与战斗模板都在这里。' },
      { title: '玩法模式', text: '查看玩法模式的接线状态，没接好会保持停用。' },
      { title: '用于新游戏', text: '保存后到创建页选择这套规则。' },
    ],
    memory: [
      { title: '先选存档', text: '长期记忆按存档隔离，先在总览选一局。' },
      { title: '检索', text: '按实体或关键词搜索 GM 记住的内容。' },
      { title: '纠正与遗忘', text: '改错或删掉不该记住的条目。' },
    ],
    logs: [
      { title: '对话日志', text: '按回合回看玩家行动与 GM 叙述。' },
      { title: '处理日志', text: '查看每轮的系统调用与判定细节。' },
      { title: '导出', text: '把整局日志导出成文件留存。' },
    ],
    plugins: [
      { title: '已安装', text: '启用、停用并配置已装插件。' },
      { title: '市场', text: '浏览并安装新的插件与内容包。' },
      { title: '更多页签', text: '内容、主题、工具、界面与镜像来源。' },
    ],
    settings: [
      { title: '模型接口', text: '「AI 服务商 → 添加服务商」填名称、接口地址（多以 /v1 结尾）、接口格式和 API Key，用「选择模型」挑出要用的模型后保存。' },
      { title: '模型配置', text: '「主模型」选服务商和对话模型，点「保存模型配置」就能开局；想确认能通，到模型接口页的服务商下方点「测试连接」。' },
      { title: '其它能力', text: '备用模型、向量、语音、生图都可以稍后再配，不影响第一局。' },
    ],
    create: [
      { title: '四个步骤', text: '世界 → 游戏设置 → 角色 → 确认，左侧可回看。' },
      { title: '两种玩法', text: '自由冒险由 GM 推进；模组冒险按预设场景走。' },
      { title: '先准备模型', text: '没配好时先到「模型接口」加服务商，再到「模型配置」选主模型；总览页的「新手配置」清单会跟踪进度。' },
    ],
  },
}

const en: PageGuideCopy = {
  label: 'Page help',
  searchPlaceholder: 'Search every page’s actions…',
  noMatches: 'No matching help',
  pages: {
    characters: [
      { title: 'Card library', text: 'Character cards shared across saves; create new ones, or use “Import Character Card” and “Import Tavern Card”.' },
      { title: 'Current save', text: 'This game’s characters and NPCs; edit, level up or save them back to the library.' },
      { title: 'Change requests', text: 'Sheet edits submitted by players wait here for the host to approve.' },
    ],
    library: [
      { title: 'Filters', text: 'Narrow content by type, language, ruleset and source.' },
      { title: 'Start directly', text: 'World and adventure cards open the create flow with their context filled in.' },
      { title: 'Management', text: 'Content packs, world lore and the creator studio all start from the top of this page.' },
    ],
    creator: [
      { title: 'Draft in a sentence', text: 'Describe an idea at the top, then pick adventure, ruleset, gameplay or tools.' },
      { title: 'My works', text: 'Continue a draft you already started, or package it for export.' },
      { title: 'Advanced tools', text: 'Text review and content-pack export live at the bottom of the page.' },
    ],
    worlds: [
      { title: 'Use in a new game', text: 'Send a world into the create flow and start playing with it.' },
      { title: 'Edit world lore', text: 'Maintain the setting entries that both players and the GM will read.' },
      { title: 'Clone a world', text: 'Built-in worlds can be cloned first, then changed freely.' },
    ],
    adventures: [
      { title: 'Create and import', text: 'Build one by hand, import a .dfadventure, or let AI draft it first.' },
      { title: 'Structured editor', text: 'Open a package to edit chapters, steps and encounters.' },
      { title: 'Scripts and text', text: 'Script import and text review are under “More actions”.' },
    ],
    modules: [
      { title: 'Online marketplace', text: 'Search and install content packs; update them all in one click later.' },
      { title: 'My packs', text: 'See installed packs and the runtime versions they require.' },
      { title: 'Local import', text: 'Import .dfplugin packages and compendium data from here.' },
    ],
    lorebook: [
      { title: 'Pick world and book', text: 'Switch world, lorebook and language at the top.' },
      { title: 'Edit entries', text: 'Create and edit entries, or tidy them in bulk.' },
      { title: 'Usage scope', text: 'Bind a book to a world or save to decide when the GM reads it.' },
    ],
    rules: [
      { title: 'Ruleset editor', text: 'Attributes, dice, health and combat templates are all here.' },
      { title: 'Gameplay modes', text: 'Check whether a gameplay mode is wired up; unwired ones stay disabled.' },
      { title: 'Use in a new game', text: 'After saving, pick this ruleset on the create page.' },
    ],
    memory: [
      { title: 'Choose a save first', text: 'Long-term memory is per save; pick one on the overview page first.' },
      { title: 'Search', text: 'Look up what the GM remembers by entity or keyword.' },
      { title: 'Correct and forget', text: 'Fix wrong entries or delete something that should be forgotten.' },
    ],
    logs: [
      { title: 'Dialogue log', text: 'Read player actions and GM narration by round.' },
      { title: 'Processing log', text: 'Inspect system calls and check details for each round.' },
      { title: 'Export', text: 'Download the whole log as a file to keep.' },
    ],
    plugins: [
      { title: 'Installed', text: 'Enable, disable and configure installed plugins.' },
      { title: 'Marketplace', text: 'Browse and install new plugins and content packs.' },
      { title: 'More tabs', text: 'Content, themes, tools, UI and mirror sources.' },
    ],
    settings: [
      { title: 'Model API', text: '“AI Providers → Add Provider”: name it, paste the base URL (usually ending in /v1), pick the API format, enter the key, then use “Select models” to pick the models you want and save.' },
      { title: 'Model Routing', text: 'Under “Main model”, pick the provider and a chat model and click “Save routing”; you can then start a game. “Test Connection” sits below the provider on the Model API page.' },
      { title: 'Everything else', text: 'Fallback, embedding, speech and image models can wait; they do not block the first game.' },
    ],
    create: [
      { title: 'Four steps', text: 'World → Game setup → Characters → Confirm; the rail on the left lets you go back.' },
      { title: 'Two play modes', text: 'Free adventure lets the GM drive; adventure modules follow prepared scenes.' },
      { title: 'Models first', text: 'If it is not ready, add a provider under “Model API”, then pick the main model under “Model Routing”; the setup checklist on Overview tracks progress.' },
    ],
  },
}

const ja: PageGuideCopy = {
  label: 'このページのヘルプ',
  searchPlaceholder: '全ページの操作を検索…',
  noMatches: '一致する説明はありません',
  pages: {
    characters: [
      { title: 'カードライブラリ', text: 'セーブをまたいで使えるキャラクターカード。新規作成や「キャラクターカードをインポート」「タバーンカードをインポート」で取り込めます。' },
      { title: '現在のセーブ', text: 'このゲームのキャラクターと NPC。編集・レベルアップ・ライブラリへの保存ができます。' },
      { title: '変更申請', text: 'プレイヤーが提出したシート変更は、ここでホストの承認を待ちます。' },
    ],
    library: [
      { title: '絞り込み', text: '種類・言語・ルール・提供元でコンテンツを絞り込みます。' },
      { title: 'そのまま開始', text: '世界や冒険のカードから、設定を引き継いで作成画面へ進めます。' },
      { title: '管理', text: 'コンテンツパック、世界設定、創作スタジオはページ上部から開けます。' },
    ],
    creator: [
      { title: 'ひとことで下書き', text: '上部にアイデアを書き、冒険・ルール・遊び方・ツールを選びます。' },
      { title: 'マイ作品', text: '作成済みの下書きを続けるか、パッケージとして書き出します。' },
      { title: '高度なツール', text: 'テキスト整理とパッケージ書き出しはページ下部にあります。' },
    ],
    worlds: [
      { title: '新規ゲームで使う', text: '世界をそのまま作成画面へ渡して遊び始めます。' },
      { title: '世界設定の編集', text: 'プレイヤーと GM が読む設定項目を整えます。' },
      { title: '世界の複製', text: '内蔵の世界は複製してから自由に変更できます。' },
    ],
    adventures: [
      { title: '作成と取り込み', text: '手動で作成、.dfadventure の取り込み、AI による下書きができます。' },
      { title: '構造エディタ', text: '冒険パッケージを開き、章・ステップ・遭遇を編集します。' },
      { title: '脚本とテキスト', text: '脚本の取り込みとテキスト整理は「More actions」にあります。' },
    ],
    modules: [
      { title: 'オンラインマーケット', text: 'コンテンツパックを検索して導入し、まとめて更新できます。' },
      { title: 'マイパック', text: '導入済みパックと必要なランタイムを確認します。' },
      { title: 'ローカル取り込み', text: '.dfplugin と百科データはここから取り込みます。' },
    ],
    lorebook: [
      { title: '世界とブックを選ぶ', text: '上部で世界・ロアブック・言語を切り替えます。' },
      { title: '項目の管理', text: '項目の作成・編集、まとめての整理ができます。' },
      { title: '利用範囲', text: '世界やセーブに紐づけて、GM が読むタイミングを決めます。' },
    ],
    rules: [
      { title: 'ルール編集', text: '能力値・ダイス・体力・戦闘テンプレートをここで設定します。' },
      { title: '遊び方モード', text: '接続状態を確認できます。未接続のものは無効のままです。' },
      { title: '新規ゲームで使う', text: '保存後、作成画面でこのルールを選びます。' },
    ],
    memory: [
      { title: '先にセーブを選ぶ', text: '長期記憶はセーブごとに分かれます。まず「概要」でゲームを選びます。' },
      { title: '検索', text: 'GM が覚えている内容を実体名やキーワードで探します。' },
      { title: '訂正と削除', text: '誤った項目を直すか、忘れるべき項目を削除します。' },
    ],
    logs: [
      { title: '会話ログ', text: 'ラウンドごとにプレイヤーの行動と GM の描写を読み返します。' },
      { title: '処理ログ', text: '各ラウンドのシステム呼び出しと判定の詳細を確認します。' },
      { title: '書き出し', text: 'ログ全体をファイルとして保存します。' },
    ],
    plugins: [
      { title: 'インストール済み', text: '導入済みプラグインの有効化・無効化・設定を行います。' },
      { title: 'マーケット', text: '新しいプラグインやコンテンツパックを探して導入します。' },
      { title: 'その他のタブ', text: 'コンテンツ・テーマ・ツール・UI・ミラー元。' },
    ],
    settings: [
      { title: 'モデルインターフェース', text: '「AI プロバイダー → プロバイダーを追加」で名前・接続先（多くは /v1 で終わる）・形式・API キーを入れ、「モデルを選択」で使うモデルを選んで保存します。' },
      { title: 'モデル割り当て', text: '「メインモデル」でプロバイダーと対話モデルを選び、「割り当てを保存」。保存すればゲームを始められます。「接続テスト」はモデルインターフェースのプロバイダーの下にあります。' },
      { title: 'その他', text: '予備モデル・ベクトル・音声・画像は後回しで構いません。最初のゲームを妨げません。' },
    ],
    create: [
      { title: '4 ステップ', text: '世界 → ゲーム設定 → キャラクター → 確認。左の一覧から戻れます。' },
      { title: '2 つの遊び方', text: '自由な冒険は GM が進行し、モジュール冒険は用意された場面に沿います。' },
      { title: 'モデルの準備', text: '未設定なら「モデルインターフェース」でプロバイダーを追加し、「モデル割り当て」でメインモデルを選択。概要の「初期設定」で進捗を確認できます。' },
    ],
  },
}

const de: PageGuideCopy = {
  label: 'Hilfe zu dieser Seite',
  searchPlaceholder: 'Aktionen aller Seiten durchsuchen…',
  noMatches: 'Keine passende Hilfe',
  pages: {
    characters: [
      { title: 'Kartenbibliothek', text: 'Charakterkarten über Spielstände hinweg; neu erstellen oder mit „Charakterkarte importieren“ und „Tavern-Karte importieren“ einbinden.' },
      { title: 'Aktueller Spielstand', text: 'Figuren und NSCs dieses Spiels; bearbeiten, aufsteigen oder in die Bibliothek speichern.' },
      { title: 'Änderungsanträge', text: 'Von Spielern eingereichte Bogenänderungen warten hier auf die Freigabe der Spielleitung.' },
    ],
    library: [
      { title: 'Filter', text: 'Inhalte nach Art, Sprache, Regelsystem und Herkunft eingrenzen.' },
      { title: 'Direkt starten', text: 'Welt- und Abenteuerkarten öffnen die Erstellung mit passendem Kontext.' },
      { title: 'Verwaltung', text: 'Inhaltspakete, Weltwissen und das Kreativstudio starten oben auf dieser Seite.' },
    ],
    creator: [
      { title: 'In einem Satz entwerfen', text: 'Beschreibe oben eine Idee und wähle Abenteuer, Regeln, Spielweise oder Werkzeuge.' },
      { title: 'Meine Werke', text: 'Setze einen Entwurf fort oder packe ihn für den Export.' },
      { title: 'Erweiterte Werkzeuge', text: 'Textprüfung und Paketexport findest du unten auf der Seite.' },
    ],
    worlds: [
      { title: 'In neuem Spiel nutzen', text: 'Schicke eine Welt in die Erstellung und spiele direkt damit.' },
      { title: 'Weltwissen bearbeiten', text: 'Pflege die Einträge, die Spieler und Spielleitung lesen.' },
      { title: 'Welt klonen', text: 'Mitgelieferte Welten lassen sich zuerst klonen und dann frei ändern.' },
    ],
    adventures: [
      { title: 'Erstellen und importieren', text: 'Von Hand bauen, .dfadventure importieren oder zuerst von der KI entwerfen lassen.' },
      { title: 'Struktureditor', text: 'Öffne ein Paket und bearbeite Kapitel, Schritte und Begegnungen.' },
      { title: 'Skripte und Text', text: 'Skriptimport und Textprüfung liegen unter „More actions“.' },
    ],
    modules: [
      { title: 'Online-Markt', text: 'Inhaltspakete suchen und installieren, später alle auf einmal aktualisieren.' },
      { title: 'Meine Pakete', text: 'Installierte Pakete und die benötigten Laufzeitversionen ansehen.' },
      { title: 'Lokaler Import', text: '.dfplugin-Pakete und Kompendiumsdaten hier importieren.' },
    ],
    lorebook: [
      { title: 'Welt und Buch wählen', text: 'Welt, Lorebook und Sprache oben umschalten.' },
      { title: 'Einträge pflegen', text: 'Einträge anlegen, bearbeiten oder gesammelt aufräumen.' },
      { title: 'Verwendung', text: 'Ein Buch an Welt oder Spielstand binden und so bestimmen, wann die Spielleitung es liest.' },
    ],
    rules: [
      { title: 'Regeleditor', text: 'Attribute, Würfel, Gesundheit und Kampfvorlagen stehen hier.' },
      { title: 'Spielweisen', text: 'Prüfe, ob eine Spielweise angebunden ist; nicht angebundene bleiben deaktiviert.' },
      { title: 'In neuem Spiel nutzen', text: 'Nach dem Speichern dieses Regelsystem auf der Erstellungsseite wählen.' },
    ],
    memory: [
      { title: 'Zuerst Spielstand wählen', text: 'Langzeitgedächtnis gilt pro Spielstand; wähle zuerst eines in der Übersicht.' },
      { title: 'Suchen', text: 'Finde, was die Spielleitung erinnert, über Entität oder Stichwort.' },
      { title: 'Korrigieren und vergessen', text: 'Falsche Einträge berichtigen oder Vergessenes löschen.' },
    ],
    logs: [
      { title: 'Dialogprotokoll', text: 'Aktionen der Spieler und Erzählung der Spielleitung rundenweise lesen.' },
      { title: 'Verarbeitungsprotokoll', text: 'Systemaufrufe und Prüfdetails jeder Runde ansehen.' },
      { title: 'Export', text: 'Das ganze Protokoll als Datei herunterladen.' },
    ],
    plugins: [
      { title: 'Installiert', text: 'Installierte Plugins aktivieren, deaktivieren und konfigurieren.' },
      { title: 'Marktplatz', text: 'Neue Plugins und Inhaltspakete ansehen und installieren.' },
      { title: 'Weitere Tabs', text: 'Inhalte, Themen, Werkzeuge, Oberfläche und Spiegelquellen.' },
    ],
    settings: [
      { title: 'Modell-API', text: '„KI-Anbieter → Anbieter hinzufügen“: Name, Basis-URL (meist mit /v1), Format und Schlüssel eintragen, mit „Modelle auswählen“ die gewünschten Modelle wählen, dann speichern.' },
      { title: 'Modell-Routing', text: 'Unter „Hauptmodell“ Anbieter und Chat-Modell wählen und „Routing speichern“; dann kann das Spiel starten. „Verbindung testen“ findest du unter dem Anbieter bei „Modell-API“.' },
      { title: 'Alles Weitere', text: 'Ausweich-, Embedding-, Sprach- und Bildmodelle können warten und blockieren das erste Spiel nicht.' },
    ],
    create: [
      { title: 'Vier Schritte', text: 'Welt → Spieleinstellungen → Figuren → Bestätigen; links kannst du zurückgehen.' },
      { title: 'Zwei Spielweisen', text: 'Freies Abenteuer führt die Spielleitung; Module folgen vorbereiteten Szenen.' },
      { title: 'Modelle zuerst', text: 'Wenn nichts eingerichtet ist: Anbieter unter „Modell-API“ hinzufügen, dann das Hauptmodell unter „Modell-Routing“. Die Checkliste auf der Übersicht zeigt den Fortschritt.' },
    ],
  },
}

const ru: PageGuideCopy = {
  label: 'Помощь по странице',
  searchPlaceholder: 'Поиск действий по всем страницам…',
  noMatches: 'Подходящей справки нет',
  pages: {
    characters: [
      { title: 'Библиотека карт', text: 'Карты персонажей для всех сохранений; создавайте новые или импортируйте через «Импорт карточки персонажа» и «Импортировать карточку Tavern».' },
      { title: 'Текущее сохранение', text: 'Персонажи и NPC этой игры; правка, повышение уровня, сохранение в библиотеку.' },
      { title: 'Заявки на изменение', text: 'Правки листа от игроков ждут здесь одобрения ведущего.' },
    ],
    library: [
      { title: 'Фильтры', text: 'Сужайте контент по типу, языку, правилам и источнику.' },
      { title: 'Сразу в игру', text: 'Карточки миров и приключений открывают создание игры с готовым контекстом.' },
      { title: 'Управление', text: 'Пакеты контента, лор мира и студия создания — в верхней части страницы.' },
    ],
    creator: [
      { title: 'Черновик одной фразой', text: 'Опишите идею сверху и выберите приключение, правила, игровой режим или инструменты.' },
      { title: 'Мои работы', text: 'Продолжите начатый черновик или упакуйте его для экспорта.' },
      { title: 'Дополнительные инструменты', text: 'Работа с текстом и экспорт пакета — внизу страницы.' },
    ],
    worlds: [
      { title: 'В новой игре', text: 'Отправьте мир в создание игры и сразу играйте.' },
      { title: 'Правка лора мира', text: 'Ведите записи, которые читают игроки и ведущий.' },
      { title: 'Клонировать мир', text: 'Встроенный мир можно клонировать и свободно изменить.' },
    ],
    adventures: [
      { title: 'Создание и импорт', text: 'Соберите вручную, импортируйте .dfadventure или сначала получите черновик от ИИ.' },
      { title: 'Структурный редактор', text: 'Откройте пакет и правьте главы, шаги и столкновения.' },
      { title: 'Сценарии и текст', text: 'Импорт сценария и работа с текстом — в меню «More actions».' },
    ],
    modules: [
      { title: 'Онлайн-маркет', text: 'Ищите и устанавливайте пакеты контента, потом обновляйте все сразу.' },
      { title: 'Мои пакеты', text: 'Установленные пакеты и нужные им версии среды.' },
      { title: 'Локальный импорт', text: 'Пакеты .dfplugin и данные компендиума импортируются отсюда.' },
    ],
    lorebook: [
      { title: 'Мир и книга', text: 'Переключайте мир, книгу лора и язык вверху.' },
      { title: 'Записи', text: 'Создавайте и правьте записи, при необходимости массово.' },
      { title: 'Область применения', text: 'Привяжите книгу к миру или сохранению, чтобы выбрать, когда ведущий её читает.' },
    ],
    rules: [
      { title: 'Редактор правил', text: 'Характеристики, кубики, здоровье и шаблоны боя — здесь.' },
      { title: 'Игровые режимы', text: 'Проверьте подключение режима; неподключённые остаются отключёнными.' },
      { title: 'В новой игре', text: 'После сохранения выберите эти правила на странице создания.' },
    ],
    memory: [
      { title: 'Сначала сохранение', text: 'Долгая память ведётся по сохранениям; выберите игру в разделе «Обзор».' },
      { title: 'Поиск', text: 'Ищите то, что помнит ведущий, по сущности или ключевому слову.' },
      { title: 'Исправить и забыть', text: 'Исправьте неверные записи или удалите лишние.' },
    ],
    logs: [
      { title: 'Журнал диалога', text: 'Действия игроков и повествование ведущего по раундам.' },
      { title: 'Журнал обработки', text: 'Системные вызовы и детали проверок каждого раунда.' },
      { title: 'Экспорт', text: 'Скачайте весь журнал файлом.' },
    ],
    plugins: [
      { title: 'Установленные', text: 'Включайте, отключайте и настраивайте плагины.' },
      { title: 'Маркет', text: 'Просматривайте и устанавливайте новые плагины и пакеты.' },
      { title: 'Другие вкладки', text: 'Контент, темы, инструменты, интерфейс и зеркала.' },
    ],
    settings: [
      { title: 'API моделей', text: '«Провайдеры ИИ → Добавить провайдера»: имя, базовый URL (обычно с /v1), формат и ключ; выберите модели через «Выбрать модели» и сохраните.' },
      { title: 'Маршрутизация моделей', text: 'В «Основной модели» выберите провайдера и модель диалога и нажмите «Сохранить маршрутизацию»; после этого можно начинать игру. «Проверить подключение» находится под провайдером в разделе «API моделей».' },
      { title: 'Остальное', text: 'Резервные, векторные, голосовые и графические модели можно настроить позже — они не мешают первой игре.' },
    ],
    create: [
      { title: 'Четыре шага', text: 'Мир → Настройки игры → Персонажи → Подтверждение; слева можно вернуться.' },
      { title: 'Два режима', text: 'Свободное приключение ведёт ведущий; модуль идёт по готовым сценам.' },
      { title: 'Сначала модели', text: 'Если не настроено: добавьте провайдера в разделе «API моделей», затем выберите основную модель в «Маршрутизации моделей». Прогресс виден в списке «Первая настройка» в обзоре.' },
    ],
  },
}

const values: Record<Locale, PageGuideCopy> = {
  'zh-CN': zhCN,
  en,
  ja,
  de,
  ru,
}

export function pageGuideCopy(locale: string): PageGuideCopy {
  return values[(locale in values ? locale : 'en') as Locale]
}
