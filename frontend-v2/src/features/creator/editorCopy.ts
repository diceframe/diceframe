import type { Locale } from '@/i18n'

export type CreatorEditorCopy = {
  defaultManuscriptTitle: string
  defaultNpcTitle: string
  defaultLocationTitle: string
  defaultEncounterTitle: string
  defaultItemTitle: string
  promptNewFileName: string
  manuscriptScaffold: (title: string) => string
  targetFileExists: (path: string) => string
  promptRenamePath: string
  renamedNotice: (path: string) => string
  newManuscriptTitle: string
  newManuscriptShort: string
  newAssetTitle: string
  newAssetShort: string
  newNpc: string
  newLocation: string
  newEncounter: string
  newItem: string
  renameLabel: string
  deleteLabel: string
  discardManuscriptLeave: string
  discardManuscriptSwitch: string
  discardManuscriptReturnRead: string
  snippetChapterLabel: string
  snippetChapterBody: string
  snippetSceneLabel: string
  snippetSceneBody: string
  snippetNpcBody: string
  snippetLocationBody: string
  snippetChoiceLabel: string
  snippetChoiceBody: string
  snippetCheckLabel: string
  snippetCheckBody: string
  unsavedBadge: string
  charsUnit: string
  modeWrite: string
  modeSplit: string
  modeRead: string
  cancelLabel: string
  saveShortcutTitle: string
  saveLabel: string
  outlineLabel: string
  discardSourceReadonly: string
  discardEditorLeave: string
  discardDocPreview: string
  markdownEditorLabel: string
  sourceEditorLabel: string
  jsonEmpty: string
  jsonValid: string
  jsonLocationPrefix: (line: number, column: number) => string
  formatJson: string
}

