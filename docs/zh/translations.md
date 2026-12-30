# 翻译维护

[English](../en/translations.md) | 简体中文

DiceFrame 官方维护**英语和简体中文**界面及文档。**开发功能 PR 时只需接入 i18n 并提供你熟悉的那一种核心语言（`zh-CN` 或 `en`）即可通过 CI**，不必为了过检查而强行机翻不熟悉的语言；中英 100% 键对齐在正式发版门禁（`--strict`）统一收口。集中式社区译文仍以英语为来源核对指纹。

日语、德语和俄语是现有的**社区翻译**，继续保留选择入口，但覆盖程度和后续翻译由对应语言的志愿维护者负责。贡献一个语言不会把长期翻译义务转交给项目负责人；过去贡献过译文也不等于被自动指定为永久维护者。

## 语言维护概览

官方维护英语和简体中文界面及文档。日语、德语和俄语保留为社区翻译，后续译文由对应语言的志愿维护者负责，贡献一个语言不会让项目负责人承担长期翻译义务。

集中式界面在 `en` 与 `zh-CN` 之间自动双向回退（`zh-CN -> en`、`en -> zh-CN`），社区语言缺失或尚未核对新版英文时按 `locale -> en -> zh-CN` 回退，绝不露出裸键；社区语言可以暂停，同时保留语言 ID、存档和机制。维护状态及贡献流程见[翻译维护](translations.md)。

## 后端意图资源

购买、询价、拒绝购买、免费领取和延期付款等自然语言识别使用稳定的 intent ID，资源位于 `src/engine/intent/locales/<locale>/intents.json`。新增语言应新增资源文件，至少声明当前实现需要的稳定键：

```text
purchase_intent
purchase_decline
purchase_offer
free_purchase
deferred_payment
currency_labels
purchase_target_prefix
purchase_target_connector
purchase_target_suffix
purchase_quantity_classifier
purchase_generic_target
purchase_quantity_word
purchase_balance
```

资源只描述语言触发模式；它不能改变 canonical 币种、金额换算、预算、权限、交易状态或规则机制。经济引擎只消费稳定 intent ID，不得把翻译后的 display name 当作 identity。缺失语言资源时，解析器按 locale → 英语 → 简体中文回退；缺失资源不得让系统猜测价格或放行免费物品。

每个新增语言必须通过 intent 资源契约测试、UTF-8 校验和相关经济回归测试。新增语言不应修改 `src/engine/economy.py` 或交易结算逻辑；如果必须改业务代码，说明资源契约没有覆盖新的语言语义，应先补稳定 intent ID 或资源字段。

经济边界提示和经济 planner 补扫提示位于同目录的 `messages.json`，稳定键包括 `unbacked_payment_notice`、`unbacked_purchase_notice`、`unpriced_purchase_notice`、`pending_decision_notice` 和 `economy_repair_prompt`。新增语言必须同时提供这些消息资源；缺失资源按 locale → 英语 → 简体中文回退。

报价语义不依赖翻译后的关键词作为权威。结构化报价可携带 `evidence` 原文证据，服务端校验证据是否来自可信玩家行动或 GM 叙事；无法验证时只保留无价意图，不创建订单。

## 前端语言目录（V3 默认前端与 V2 冻结快照）

默认前端 `frontend-v3/` 使用独立的五语 JSON 目录：`frontend-v3/src/i18n/locales/{zh-CN,en,ja,de,ru}.json`，**禁止**耦合回旧版 `frontend-v2` 的词条。改动 V3 界面文案后需运行：

```bash
cd frontend-v3
npm run check               # PR 门禁：typecheck、lint、test、locales:check（任一核心语存在即过）与 audit:ui
npm run locales:missing     # 列出当前待补齐的 en / zh-CN 缺译键
npm run locales:check:strict # 发版前严格门禁：要求 zh-CN 与 en 100% 键对齐
```

旧版 `frontend-v2/` 已作为 `/legacy/` 兼容快照冻结，仅在维护必要修复时更新下方所列的 `frontend-v2/src/i18n/` 与 `source-review.json`。

## 状态与回退

`src/localization/registry.json` 登记语言层级 `core` / `community`、状态 `active` / `paused` 及本人同意登记的维护者。社区维护者列表为空表示欢迎志愿者接手，现有目录暂作为已接受基线继续启用。新增社区语言需要志愿维护者、回退验证和接入 PR。

