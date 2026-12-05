import type { Locale } from '@/i18n'

/**
 * First-run "get the basics configured" checklist.
 *
 * The interface tour explains where things live; this copy explains what to
 * type. It names the same labels the settings panes use, so a new user can
 * follow it literally instead of guessing which field matters. Every quoted
 * label must be spelled exactly as the interface shows it in that language.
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
  /** For invited players: joining a host's game needs no model of their own. */
  guest: string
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
  guest: '只想加入好友的对局？玩家不需要配置模型。',
  states: { done: '已完成', current: '下一步', todo: '待完成' },
  steps: {
    provider: {
      title: '添加 AI 服务商',
      hint: '打开「模型接口」→「AI 服务商」→「添加服务商」：名称随意，接口地址填服务商给的基础地址（一般以 /v1 结尾），接口格式按服务商选 OpenAI 兼容或 Anthropic，再填 API Key。点「选择模型」会自动拉取可用模型，点选要用的（或点「添加当前全部」），最后点「保存服务商」。本地服务商可以留空密钥。',
      action: '去添加服务商',
    },
    model: {
      title: '选择并保存主模型',
      hint: '打开「模型配置」→「主模型」：选择刚保存的服务商和一个对话模型，再点「保存模型配置」。想确认模型能通，回到「模型接口」在服务商下方点「测试连接」。备用模型、向量、语音都可以先不管。',
      action: '去选主模型',
    },
    game: {
      title: '创建第一局并提交第一条行动',
      hint: '回到「总览」点「创建新冒险」，选世界和规则、建好角色就能开局。进入游戏后在行动框写下你想做的事，比如「我推开酒馆的门，看看里面有谁」。',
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
  guest: 'Only joining a friend’s game? Players do not need to configure a model.',
  states: { done: 'Done', current: 'Next', todo: 'To do' },
  steps: {
    provider: {
      title: 'Add an AI provider',
      hint: 'Open “Model API” → “AI Providers” → “Add Provider”. Name it anything, paste the base URL from your provider (usually ending in /v1), pick the matching API format (OpenAI-compatible or Anthropic), then enter the API key. “Select models” loads the models the endpoint offers; click the ones you want (or “Add all shown”), then click “Save Providers”. Local providers may leave the key empty.',
      action: 'Add a provider',
    },
    model: {
      title: 'Choose and save the main model',
      hint: 'Open “Model Routing” → “Main model”: select the provider you just saved and a chat model, then click “Save routing”. To confirm the model answers, go back to “Model API” and click “Test Connection” below the provider. Fallback, embedding and speech models can wait.',
      action: 'Choose the main model',
    },
    game: {
      title: 'Create your first game and act',
      hint: 'Go back to “Overview” and click “Create Adventure”, choose a world and ruleset, create a character and the game can begin. In the game, describe what you do in the action box — for example “I push open the tavern door and look inside”.',
      action: 'Create a game',
    },
  },
}

const ja: SetupChecklistCopy = {
  kicker: '初期設定',
  title: 'モデルを準備してから最初のゲームへ',
  subtitle: '3 ステップ：プロバイダー追加 → メインモデル選択 → ゲーム作成。',
  progress: '{done}/{total} 完了',
  expand: 'チェックリストを開く',
  collapse: 'たたむ',
  retry: '再試行',
  loadError: '設定を読み込めませんでした',
  guest: '友人のゲームに参加するだけなら、モデルの設定は不要です。',
  states: { done: '完了', current: '次の手順', todo: '未完了' },
  steps: {
    provider: {
      title: 'AI プロバイダーを追加する',
      hint: '「モデルインターフェース」→「AI プロバイダー」→「プロバイダーを追加」を開きます。名前は任意、接続先にはプロバイダーが指定するベース URL（多くは /v1 で終わる）を入力し、形式は OpenAI 互換か Anthropic を選んで API キーを入れます。「モデルを選択」で利用可能なモデルが自動的に読み込まれるので、使うものをクリック（または「表示中をすべて追加」）してから「プロバイダーを保存」を押します。ローカルのプロバイダーはキーを空にできます。',
      action: 'プロバイダーを追加',
    },
    model: {
      title: 'メインモデルを選んで保存する',
      hint: '「モデル割り当て」→「メインモデル」で、保存したプロバイダーと対話用モデルを選び、「割り当てを保存」を押します。モデルが応答するか確認したいときは、「モデルインターフェース」に戻ってプロバイダーの下にある「接続テスト」を押します。予備モデルやベクトル・音声は後回しで構いません。',
      action: 'メインモデルを選ぶ',
    },
    game: {
      title: '最初のゲームを作って行動する',
      hint: '「概要」に戻って「新しい冒険を作成」を押し、世界とルールを選んでキャラクターを作れば開始できます。ゲーム内の行動欄に「酒場の扉を押し開けて中を見る」のように書いてみましょう。',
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
  guest: 'Du schließt dich nur zu einem Spiel von Freunden hinzu? Als Spieler brauchst du kein Modell.',
  states: { done: 'Fertig', current: 'Nächster Schritt', todo: 'Offen' },
  steps: {
    provider: {
      title: 'KI-Anbieter hinzufügen',
      hint: 'Öffne „Modell-API“ → „KI-Anbieter“ → „Anbieter hinzufügen“. Der Name ist frei, als Adresse kommt die Basis-URL des Anbieters (meist mit /v1), das Format passt du an (OpenAI-kompatibel oder Anthropic), dann den API-Schlüssel eintragen. „Modelle auswählen“ lädt die verfügbaren Modelle automatisch; klicke die gewünschten an (oder „Alle angezeigten hinzufügen“) und speichere mit „Anbieter speichern“. Lokale Anbieter dürfen ohne Schlüssel bleiben.',
      action: 'Anbieter hinzufügen',
    },
    model: {
      title: 'Hauptmodell wählen und speichern',
      hint: 'Öffne „Modell-Routing“ → „Hauptmodell“: gespeicherten Anbieter und ein Chat-Modell wählen, dann „Routing speichern“. Ob das Modell antwortet, prüfst du unter „Modell-API“ mit „Verbindung testen“ unterhalb des Anbieters. Ausweich-, Embedding- und Sprachmodelle können warten.',
      action: 'Hauptmodell wählen',
    },
    game: {
      title: 'Erstes Spiel erstellen und handeln',
      hint: 'Zurück zur „Übersicht“, dort „Abenteuer erstellen“: Welt und Regeln wählen, Figur anlegen, dann kann es losgehen. Beschreibe im Spiel deine Aktion, zum Beispiel „Ich stoße die Tavernentür auf und schaue hinein“.',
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
  guest: 'Присоединяетесь к игре друга? Игроку настраивать модель не нужно.',
  states: { done: 'Готово', current: 'Следующий шаг', todo: 'Не сделано' },
  steps: {
    provider: {
      title: 'Добавьте провайдера ИИ',
      hint: 'Откройте «API моделей» → «Провайдеры ИИ» → «Добавить провайдера». Имя любое, в адрес вставьте базовый URL провайдера (обычно заканчивается на /v1), выберите формат (совместимый с OpenAI или Anthropic) и укажите API-ключ. «Выбрать модели» автоматически загружает доступные модели: отметьте нужные (или нажмите «Добавить все показанные») и нажмите «Сохранить провайдеров». Локальному провайдеру ключ не нужен.',
      action: 'Добавить провайдера',
    },
    model: {
      title: 'Выберите и сохраните основную модель',
      hint: 'Откройте «Маршрутизация моделей» → «Основная модель»: выберите сохранённого провайдера и модель для диалога, затем нажмите «Сохранить маршрутизацию». Проверить, отвечает ли модель, можно в разделе «API моделей» кнопкой «Проверить подключение» под провайдером. Резервные, векторные и голосовые модели можно настроить позже.',
      action: 'Выбрать модель',
    },
    game: {
      title: 'Создайте первую игру и действуйте',
      hint: 'Вернитесь в «Обзор» и нажмите «Создать приключение», выберите мир и правила, создайте персонажа — можно играть. В игре опишите действие в поле ввода, например «Я толкаю дверь таверны и заглядываю внутрь».',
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
