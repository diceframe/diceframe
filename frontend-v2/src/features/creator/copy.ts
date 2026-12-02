import type { Locale } from '@/i18n'

export type CreatorCardId =
  | 'adventures' | 'worlds' | 'lorebook' | 'rules' | 'modules' | 'textReview'
  | 'exportAdventureModule' | 'exportResourcePack' | 'exportAdventureBundle'

/** resource = content-pack without adventures; adventure = adventure-module. */
export type CreatorPackageExportMode = 'resource' | 'adventure' | 'unified'

export type CreatorCopy = {
  kicker: string
  title: string
  intro: string
  storyGroup: string
  foundationGroup: string
  sourceGroup: string
  toolGroup: string
  packagingGroup: string
  workspaceLauncherTitle: string
  workspaceLauncherHint: string
  workspaceLauncherAction: string
  workspaceModalTitle: string
  projectGroup: string
  projectPlaceholder: string
  projectCreate: string
  projectEmpty: string
  projectFilePlaceholder: string
  projectSave: string
  projectValidate: string
  projectPreview: string
  projectSubmission: string
  projectBuild: string
  projectValidated: string
  projectInvalid: string
  projectBuilt: string
  projectDelete: string
  projectDeleteConfirm: string
  projectDeleted: string
  cards: Record<CreatorCardId, { title: string; description: string; action: string }>
}

