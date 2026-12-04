import type { Locale } from '@/i18n'

/**
 * First-run "get the basics configured" checklist.
 *
 * The interface tour explains where things live; this copy explains what to
 * type. It names the same labels the settings panes use, so a new user can
 * follow it literally instead of guessing which field matters.
 */
export interface SetupStepCopy {
  title: string
  hint: string
  action: string
}

export interface SetupChecklistCopy {
  kicker: string
  title: string
  subtitle: string
  progress: string
  expand: string
  collapse: string
  retry: string
  loadError: string
  states: { done: string; current: string; todo: string }
  steps: { provider: SetupStepCopy; model: SetupStepCopy; game: SetupStepCopy }
}

const zhCN: SetupChecklistCopy = {
  kicker: '新手配置',
  title: '先把模型配好，再开始第一局',
  subtitle: '三步跑通：加服务商、选主模型、创建游戏。',
  progress: '已完成 {done}/{total}',
  expand: '展开清单',
  collapse: '收起',
  retry: '重试',
  loadError: '读取配置失败',
  states: { done: '已完成', current: '下一步', todo: '待完成' },
  steps: {
    provider: {
      title: '添加 AI 服务商',
      hint: '打开「模型接口」→「AI 服务商」→「添加服务商」：名称随意，接口地址填服务商给的基础地址（一般以 /v1 结尾），接口格式按服务商选 OpenAI 兼容或 Anthropic，再填 API Key。保存后点「获取模型列表」把可用模型同步进来。本地服务商可以留空密钥。',
      action: '去添加服务商',
    },
    model: {
      title: '选择并保存主模型',
      hint: '打开「模型配置」→「主模型」：选择刚保存的服务商和一个对话模型，保存后点「测试连接」。看到测试通过就说明模型能正常对话了，备用模型、向量、语音都可以先不管。',
      action: '去选主模型',
    },
    game: {
      title: '创建第一局并提交第一条行动',
      hint: '回到「总览」点「开始新的冒险」，选世界和规则、建好角色就能开局。进入游戏后在行动框写下你想做的事，比如「我推开酒馆的门，看看里面有谁」。',
      action: '创建游戏',
    },
  },
}

const en: SetupChecklistCopy = {
  kicker: 'First-time setup',
  title: 'Get a model working before your first game',
  subtitle: 'Three steps: add a provider, choose the main model, create a game.',
  progress: '{done}/{total} done',
  expand: 'Show checklist',
  collapse: 'Collapse',
  retry: 'Retry',
  loadError: 'Could not read the configuration',
  states: { done: 'Done', current: 'Next', todo: 'To do' },
  steps: {
    provider: {
      title: 'Add an AI provider',
      hint: 'Open “Model interfaces” → “AI providers” → “Add provider”. Name it anything, paste the base URL from your provider (usually ending in /v1), pick the matching API format (OpenAI-compatible or Anthropic), then enter the API key. After saving, use “Fetch model list” to pull in the models it exposes. Local providers may leave the key empty.',
      action: 'Add a provider',
    },
    model: {
      title: 'Choose and save the main model',
      hint: 'Open “Model configuration” → “Main model”: select the provider you just saved and a chat model, save, then click “Test connection”. Once the test passes the model is ready; fallback, embedding and speech models can wait.',
      action: 'Choose the main model',
    },
    game: {
      title: 'Create your first game and act',
      hint: 'Go back to “Overview” and click “Start a new adventure”, choose a world and ruleset, create a character and the game can begin. In the game, describe what you do in the action box — for example “I push open the tavern door and look inside”.',
      action: 'Create a game',
    },
  },
}

const ja: SetupChecklistCopy = {
  kicker: '初期設定',
  title: 'モデルを準備してから最初のゲームへ',
  subtitle: '3 ステップ：サービス追加 → メインモデル選択 → ゲーム作成。',
  progress: '{done}/{total} 完了',
  expand: 'チェックリストを開く',
  collapse: 'たたむ',
  retry: '再試行',
  loadError: '設定を読み込めませんでした',
  states: { done: '完了', current: '次の手順', todo: '未完了' },
  steps: {
    provider: {
      title: 'AI サービスを追加する',
      hint: '「モデル接続」→「AI サービス」→「サービスを追加」を開きます。名前は任意、接続先にはサービスが指定するベース URL（多くは /v1 で終わる）を入力し、形式は OpenAI 互換か Anthropic を選んで API キーを入れます。保存後に「モデル一覧を取得」でモデルを取り込みます。ローカルサービスはキー不要です。',
      action: 'サービスを追加',
    },
    model: {
      title: 'メインモデルを選んで保存する',
      hint: '「モデル設定」→「メインモデル」で、保存したサービスと対話用モデルを選び、保存してから「接続テスト」を押します。成功すれば準備完了です。予備モデルやベクトル・音声は後回しで構いません。',
      action: 'メインモデルを選ぶ',
    },
    game: {
      title: '最初のゲームを作って行動する',
      hint: '「総覧」に戻って「新しい冒険を始める」を押し、世界とルールを選んでキャラクターを作れば開始できます。ゲーム内の行動欄に「酒場の扉を押し開けて中を見る」のように書いてみましょう。',
      action: 'ゲームを作成',
    },
  },
}