集中式界面缺失的键按 `zh-CN -> en`、`en -> zh-CN`、`社区语 -> en -> zh-CN` 自动回退。V3 社区译文对应的英文来源指纹保存在 `frontend-v3/src/i18n/source-review.json`；英文改动后，旧译文不再覆盖新版英文，直到志愿者核对并更新该键。正式发版要求 `zh-CN` 与 `en` 100% 齐平（由 `release.yml` 与 `release-ui-bundle.yml` 强制拦截），但不等待所有社区语言翻译完整。

无法确认持续维护或文案正确性时，将社区语言设为 `paused`：界面语言选择器不再提供它，已有界面偏好显示英文。游戏、内容、筛选和存档仍识别原语言 ID；重新启用后恢复已核对的译文。暂停不重命名内容、不转换机制，也不修改用户要求的 AI GM 叙事语言。

来源指纹覆盖集中式前端目录，包括嵌套 API 错误。共享后端文案、字段 helper 和内容 overlay 遵守暂停状态并回退英文。其他功能内和后端的译文暂不自动检测语义过时；停止维护时以明确暂停控制回退。这是显示策略，不承诺所有规则内容都有完整译本。

接口错误使用稳定 `error_code`：后端在抛出点用 `error_payload("webui.services.<module>.<key>")` 声明，code 由目录键派生、与文案无关；前端 `apiErrors.<code>` 是社区译文的唯一入口，后端 `webui/errors.<语言>.yml` 只服务没有前端目录的客户端。`ERROR_CODE_MAP`（中文文案到 error_code）已冻结，只减不增；新 code 必须 snake_case。

检定成功等级不使用显示文本做身份。后端 `src/engine/check_verdict.py` 定义稳定 code，显示文本在 `src/localization/locales/engine/check_verdict.<语言>.yml`；前端对应键为 `verdict.<code>`。新增语言只需加资源文件，不得修改机制判断；缺失时回退英文。自定义规则 runtime 可选声明 `verdict_code`（或 `success` 布尔），否则核心只能靠已落盘骰值与精确历史标签识别，识别不了就不启用推骰、幸运抵扣等可选分支，不猜译文。见 [ADR-0015](../adr/0015-backend-localization-contract.md)。

## 社区译文队列

`frontend-v2/src/i18n/community-proposals.json` 存放**机器起草、未经核对**的 `apiErrors.<code>` 草稿（de / ja / ru）。
这些字符串不在语言目录里，也没有登记来源指纹，因此对界面完全无效：`policy.ts` 只放行指纹匹配的社区键，未核对时继续显示英文。
它的唯一用途是让志愿者按条核对，而不是让核心维护者代签。

```bash
cd frontend-v2
npm run locales:queue          # 列出各语言缺哪些 API 错误键、哪些已有草稿，以及接受步骤
```

接受一批草稿的步骤是：逐条核对（必要时改写）→ 把值复制进 `src/i18n/messages/<locale>.ts` 的 `apiErrors` 块 →
只对这些已核对的键运行 `npm run locales:review -- --locale <locale> --keys …`。核对记录只能由读得懂该语言的人登记，
不得为了消除过时提示而批量重签。
## 贡献流程

1. **默认 V3 前端**：修改 `frontend-v3/src/i18n/locales/<locale>.json`（保留插值参数、协议标签与持久化身份），核对社区译文后运行 `npm run locales:review -- --locale de --keys <键名>` 登记本次核对的键，再运行 `npm run check`。缺译的键可以省略。
2. **旧版 V2 兼容快照**（仅维护必要修复时）：修改 `frontend-v2/src/i18n/messages/<locale>.ts`，若英文来源有变化先核对译文再登记已核对键：

   ```bash
   cd frontend-v2
   npm run locales:review -- --locale de --keys scriptImportHint,apiErrors.WORLD_NOT_FOUND
   npm run locales:check
   ```

3. 译文与核对记录一起提交，不要重新生成整份已接受基线来消除过时提示。

官方用户文档只发布英文和简体中文，其他文档翻译可由社区独立维护，不成为核心发布要求。修改显示语言不得悄悄改写对局语言、规则 ID、角色 ID 或数值机制。