const values: Record<Locale, CreatorCopy> = {
  'zh-CN': {
    kicker: '创作工具', title: '创作工坊', intro: '先制作内容资产，再用工程工作区保存源文件；最后导出可安装的内容包。',
    storyGroup: '故事创作', foundationGroup: '世界与规则', sourceGroup: '内容资产', toolGroup: '文本工具', packagingGroup: '分享与安装',
    workspaceLauncherTitle: '工程工作区（源文件）', workspaceLauncherHint: '只有要编辑源文件、运行预检或构建 .dfplugin 时才需要打开。日常制作内容请从下面的创作入口开始。', workspaceLauncherAction: '打开工程工作区', workspaceModalTitle: '工程工作区（源文件）',
    projectGroup: '工程工作区（源文件）', projectPlaceholder: '新工程名称', projectCreate: '创建工程', projectEmpty: '还没有工程；创建一个后可持续保存源码、revision、预检和构建记录。',
    projectFilePlaceholder: '文件路径或内容', projectSave: '保存 revision', projectValidate: '预检', projectPreview: '预览', projectSubmission: '准备投稿回执', projectBuild: '构建 .dfplugin', projectValidated: '预检通过', projectInvalid: '预检未通过', projectBuilt: '构建完成，已下载。', projectDelete: '删除工程', projectDeleteConfirm: '确定删除这个工程吗？', projectDeleted: '工程已删除。',
    cards: {
      adventures: { title: '冒险资产', description: '新建、导入、复制并编辑冒险内容；审核后发布或直接开局。', action: '打开冒险创作' },
      worlds: { title: '世界制作', description: '管理世界、世界资料和与冒险开局相关的世界选择。', action: '打开世界' },
      lorebook: { title: '资料册', description: '编辑世界资料册、条目、绑定范围并导入已有资料。', action: '打开资料册' },
      rules: { title: '规则编辑', description: '查看和维护可用规则配置，保持规则结算由规则系统负责。', action: '打开规则' },
      modules: { title: '已安装内容包', description: '安装、导入、更新可安装内容包，并查看包资源和来源身份。', action: '管理内容包' },
      textReview: { title: '文本整理与分配', description: '按标题拆分普通文本，逐段选择保存到世界、资料册、角色模板或冒险。', action: '打开文本工具' },
      exportAdventureModule: { title: '导出内容包', description: '在一个向导里组合冒险和配套内容，生成一个可安装、可分享的 .dfplugin。', action: '导出内容包' },
      exportResourcePack: { title: '导出资源内容包', description: '只打包世界、规则、资料册和角色卡这类可复用资源，不含冒险，适合给别人当素材。', action: '导出资源内容包' },
      exportAdventureBundle: { title: '导出单个冒险包', description: '在冒险列表里把单个冒险导出为 .dfadventure.zip，用于备份、编辑或跨实例传输；它不是商店安装包。', action: '前往冒险列表' },
    },
  },
  en: {
    kicker: 'CREATION TOOLS', title: 'Creator workshop', intro: 'Make content assets, keep source files in a project workspace, and export installable content packages.',
    storyGroup: 'Story creation', foundationGroup: 'Worlds and rules', sourceGroup: 'Content assets', toolGroup: 'Text tools', packagingGroup: 'Share and install',
    workspaceLauncherTitle: 'Project workspace (source)', workspaceLauncherHint: 'Open this only when you need to edit source files, validate a project, or build a .dfplugin. Start everyday content work from the creation tools below.', workspaceLauncherAction: 'Open project workspace', workspaceModalTitle: 'Project workspace (source)',
    projectGroup: 'Project workspace (source)', projectPlaceholder: 'New project name', projectCreate: 'Create project', projectEmpty: 'No projects yet. Create one to keep source files, revisions, validation, and build receipts together.',
    projectFilePlaceholder: 'File path or content', projectSave: 'Save revision', projectValidate: 'Validate', projectPreview: 'Preview', projectSubmission: 'Prepare submission receipt', projectBuild: 'Build .dfplugin', projectValidated: 'Validation passed', projectInvalid: 'Validation failed', projectBuilt: 'Build complete and downloaded.', projectDelete: 'Delete project', projectDeleteConfirm: 'Delete this project?', projectDeleted: 'Project deleted.',
    cards: {
      adventures: { title: 'My adventure editor', description: 'Create, import, copy, edit, review, publish, export, or start an adventure package.', action: 'Open adventure creation' },
      worlds: { title: 'World building', description: 'Manage worlds, world knowledge, and the world context used when an adventure starts.', action: 'Open worlds' },
      lorebook: { title: 'Lorebooks', description: 'Edit lorebooks and entries, manage bindings, and import existing reference material.', action: 'Open lorebooks' },
      rules: { title: 'Rules editor', description: 'View and maintain available rules configurations while the rules runtime owns resolution.', action: 'Open rules' },
      modules: { title: 'Content packages', description: 'Install, import, and update content packages, then inspect their resources and source identity.', action: 'Manage content packages' },
      textReview: { title: 'Distribute text', description: 'Split ordinary text by headings and choose whether each fragment becomes a world, lorebook, character template, or adventure.', action: 'Open text tool' },
      exportAdventureModule: { title: 'Export a content package', description: 'Combine adventures and supporting assets in one guided export to create an installable and shareable .dfplugin.', action: 'Export content package' },
      exportResourcePack: { title: 'Export a resource content package', description: 'Bundle reusable worlds, rulesets, lorebooks, and character cards without adventures, for others to build on.', action: 'Export resource package' },
      exportAdventureBundle: { title: 'Export a single adventure', description: 'Export one adventure as a .dfadventure.zip from the adventure list for backup, editing, or moving between instances. It is not a store package.', action: 'Go to adventures' },
    },
  },
  ja: {
    kicker: '作成ツール', title: 'クリエイターワークショップ', intro: '既存のツールから、冒険、世界、ロアブック、ルール、コンテンツソースを作成します。',
    storyGroup: 'ストーリー作成', foundationGroup: '世界とルール', sourceGroup: 'コンテンツソース', toolGroup: 'テキストツール', packagingGroup: 'パッケージと共有',
    workspaceLauncherTitle: 'プロジェクト（ソース）', workspaceLauncherHint: 'ソースファイルの編集、検証、.dfplugin のビルドが必要なときだけ開きます。普段の作成は下の作成ツールから始めてください。', workspaceLauncherAction: 'プロジェクトを開く', workspaceModalTitle: 'プロジェクト（ソース）',
    projectGroup: 'プロジェクト', projectPlaceholder: '新しいプロジェクト名', projectCreate: '作成', projectEmpty: 'プロジェクトはまだありません。',
    projectFilePlaceholder: 'ファイルパスまたは内容', projectSave: 'Revision を保存', projectValidate: '検証', projectPreview: 'プレビュー', projectSubmission: '投稿用レシートを準備', projectBuild: '.dfplugin をビルド', projectValidated: '検証成功', projectInvalid: '検証失敗', projectBuilt: 'ビルドしてダウンロードしました。', projectDelete: 'プロジェクトを削除', projectDeleteConfirm: 'このプロジェクトを削除しますか？', projectDeleted: 'プロジェクトを削除しました。',
    cards: {
      adventures: { title: '冒険エディター', description: '冒険パッケージを新規作成、インポート、コピー、編集、レビュー、公開、開始できます。', action: '冒険作成を開く' },
      worlds: { title: '世界の作成', description: '世界と設定資料を管理し、冒険開始時の世界を選択します。', action: '世界を開く' },
      lorebook: { title: 'ロアブック', description: 'ロアブックと項目、バインド範囲を編集し、資料をインポートします。', action: 'ロアブックを開く' },
      rules: { title: 'ルールエディター', description: '利用可能なルール設定を管理します。判定はルールランタイムが担当します。', action: 'ルールを開く' },
      modules: { title: 'コンテンツソース', description: 'コンテンツパッケージをインストール、インポート、更新し、リソースとソース識別子を確認します。', action: 'ソースを管理' },
      textReview: { title: 'テキストを分配', description: '通常のテキストを見出しで分割し、世界、ロアブック、キャラクターテンプレート、冒険へ保存します。', action: 'テキストツールを開く' },
      exportAdventureModule: { title: '統合拡張パッケージ', description: '冒険、世界、ルール、ロアブック、キャラクター、メディアを 1 つのガイドでまとめ、共有・インストールできる .dfplugin を作成します。', action: '統合パッケージを作成' },
      exportResourcePack: { title: 'リソースパックを書き出す', description: '冒険を含めず、世界・ルール・ロアブックなど再利用できる資源だけをまとめます。', action: 'リソースパックを書き出す' },
      exportAdventureBundle: { title: '単体の冒険を書き出す', description: '冒険一覧から 1 つの冒険を .dfadventure.zip として書き出し、バックアップ、編集、インスタンス間の移動に使います。ストア用パッケージではありません。', action: '冒険一覧へ' },
    },
  },
  de: {
    kicker: 'ERSTELLUNGSWERKZEUGE', title: 'Kreativwerkstatt', intro: 'Erstelle Abenteuer, Welten, Lorebücher, Regeln und Inhaltsquellen mit den vorhandenen Werkzeugen.',
    storyGroup: 'Geschichten erstellen', foundationGroup: 'Welten und Regeln', sourceGroup: 'Inhaltsquellen', toolGroup: 'Textwerkzeuge', packagingGroup: 'Packen und teilen',
    workspaceLauncherTitle: 'Projektarbeitsbereich (Quellen)', workspaceLauncherHint: 'Öffne ihn nur zum Bearbeiten von Quelldateien, Prüfen oder Bauen eines .dfplugin. Für die tägliche Erstellung nutzt du die Werkzeuge unten.', workspaceLauncherAction: 'Projektarbeitsbereich öffnen', workspaceModalTitle: 'Projektarbeitsbereich (Quellen)',
    projectGroup: 'Projektarbeitsbereich', projectPlaceholder: 'Neuer Projektname', projectCreate: 'Projekt erstellen', projectEmpty: 'Noch keine Projekte.',
    projectFilePlaceholder: 'Dateipfad oder Inhalt', projectSave: 'Revision speichern', projectValidate: 'Prüfen', projectPreview: 'Vorschau', projectSubmission: 'Einreichungsbeleg vorbereiten', projectBuild: '.dfplugin bauen', projectValidated: 'Prüfung bestanden', projectInvalid: 'Prüfung fehlgeschlagen', projectBuilt: 'Erstellt und heruntergeladen.', projectDelete: 'Projekt löschen', projectDeleteConfirm: 'Dieses Projekt löschen?', projectDeleted: 'Projekt gelöscht.',
    cards: {
      adventures: { title: 'Mein Abenteuereditor', description: 'Abenteuerpakete erstellen, importieren, kopieren, bearbeiten, prüfen, veröffentlichen, exportieren oder starten.', action: 'Abenteuer öffnen' },
      worlds: { title: 'Welten erstellen', description: 'Welten und Weltwissen verwalten und den Weltkontext für den Abenteuerstart wählen.', action: 'Welten öffnen' },
      lorebook: { title: 'Lorebücher', description: 'Lorebücher und Einträge bearbeiten, Bindungen verwalten und Referenzmaterial importieren.', action: 'Lorebücher öffnen' },
      rules: { title: 'Regel-Editor', description: 'Verfügbare Regelkonfigurationen pflegen; die Regel-Engine übernimmt die Auflösung.', action: 'Regeln öffnen' },
      modules: { title: 'Inhaltsquellen', description: 'Inhaltspakete installieren, importieren und aktualisieren sowie Ressourcen und Quellenidentität prüfen.', action: 'Quellen verwalten' },
      textReview: { title: 'Text verteilen', description: 'Normalen Text nach Überschriften teilen und jeden Abschnitt als Welt, Lorebuch, Charaktervorlage oder Abenteuer speichern.', action: 'Textwerkzeug öffnen' },
      exportAdventureModule: { title: 'Einheitliches Erweiterungspaket', description: 'Abenteuer, Welten, Regeln, Lorebücher, Charaktere und Medien in einem geführten Export zu einem installierbaren und teilbaren .dfplugin bündeln.', action: 'Paket erstellen' },
      exportResourcePack: { title: 'Ressourcenpaket exportieren', description: 'Wiederverwendbare Welten, Regeln und Lorebücher ohne Abenteuer bündeln.', action: 'Ressourcenpaket exportieren' },
      exportAdventureBundle: { title: 'Einzelnes Abenteuer exportieren', description: 'Ein Abenteuer in der Abenteuerliste als .dfadventure.zip exportieren – für Sicherung, Bearbeitung oder Umzug zwischen Instanzen. Kein Store-Paket.', action: 'Zur Abenteuerliste' },
    },
  },
  ru: {
    kicker: 'ИНСТРУМЕНТЫ СОЗДАНИЯ', title: 'Мастерская автора', intro: 'Используйте существующие инструменты для приключений, миров, книг знаний, правил и источников контента.',
    storyGroup: 'Создание историй', foundationGroup: 'Миры и правила', sourceGroup: 'Источники контента', toolGroup: 'Текстовые инструменты', packagingGroup: 'Упаковка и публикация',
    workspaceLauncherTitle: 'Рабочая область проекта (исходники)', workspaceLauncherHint: 'Открывайте её только для редактирования исходников, проверки или сборки .dfplugin. Для обычного создания используйте инструменты ниже.', workspaceLauncherAction: 'Открыть рабочую область', workspaceModalTitle: 'Рабочая область проекта (исходники)',
    projectGroup: 'Рабочие проекты', projectPlaceholder: 'Название нового проекта', projectCreate: 'Создать проект', projectEmpty: 'Проектов пока нет.',
    projectFilePlaceholder: 'Путь к файлу или содержимое', projectSave: 'Сохранить revision', projectValidate: 'Проверить', projectPreview: 'Предпросмотр', projectSubmission: 'Подготовить квитанцию публикации', projectBuild: 'Собрать .dfplugin', projectValidated: 'Проверка пройдена', projectInvalid: 'Проверка не пройдена', projectBuilt: 'Собрано и скачано.', projectDelete: 'Удалить проект', projectDeleteConfirm: 'Удалить этот проект?', projectDeleted: 'Проект удалён.',
    cards: {
      adventures: { title: 'Редактор моих приключений', description: 'Создавайте, импортируйте, копируйте, редактируйте, проверяйте, публикуйте, экспортируйте и запускайте пакеты.', action: 'Открыть создание приключения' },
      worlds: { title: 'Создание мира', description: 'Управляйте мирами и знаниями мира, выбираемыми при запуске приключения.', action: 'Открыть миры' },
      lorebook: { title: 'Книги знаний', description: 'Редактируйте книги и записи, управляйте привязками и импортируйте справочные материалы.', action: 'Открыть книги знаний' },
      rules: { title: 'Редактор правил', description: 'Просматривайте и поддерживайте конфигурации правил; расчёты выполняет движок правил.', action: 'Открыть правила' },
      modules: { title: 'Источники контента', description: 'Устанавливайте, импортируйте и обновляйте пакеты, просматривая ресурсы и идентичность источника.', action: 'Управлять источниками' },
      textReview: { title: 'Распределить текст', description: 'Разделяйте обычный текст по заголовкам и сохраняйте фрагменты как мир, книгу знаний, шаблон персонажа или приключение.', action: 'Открыть текстовый инструмент' },
      exportAdventureModule: { title: 'Единый пакет расширения', description: 'Соберите приключения, миры, правила, книги знаний, персонажей и медиа в одном мастере и создайте устанавливаемый и передаваемый .dfplugin.', action: 'Создать единый пакет' },
      exportResourcePack: { title: 'Экспорт пакета ресурсов', description: 'Соберите многоразовые миры, правила и книги знаний без приключений.', action: 'Экспортировать ресурсы' },
      exportAdventureBundle: { title: 'Экспорт одного приключения', description: 'Экспортируйте приключение из списка как .dfadventure.zip для резервной копии, редактирования или переноса между экземплярами. Это не пакет для магазина.', action: 'К списку приключений' },
    },
  },
}

