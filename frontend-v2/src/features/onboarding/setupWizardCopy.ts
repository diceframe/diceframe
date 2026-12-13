import type { Locale } from '@/i18n'

export interface SetupWizardCopy {
  launch: string
  title: string
  subtitle: string
  stepProvider: string
  stepModel: string
  stepReady: string
  presetLabel: string
  presetLocalTag: string
  presetCloudTag: string
  nameLabel: string
  baseUrlLabel: string
  formatLabel: string
  apiKeyLabel: string
  apiKeyLocalHint: string
  apiKeyCloudPlaceholder: string
  fetchModels: string
  fetchingModels: string
  modelLabel: string
  modelPlaceholder: string
  testConnection: string
  testing: string
  testOk: string
  saveAndContinue: string
  saving: string
  back: string
  next: string
  close: string
  readyTitle: string
  readyBody: string
  startAdventure: string
  needEndpoint: string
  needModel: string
}

const zhCN: SetupWizardCopy = {
  launch: '快速向导配置',
  title: 'AI 服务商向导',
  subtitle: '3 步接通你的叙事模型：选服务商、测通模型、直接开局。',
  stepProvider: '选择服务商',
  stepModel: '选择并测试模型',
  stepReady: '准备就绪',
  presetLabel: '常用预设（可随时修改）',
  presetLocalTag: '本地',
  presetCloudTag: '云端',
  nameLabel: '服务商名称',
  baseUrlLabel: '接口基础地址（Base URL）',
  formatLabel: '接口格式',
  apiKeyLabel: 'API 密钥',
  apiKeyLocalHint: '本地服务（如 Ollama / LM Studio）允许留空密钥。',
  apiKeyCloudPlaceholder: 'sk-...',
  fetchModels: '拉取可用模型',
  fetchingModels: '拉取中…',
  modelLabel: '主对话模型',
  modelPlaceholder: '选择或手动输入模型 ID',
  testConnection: '测试连接',
  testing: '测试中…',
  testOk: '连接正常，模型已响应！',
  saveAndContinue: '保存并设为默认主模型',
  saving: '保存中…',
  back: '上一步',
  next: '下一步',
  close: '完成',
  readyTitle: '模型已就绪，可以开始冒险！',
  readyBody: '主模型已绑定至你的共享服务商目录。你随时可以在「设置 → 模型接口」添加更多备用或语音/生图服务商。',
  startAdventure: '立即创建第一局',
  needEndpoint: '请填写服务商名称与接口地址。',
  needModel: '请选择或输入一个主对话模型 ID。',
}

const en: SetupWizardCopy = {
  launch: 'Guided Setup',
  title: 'AI Provider Setup Wizard',
  subtitle: 'Connect your storytelling model in 3 steps: pick a provider, test a model, and start playing.',
  stepProvider: 'Provider',
  stepModel: 'Model & Test',
  stepReady: 'Ready',
  presetLabel: 'Quick presets (editable anytime)',
  presetLocalTag: 'Local',
  presetCloudTag: 'Cloud',
  nameLabel: 'Provider name',
  baseUrlLabel: 'Base URL',
  formatLabel: 'API format',
  apiKeyLabel: 'API Key',
  apiKeyLocalHint: 'Local providers (such as Ollama or LM Studio) may leave the key empty.',
  apiKeyCloudPlaceholder: 'sk-...',
  fetchModels: 'Fetch models',
  fetchingModels: 'Loading…',
  modelLabel: 'Main chat model',
  modelPlaceholder: 'Pick or type a model ID',
  testConnection: 'Test connection',
  testing: 'Testing…',
  testOk: 'Connection verified — model responded!',
  saveAndContinue: 'Save & set as main model',
  saving: 'Saving…',
  back: 'Back',
  next: 'Next',
  close: 'Done',
  readyTitle: 'Your model is ready for adventure!',
  readyBody: 'The main model is now linked to your shared AI provider catalog. You can add fallback, speech, or image providers anytime in Settings.',
  startAdventure: 'Create first adventure',
  needEndpoint: 'Enter both a provider name and a base URL.',
  needModel: 'Choose or type a chat model ID.',
}