const de: SetupChecklistCopy = {
  kicker: 'Erste Einrichtung',
  title: 'Erst das Modell einrichten, dann das erste Spiel',
  subtitle: 'Drei Schritte: Anbieter hinzufügen, Hauptmodell wählen, Spiel erstellen.',
  progress: '{done}/{total} erledigt',
  expand: 'Checkliste öffnen',
  collapse: 'Einklappen',
  retry: 'Erneut versuchen',
  loadError: 'Konfiguration konnte nicht geladen werden',
  states: { done: 'Fertig', current: 'Nächster Schritt', todo: 'Offen' },
  steps: {
    provider: {
      title: 'KI-Anbieter hinzufügen',
      hint: 'Öffne „Modellschnittstellen“ → „KI-Anbieter“ → „Anbieter hinzufügen“. Der Name ist frei, als Adresse kommt die Basis-URL des Anbieters (meist mit /v1), das Format passt du an (OpenAI-kompatibel oder Anthropic), dann den API-Schlüssel eintragen. Nach dem Speichern mit „Modellliste abrufen“ die Modelle übernehmen. Lokale Anbieter dürfen ohne Schlüssel bleiben.',
      action: 'Anbieter hinzufügen',
    },
    model: {
      title: 'Hauptmodell wählen und speichern',
      hint: 'Öffne „Modellkonfiguration“ → „Hauptmodell“: gespeicherten Anbieter und ein Chat-Modell wählen, speichern, dann „Verbindung testen“. Läuft der Test, ist das Modell einsatzbereit; Ausweich-, Embedding- und Sprachmodelle können warten.',
      action: 'Hauptmodell wählen',
    },
    game: {
      title: 'Erstes Spiel erstellen und handeln',
      hint: 'Zurück zur „Übersicht“, dort „Neues Abenteuer starten“: Welt und Regeln wählen, Figur anlegen, dann kann es losgehen. Beschreibe im Spiel deine Aktion, zum Beispiel „Ich stoße die Tavernentür auf und schaue hinein“.',
      action: 'Spiel erstellen',
    },
  },
}

const ru: SetupChecklistCopy = {
  kicker: 'Первая настройка',
  title: 'Сначала настройте модель, потом начинайте игру',
  subtitle: 'Три шага: добавить провайдера, выбрать основную модель, создать игру.',
  progress: 'Готово {done}/{total}',
  expand: 'Открыть список',
  collapse: 'Свернуть',
  retry: 'Повторить',
  loadError: 'Не удалось прочитать настройки',
  states: { done: 'Готово', current: 'Следующий шаг', todo: 'Не сделано' },
  steps: {
    provider: {
      title: 'Добавьте AI-провайдера',
      hint: 'Откройте «Интерфейсы моделей» → «AI-провайдеры» → «Добавить провайдера». Имя любое, в адрес вставьте базовый URL провайдера (обычно заканчивается на /v1), выберите формат (совместимый с OpenAI или Anthropic) и укажите API-ключ. После сохранения нажмите «Получить список моделей». Локальному провайдеру ключ не нужен.',
      action: 'Добавить провайдера',
    },
    model: {
      title: 'Выберите и сохраните основную модель',
      hint: 'Откройте «Настройку моделей» → «Основная модель»: выберите сохранённого провайдера и модель для диалога, сохраните и нажмите «Проверить подключение». Если тест прошёл, модель готова; резервные, векторные и голосовые модели можно настроить позже.',
      action: 'Выбрать модель',
    },
    game: {
      title: 'Создайте первую игру и действуйте',
      hint: 'Вернитесь в «Обзор» и нажмите «Начать новое приключение», выберите мир и правила, создайте персонажа — можно играть. В игре опишите действие в поле ввода, например «Я толкаю дверь таверны и заглядываю внутрь».',
      action: 'Создать игру',
    },
  },
}

const values: Record<Locale, SetupChecklistCopy> = {
  'zh-CN': zhCN,
  en,
  ja,
  de,
  ru,
}

export function setupChecklistCopy(locale: string): SetupChecklistCopy {
  return values[(locale in values ? locale : 'en') as Locale]
}