export function creatorCopy(locale: Locale): CreatorCopy {
  return values[locale] || values.en
}

export type CreatorSyncCopy = {
  agentUpdatedSummary: (revision: number, paths: string[]) => string
  viewAndRefreshPreview: string
  refreshPreview: string
  dismiss: string
  manuscriptExternalUpdated: (revision: number) => string
  loadLatest: string
  keepDraft: string
  centerExternalUpdated: (revision: number) => string
  refreshPreviewShort: string
  keepEdits: string
  createMissingFile: (path: string) => string
  askAiToFix: string
  creationFlowLabel: string
  resizeNavHint: string
  resizeAiHint: string
}

const syncValues: Record<Locale, CreatorSyncCopy> = {
  'zh-CN': {
    agentUpdatedSummary: (revision, paths) => `AI 助手已更新工程（r${revision}）${paths.length ? `：${paths.slice(0, 2).join('、')}${paths.length > 2 ? ` 等 ${paths.length} 个文件` : ''}` : ''}，目录已同步。`,
    viewAndRefreshPreview: '查看并更新预览',
    refreshPreview: '刷新当前预览',
    dismiss: '知道了',
    manuscriptExternalUpdated: (revision) => `此稿件已在后台更新（r${revision}），是否用最新内容更新编辑与预览？`,
    loadLatest: '更新预览与内容',
    keepDraft: '保留当前草稿',
    centerExternalUpdated: (revision) => `当前文件已在后台更新（r${revision}），是否用最新内容刷新预览？`,
    refreshPreviewShort: '刷新预览',
    keepEdits: '保留当前编辑',
    createMissingFile: (path) => `一键补齐 ${path}`,
    askAiToFix: '发给 AI 助手修复',
    creationFlowLabel: '创作流程',
    resizeNavHint: '拖动调整目录宽度，双击重置',
    resizeAiHint: '拖动调整 AI 助手宽度，双击重置',
  },
  en: {
    agentUpdatedSummary: (revision, paths) => `AI updated project (r${revision})${paths.length ? `: ${paths.slice(0, 2).join(', ')}${paths.length > 2 ? ` (+${paths.length - 2} more)` : ''}` : ''}. Directory synced.`,
    viewAndRefreshPreview: 'View & refresh preview',
    refreshPreview: 'Refresh preview',
    dismiss: 'Dismiss',
    manuscriptExternalUpdated: (revision) => `This manuscript updated to r${revision}. Load latest into editor & preview?`,
    loadLatest: 'Load latest',
    keepDraft: 'Keep draft',
    centerExternalUpdated: (revision) => `Current file updated to r${revision}. Refresh preview with latest content?`,
    refreshPreviewShort: 'Refresh preview',
    keepEdits: 'Keep my edits',
    createMissingFile: (path) => `Create ${path}`,
    askAiToFix: 'Ask AI to fix',
    creationFlowLabel: 'Flow',
    resizeNavHint: 'Drag to resize navigation; double-click to reset',
    resizeAiHint: 'Drag to resize AI panel; double-click to reset',
  },
  ja: {
    agentUpdatedSummary: (revision, paths) => `AI がプロジェクトを更新しました（r${revision}）${paths.length ? `：${paths.slice(0, 2).join('、')}${paths.length > 2 ? ` ほか ${paths.length - 2} 件` : ''}` : ''}。ディレクトリを同期しました。`,
    viewAndRefreshPreview: '変更を表示して更新',
    refreshPreview: 'プレビューを更新',
    dismiss: '閉じる',
    manuscriptExternalUpdated: (revision) => `この原稿はバックグラウンドで更新されました（r${revision}）。最新内容で編集とプレビューを更新しますか？`,
    loadLatest: '最新を読み込む',
    keepDraft: '下書きを保持',
    centerExternalUpdated: (revision) => `現在のファイルがバックグラウンドで更新されました（r${revision}）。最新内容でプレビューを更新しますか？`,
    refreshPreviewShort: 'プレビュー更新',
    keepEdits: '編集を保持',
    createMissingFile: (path) => `${path} を自動作成`,
    askAiToFix: 'AI アシスタントに修正を依頼',
    creationFlowLabel: '制作フロー',
    resizeNavHint: 'ドラッグで目次の幅を調整、ダブルクリックでリセット',
    resizeAiHint: 'ドラッグで AI パネルの幅を調整、ダブルクリックでリセット',
  },
  de: {
    agentUpdatedSummary: (revision, paths) => `KI hat das Projekt aktualisiert (r${revision})${paths.length ? `: ${paths.slice(0, 2).join(', ')}${paths.length > 2 ? ` (+${paths.length - 2} weitere)` : ''}` : ''}. Verzeichnis synchronisiert.`,
    viewAndRefreshPreview: 'Ansehen & Vorschau aktualisieren',
    refreshPreview: 'Vorschau aktualisieren',
    dismiss: 'Schließen',
    manuscriptExternalUpdated: (revision) => `Dieses Manuskript wurde im Hintergrund aktualisiert (r${revision}). Neuesten Stand laden?`,
    loadLatest: 'Neuesten Stand laden',
    keepDraft: 'Entwurf behalten',
    centerExternalUpdated: (revision) => `Aktuelle Datei wurde im Hintergrund aktualisiert (r${revision}). Vorschau aktualisieren?`,
    refreshPreviewShort: 'Vorschau aktualisieren',
    keepEdits: 'Änderungen behalten',
    createMissingFile: (path) => `${path} erstellen`,
    askAiToFix: 'KI um Korrektur bitten',
    creationFlowLabel: 'Erstellungsablauf',
    resizeNavHint: 'Ziehen zum Ändern der Verzeichnisbreite; Doppelklick zum Zurücksetzen',
    resizeAiHint: 'Ziehen zum Ändern der KI-Breite; Doppelklick zum Zurücksetzen',
  },
  ru: {
    agentUpdatedSummary: (revision, paths) => `ИИ обновил проект (r${revision})${paths.length ? `: ${paths.slice(0, 2).join(', ')}${paths.length > 2 ? ` (+ ещё ${paths.length - 2})` : ''}` : ''}. Каталог синхронизирован.`,
    viewAndRefreshPreview: 'Открыть и обновить предпросмотр',
    refreshPreview: 'Обновить предпросмотр',
    dismiss: 'Понятно',
    manuscriptExternalUpdated: (revision) => `Рукопись обновлена в фоне (r${revision}). Загрузить актуальную версию?`,
    loadLatest: 'Загрузить актуальную',
    keepDraft: 'Оставить черновик',
    centerExternalUpdated: (revision) => `Текущий файл обновлён в фоне (r${revision}). Обновить предпросмотр?`,
    refreshPreviewShort: 'Обновить предпросмотр',
    keepEdits: 'Оставить мои правки',
    createMissingFile: (path) => `Создать ${path}`,
    askAiToFix: 'Попросить ИИ исправить',
    creationFlowLabel: 'Этапы создания',
    resizeNavHint: 'Потяните, чтобы изменить ширину каталога; двойной клик для сброса',
    resizeAiHint: 'Потяните, чтобы изменить ширину панели ИИ; двойной клик для сброса',
  },
}

export function creatorSyncCopy(locale: Locale): CreatorSyncCopy {
  return syncValues[locale] || syncValues.en
}

export function creatorSyncCopyByZh(isZh: boolean): CreatorSyncCopy {
  return isZh ? syncValues['zh-CN'] : syncValues.en
}