const ja: SetupWizardCopy = {
  launch: 'ガイド設定',
  title: 'AI プロバイダー設定ウィザード',
  subtitle: '3 ステップで物語モデルを接続：プロバイダー選択 → モデル確認 → 冒険開始。',
  stepProvider: 'プロバイダー',
  stepModel: 'モデルと接続確認',
  stepReady: '準備完了',
  presetLabel: 'プリセット（後から編集可能）',
  presetLocalTag: 'ローカル',
  presetCloudTag: 'クラウド',
  nameLabel: 'プロバイダー名',
  baseUrlLabel: 'ベース URL',
  formatLabel: 'API 形式',
  apiKeyLabel: 'API キー',
  apiKeyLocalHint: 'Ollama / LM Studio などのローカル環境ではキーを空欄にできます。',
  apiKeyCloudPlaceholder: 'sk-...',
  fetchModels: 'モデル一覧を取得',
  fetchingModels: '取得中…',
  modelLabel: 'メイン対話モデル',
  modelPlaceholder: 'モデル ID を選択または入力',
  testConnection: '接続テスト',
  testing: 'テスト中…',
  testOk: '接続を確認しました！',
  saveAndContinue: '保存してメインモデルに設定',
  saving: '保存中…',
  back: '戻る',
  next: '次へ',
  close: '完了',
  readyTitle: '冒険を始める準備が整いました！',
  readyBody: 'メインモデルは共有プロバイダーカタログに紐付けられました。予備や音声・画像モデルはいつでも設定から追加できます。',
  startAdventure: '最初の冒険を作成',
  needEndpoint: 'プロバイダー名とベース URL を入力してください。',
  needModel: '対話モデル ID を選択または入力してください。',
}

const de: SetupWizardCopy = {
  launch: 'Einrichtungsassistent',
  title: 'KI-Anbieter-Assistent',
  subtitle: 'In 3 Schritten startklar: Anbieter wählen, Modell testen und losspielen.',
  stepProvider: 'Anbieter',
  stepModel: 'Modell & Test',
  stepReady: 'Bereit',
  presetLabel: 'Vorlagen (jederzeit anpassbar)',
  presetLocalTag: 'Lokal',
  presetCloudTag: 'Cloud',
  nameLabel: 'Anbietername',
  baseUrlLabel: 'Basis-URL',
  formatLabel: 'API-Format',
  apiKeyLabel: 'API-Schlüssel',
  apiKeyLocalHint: 'Lokale Anbieter (z. B. Ollama / LM Studio) können das Feld leer lassen.',
  apiKeyCloudPlaceholder: 'sk-...',
  fetchModels: 'Modelle abrufen',
  fetchingModels: 'Lädt…',
  modelLabel: 'Haupt-Chatmodell',
  modelPlaceholder: 'Modell-ID auswählen oder eingeben',
  testConnection: 'Verbindung testen',
  testing: 'Teste…',
  testOk: 'Verbindung erfolgreich getestet!',
  saveAndContinue: 'Speichern & als Hauptmodell setzen',
  saving: 'Speichert…',
  back: 'Zurück',
  next: 'Weiter',
  close: 'Fertig',
  readyTitle: 'Dein Modell ist bereit fürs Abenteuer!',
  readyBody: 'Das Hauptmodell ist jetzt mit deinem gemeinsamen Anbieter-Katalog verknüpft. Weitere Modelle kannst du jederzeit in den Einstellungen ergänzen.',
  startAdventure: 'Erstes Abenteuer erstellen',
  needEndpoint: 'Bitte Anbietername und Basis-URL eingeben.',
  needModel: 'Bitte eine Modell-ID auswählen oder eingeben.',
}

const ru: SetupWizardCopy = {
  launch: 'Мастер настройки',
  title: 'Мастер настройки ИИ-провайдера',
  subtitle: 'Подключите модель за 3 шага: провайдер, проверка модели и старт игры.',
  stepProvider: 'Провайдер',
  stepModel: 'Модель и тест',
  stepReady: 'Готово',
  presetLabel: 'Готовые шаблоны (можно изменить)',
  presetLocalTag: 'Локально',
  presetCloudTag: 'Облако',
  nameLabel: 'Название провайдера',
  baseUrlLabel: 'Базовый URL',
  formatLabel: 'Формат API',
  apiKeyLabel: 'API-ключ',
  apiKeyLocalHint: 'Для локальных провайдеров (Ollama / LM Studio) ключ можно оставить пустым.',
  apiKeyCloudPlaceholder: 'sk-...',
  fetchModels: 'Загрузить модели',
  fetchingModels: 'Загрузка…',
  modelLabel: 'Основная чат-модель',
  modelPlaceholder: 'Выберите или введите ID модели',
  testConnection: 'Проверить связь',
  testing: 'Проверка…',
  testOk: 'Связь подтверждена — модель отвечает!',
  saveAndContinue: 'Сохранить и выбрать основной',
  saving: 'Сохранение…',
  back: 'Назад',
  next: 'Далее',
  close: 'Готово',
  readyTitle: 'Модель готова к приключению!',
  readyBody: 'Основная модель привязана к общему каталогу провайдеров. Дополнительные провайдеры речи или изображений можно добавить в настройках.',
  startAdventure: 'Создать первое приключение',
  needEndpoint: 'Укажите название провайдера и базовый URL.',
  needModel: 'Выберите или введите ID модели.',
}

const copies: Record<Locale, SetupWizardCopy> = {
  'zh-CN': zhCN,
  en,
  ja,
  de,
  ru,
}

export function setupWizardCopy(locale: Locale): SetupWizardCopy {
  return copies[locale] || en
}