const editorValues: Record<Locale, CreatorEditorCopy> = {
  'zh-CN': {
    defaultManuscriptTitle: '新章节',
    defaultNpcTitle: '新角色',
    defaultLocationTitle: '新地点',
    defaultEncounterTitle: '新遭遇',
    defaultItemTitle: '新物品',
    promptNewFileName: '输入名称（将自动生成文件路径）：',
    manuscriptScaffold: (title) => `# ${title}\n\n## 第一节\n\n### 场景 1\n\n在这里开始写作。\n`,
    targetFileExists: (path) => `目标文件已存在：${path}`,
    promptRenamePath: '输入新的文件路径：',
    renamedNotice: (path) => `已重命名为 ${path}`,
    newManuscriptTitle: '新建手稿',
    newManuscriptShort: '稿件',
    newAssetTitle: '新建资产',
    newAssetShort: '资产',
    newNpc: '+ 新建 NPC',
    newLocation: '+ 新建地点',
    newEncounter: '+ 新建遭遇',
    newItem: '+ 新建物品',
    renameLabel: '重命名',
    deleteLabel: '删除',
    discardManuscriptLeave: '当前稿件有未保存修改，确定放弃并离开？',
    discardManuscriptSwitch: '当前稿件有未保存修改，确定切换并放弃？',
    discardManuscriptReturnRead: '放弃当前未保存的编辑并回到阅读模式？',
    snippetChapterLabel: '+ 章节',
    snippetChapterBody: '\n## 新章节\n\n',
    snippetSceneLabel: '+ 场景',
    snippetSceneBody: '\n### 新场景\n\n',
    snippetNpcBody: '@npc:角色ID',
    snippetLocationBody: '@location:地点ID',
    snippetChoiceLabel: '+ 分支',
    snippetChoiceBody: '\n- [选项描述] -> 目标场景\n',
    snippetCheckLabel: '+ 检定',
    snippetCheckBody: '\n> 检定：感知 DC 12（成功：发现线索；失败：惊动守卫）\n',
    unsavedBadge: '未保存',
    charsUnit: '字',
    modeWrite: '写作',
    modeSplit: '分屏',
    modeRead: '阅读',
    cancelLabel: '取消',
    saveShortcutTitle: '保存 (Ctrl+S)',
    saveLabel: '保存',
    outlineLabel: '大纲',
    discardSourceReadonly: '当前源码有未保存修改，确定放弃并切换为只读？',
    discardEditorLeave: '当前编辑器有未保存修改，确定放弃并离开？',
    discardDocPreview: '当前文档有未保存修改，确定放弃并返回预览？',
    markdownEditorLabel: 'Markdown 编辑器',
    sourceEditorLabel: '源文件编辑器',
    jsonEmpty: 'JSON 内容为空',
    jsonValid: 'JSON 语法有效',
    jsonLocationPrefix: (line, column) => `第 ${line} 行第 ${column} 列：`,
    formatJson: '格式化 JSON',
  },
  en: {
    defaultManuscriptTitle: 'new-chapter',
    defaultNpcTitle: 'new-npc',
    defaultLocationTitle: 'new-location',
    defaultEncounterTitle: 'new-encounter',
    defaultItemTitle: 'new-item',
    promptNewFileName: 'Enter name:',
    manuscriptScaffold: (title) => `# ${title}\n\n## Section 1\n\n### Scene 1\n\nStart writing here.\n`,
    targetFileExists: (path) => `Target file already exists: ${path}`,
    promptRenamePath: 'Enter new file path:',
    renamedNotice: (path) => `Renamed to ${path}`,
    newManuscriptTitle: 'New manuscript',
    newManuscriptShort: 'Doc',
    newAssetTitle: 'New asset',
    newAssetShort: 'Asset',
    newNpc: '+ New NPC',
    newLocation: '+ New location',
    newEncounter: '+ New encounter',
    newItem: '+ New item',
    renameLabel: 'Rename',
    deleteLabel: 'Delete',
    discardManuscriptLeave: 'Discard unsaved manuscript changes?',
    discardManuscriptSwitch: 'Discard unsaved manuscript changes?',
    discardManuscriptReturnRead: 'Discard unsaved changes and return to Read mode?',
    snippetChapterLabel: '+ Chapter',
    snippetChapterBody: '\n## New Chapter\n\n',
    snippetSceneLabel: '+ Scene',
    snippetSceneBody: '\n### New Scene\n\n',
    snippetNpcBody: '@npc:npc_id',
    snippetLocationBody: '@location:location_id',
    snippetChoiceLabel: '+ Choice',
    snippetChoiceBody: '\n- [Choice text] -> target_scene\n',
    snippetCheckLabel: '+ Check',
    snippetCheckBody: '\n> Check: Perception DC 12 (Success: find clue; Failure: alert guard)\n',
    unsavedBadge: 'Unsaved',
    charsUnit: 'chars',
    modeWrite: 'Write',
    modeSplit: 'Split',
    modeRead: 'Read',
    cancelLabel: 'Cancel',
    saveShortcutTitle: 'Save (Ctrl+S)',
    saveLabel: 'Save',
    outlineLabel: 'Outline',
    discardSourceReadonly: 'Discard unsaved source changes?',
    discardEditorLeave: 'Discard unsaved editor changes?',
    discardDocPreview: 'Discard unsaved document changes?',
    markdownEditorLabel: 'Markdown editor',
    sourceEditorLabel: 'Source editor',
    jsonEmpty: 'JSON content is empty',
    jsonValid: 'Valid JSON',
    jsonLocationPrefix: (line, column) => `Line ${line}, Col ${column}: `,
    formatJson: 'Format JSON',
  },
  ja: {
    defaultManuscriptTitle: '新しい章',
    defaultNpcTitle: '新しい NPC',
    defaultLocationTitle: '新しい場所',
    defaultEncounterTitle: '新しい遭遇',
    defaultItemTitle: '新しいアイテム',
    promptNewFileName: '名前を入力（ファイルパスは自動生成されます）：',
    manuscriptScaffold: (title) => `# ${title}\n\n## 第1節\n\n### シーン 1\n\nここから執筆を始めてください。\n`,
    targetFileExists: (path) => `対象ファイルは既に存在します：${path}`,
    promptRenamePath: '新しいファイルパスを入力：',
    renamedNotice: (path) => `${path} に名前を変更しました`,
    newManuscriptTitle: '新規原稿',
    newManuscriptShort: '原稿',
    newAssetTitle: '新規アセット',
    newAssetShort: 'アセット',
    newNpc: '+ 新規 NPC',
    newLocation: '+ 新規場所',
    newEncounter: '+ 新規遭遇',
    newItem: '+ 新規アイテム',
    renameLabel: '名前変更',
    deleteLabel: '削除',
    discardManuscriptLeave: '未保存の原稿変更を破棄して移動しますか？',
    discardManuscriptSwitch: '未保存の原稿変更を破棄して切り替えますか？',
    discardManuscriptReturnRead: '未保存の変更を破棄して閲覧モードに戻りますか？',
    snippetChapterLabel: '+ 章',
    snippetChapterBody: '\n## 新しい章\n\n',
    snippetSceneLabel: '+ シーン',
    snippetSceneBody: '\n### 新しいシーン\n\n',
    snippetNpcBody: '@npc:npc_id',
    snippetLocationBody: '@location:location_id',
    snippetChoiceLabel: '+ 分岐',
    snippetChoiceBody: '\n- [選択肢テキスト] -> target_scene\n',
    snippetCheckLabel: '+ 判定',
    snippetCheckBody: '\n> Check: Perception DC 12 (Success: find clue; Failure: alert guard)\n',
    unsavedBadge: '未保存',
    charsUnit: '文字',
    modeWrite: '執筆',
    modeSplit: '分割',
    modeRead: '閲覧',
    cancelLabel: 'キャンセル',
    saveShortcutTitle: '保存 (Ctrl+S)',
    saveLabel: '保存',
    outlineLabel: 'アウトライン',
    discardSourceReadonly: '未保存のソース変更を破棄して読み取り専用に戻しますか？',
    discardEditorLeave: '未保存の編集内容を破棄して移動しますか？',
    discardDocPreview: '未保存のドキュメント変更を破棄してプレビューに戻りますか？',
    markdownEditorLabel: 'Markdown エディタ',
    sourceEditorLabel: 'ソースファイルエディタ',
    jsonEmpty: 'JSON が空です',
    jsonValid: '有効な JSON',
    jsonLocationPrefix: (line, column) => `${line} 行目 ${column} 列目：`,
    formatJson: 'JSON 整形',
  },
  de: {
    defaultManuscriptTitle: 'neues-kapitel',
    defaultNpcTitle: 'neuer-nsc',
    defaultLocationTitle: 'neuer-ort',
    defaultEncounterTitle: 'neue-begegnung',
    defaultItemTitle: 'neuer-gegenstand',
    promptNewFileName: 'Name eingeben:',
    manuscriptScaffold: (title) => `# ${title}\n\n## Abschnitt 1\n\n### Szene 1\n\nHier mit dem Schreiben beginnen.\n`,
    targetFileExists: (path) => `Zieldatei existiert bereits: ${path}`,
    promptRenamePath: 'Neuen Dateipfad eingeben:',
    renamedNotice: (path) => `Umbenannt in ${path}`,
    newManuscriptTitle: 'Neues Manuskript',
    newManuscriptShort: 'Text',
    newAssetTitle: 'Neues Asset',
    newAssetShort: 'Asset',
    newNpc: '+ Neuer NSC',
    newLocation: '+ Neuer Ort',
    newEncounter: '+ Neue Begegnung',
    newItem: '+ Neuer Gegenstand',
    renameLabel: 'Umbenennen',
    deleteLabel: 'Löschen',
    discardManuscriptLeave: 'Ungespeicherte Manuskriptänderungen verwerfen?',
    discardManuscriptSwitch: 'Ungespeicherte Manuskriptänderungen verwerfen?',
    discardManuscriptReturnRead: 'Ungespeicherte Änderungen verwerfen und zum Lesemodus zurückkehren?',
    snippetChapterLabel: '+ Kapitel',
    snippetChapterBody: '\n## Neues Kapitel\n\n',
    snippetSceneLabel: '+ Szene',
    snippetSceneBody: '\n### Neue Szene\n\n',
    snippetNpcBody: '@npc:npc_id',
    snippetLocationBody: '@location:location_id',
    snippetChoiceLabel: '+ Auswahl',
    snippetChoiceBody: '\n- [Auswahltext] -> target_scene\n',
    snippetCheckLabel: '+ Probe',
    snippetCheckBody: '\n> Check: Perception DC 12 (Success: find clue; Failure: alert guard)\n',
    unsavedBadge: 'Ungespeichert',
    charsUnit: 'Zeichen',
    modeWrite: 'Schreiben',
    modeSplit: 'Geteilt',
    modeRead: 'Lesen',
    cancelLabel: 'Abbrechen',
    saveShortcutTitle: 'Speichern (Ctrl+S)',
    saveLabel: 'Speichern',
    outlineLabel: 'Gliederung',
    discardSourceReadonly: 'Ungespeicherte Quelländerungen verwerfen?',
    discardEditorLeave: 'Ungespeicherte Editoränderungen verwerfen?',
    discardDocPreview: 'Ungespeicherte Dokumentänderungen verwerfen?',
    markdownEditorLabel: 'Markdown-Editor',
    sourceEditorLabel: 'Quelltext-Editor',
    jsonEmpty: 'JSON-Inhalt ist leer',
    jsonValid: 'Gültiges JSON',
    jsonLocationPrefix: (line, column) => `Zeile ${line}, Spalte ${column}: `,
    formatJson: 'JSON formatieren',
  },
  ru: {
    defaultManuscriptTitle: 'novaya-glava',
    defaultNpcTitle: 'novyi-npc',
    defaultLocationTitle: 'novaya-lokatsiya',
    defaultEncounterTitle: 'novaya-vstrecha',
    defaultItemTitle: 'novyi-predmet',
    promptNewFileName: 'Введите название:',
    manuscriptScaffold: (title) => `# ${title}\n\n## Раздел 1\n\n### Сцена 1\n\nНачните писать здесь.\n`,
    targetFileExists: (path) => `Файл уже существует: ${path}`,
    promptRenamePath: 'Введите новый путь к файлу:',
    renamedNotice: (path) => `Переименовано в ${path}`,
    newManuscriptTitle: 'Новая рукопись',
    newManuscriptShort: 'Текст',
    newAssetTitle: 'Новый ресурс',
    newAssetShort: 'Ресурс',
    newNpc: '+ Новый NPC',
    newLocation: '+ Новая локация',
    newEncounter: '+ Новая встреча',
    newItem: '+ Новый предмет',
    renameLabel: 'Переименовать',
    deleteLabel: 'Удалить',
    discardManuscriptLeave: 'Отбросить несохранённые изменения рукописи?',
    discardManuscriptSwitch: 'Отбросить несохранённые изменения рукописи?',
    discardManuscriptReturnRead: 'Отбросить несохранённые изменения и вернуться в режим чтения?',
    snippetChapterLabel: '+ Глава',
    snippetChapterBody: '\n## Новая глава\n\n',
    snippetSceneLabel: '+ Сцена',
    snippetSceneBody: '\n### Новая сцена\n\n',
    snippetNpcBody: '@npc:npc_id',
    snippetLocationBody: '@location:location_id',
    snippetChoiceLabel: '+ Выбор',
    snippetChoiceBody: '\n- [Текст выбора] -> target_scene\n',
    snippetCheckLabel: '+ Проверка',
    snippetCheckBody: '\n> Check: Perception DC 12 (Success: find clue; Failure: alert guard)\n',
    unsavedBadge: 'Не сохранено',
    charsUnit: 'симв.',
    modeWrite: 'Писать',
    modeSplit: 'Сплит',
    modeRead: 'Чтение',
    cancelLabel: 'Отмена',
    saveShortcutTitle: 'Сохранить (Ctrl+S)',
    saveLabel: 'Сохранить',
    outlineLabel: 'Структура',
    discardSourceReadonly: 'Отбросить несохранённые изменения исходника?',
    discardEditorLeave: 'Отбросить несохранённые изменения редактора?',
    discardDocPreview: 'Отбросить несохранённые изменения документа?',
    markdownEditorLabel: 'Редактор Markdown',
    sourceEditorLabel: 'Редактор исходников',
    jsonEmpty: 'Содержимое JSON пусто',
    jsonValid: 'Корректный JSON',
    jsonLocationPrefix: (line, column) => `Строка ${line}, столбец ${column}: `,
    formatJson: 'Форматировать JSON',
  },
}

export function creatorEditorCopy(locale: Locale): CreatorEditorCopy {
  return editorValues[locale] || editorValues.en
}

export function creatorEditorCopyByZh(isZh: boolean): CreatorEditorCopy {
  return isZh ? editorValues['zh-CN'] : editorValues.en
}
