---
name: df-content-author
description: 用本仓库 `df_content` CLI 把内容想法或用户本地有权使用的 Foundry 结构化 JSON 草稿做成 DiceFrame 内容包（.dfplugin），支持原生条目、Patch、自定义 kind、世界书、声明式 views 与 Rust WASM 机制沙箱包。当用户要求创作/迁移 D&D 条目、修改原记录、生成机制 WASM 包、从 Foundry 导出 JSON 转草稿或运行 df_content 校验打包时使用。触发词：df_content、内容包作者、Foundry 转插件、Plan 校验、doctor、WASM 机制包。
---

# df_content：内容包作者与本地 Agent 工作手册

你负责**理解作者意图、写或改 `content.plan.json`、审阅 `extract_report.json`**；`df_content` CLI 负责**机械生成、产品同源校验、Rust 编译、沙箱冒烟和打包**。`doctor` 是唯一的交付闸门。

所有命令都在 diceframe 仓库根目录执行（`python scripts/df_content.py ...`）。工具代码在 `tools/df_content/`，**不调用远端 LLM、不上传任何内容、不读用户正在玩的 `data/` 存档或插件目录**。

## 0. 版权与安全红线（先读，优先级最高）

1. **工具不代做、不分发商业规则书内容**：本仓库与工具链不分发非 SRD 官方扩展/第三方版权内容。你只处理**用户本地已经拥有、且用户确认有权处理**的文件；不要主动去网上下载受版权保护的 compendium、PDF 或数据包。
2. **不绕过 DRM、不解析加密/令牌**：不打开 LevelDB pack 目录，不读取加密参数、访问令牌或授权 cookie，不调用 PDF 解密库。`extract` 只接受本地扁平 `.json` / `.jsonl` / `.ndjson` / `.yaml` 文件。
3. **绝不发明许可证或许可证文本**：
   - `plugin.license` **必填且无默认值**（写明确的 SPDX 标识，如 `CC-BY-4.0`，或作者明确声明的许可证标识；`TODO`/`TBD`/空串一律被 `license_required` 拒绝）。
   - `package` 内的 `LICENSE` 文件只来自作者提供的真实文件字节（`--license-file` 或 Plan 同级真实 `LICENSE` 文件），工具**绝不生成/伪造 LICENSE 正文**。未提供 LICENSE 文件时只给警告并在索引报告中提示，不阻断本地纯数据流程。
   - 注意：产品旧导出接口 `content_pack_export.py` 有静默盖 `CC-BY-NC-4.0` 的默认行为，**本工具链不调用也不继承该默认**。
4. **示例与测试只用纯合成原创词**：编写示例、fixture 和给 Skill 用户的演示时，一律用 `clockwork_owl`、`shard_focus`、`ember_moth` 这类原创虚构名，**不要把商业扩展里的非 SRD 专有名写进 Skill 示例**。示例文件：`example-plan.json`（纯合成、可直接过 `plan-check`）。
5. **源 JSON 里的脚本/宏永远只是数据**：Foundry 文档里的 `Macro`、内嵌 `script`、`<script>` 标签、ActiveEffect/Activity 脚本**绝不执行**，也不会自动转成 WASM guest；它们只被如实记录进 `script_flags` / `skipped` / `unmapped_fields`。

## 1. 工作流与真实命令面

标准顺序（每个环节都走显式 `--work-dir`，放在仓库外或独立临时目录）：

1. **查当前 Plan 契约（动态权威）**：
   `python scripts/df_content.py describe-schema`
   任何时候本手册散文与 `describe-schema` 或产品校验器不一致，**一律以 `describe-schema` 和产品校验器为准**。
2. **（可选）从本地 Foundry 文件生成草稿 Plan**：
   `python scripts/df_content.py extract <本地文件.json|jsonl|yaml> --out <draft.json> [--report <extract_report.json>] [--plugin-id <slug>] [--license <SPDX>]`
   - 默认拒绝覆盖已有输出文件（显式 `--overwrite` 才覆盖输出，**绝不覆盖源输入文件**）；默认报告路径为 `--out` 同目录的 `<out 去后缀文件名>.extract_report.json`（同目录多个草稿互不撞名；显式 `--report` 可指定如 `extract_report.json`）。
   - 产出 `provenance: {"kind": "foundry-extract", "reviewed": false}`。**未审草稿绝不直接打包**：`doctor` 会报 `extract_plan_not_reviewed`，`package` 随之拒绝。`--fix` **永远不会**把 `reviewed` 改成 `true`。
   - 作者（或 Agent 按用户明确确认的核对结果）审完 `unmapped_fields`/`skipped` 并补全必填字段、`plugin.license` 后，**手动**把 `provenance.reviewed` 改为 `true`。
3. **（可选）生成源码工作区**：
   `python scripts/df_content.py scaffold [<plan.json>] --work-dir <工作目录>`
   不带 `plan.json` 时生成纯数据起始工作区；带含 `mechanics` 的 Plan 时额外生成 `mechanics-src/` Rust crate。已有 `content.plan.json` 默认不覆盖（`--overwrite` 显式覆盖）。
4. **结构/产品校验**：`python scripts/df_content.py plan-check <plan.json> [--plugin-dir <外部源包目录> ...]`
   含 `mechanics` 时会在临时目录真编译 Rust guest 再跑产品校验，不要求先 scaffold。
5. **构建目录产物**：`python scripts/df_content.py build <plan.json> --work-dir <工作目录> [--source-dir <crate目录>]`
   - 纯数据 Plan 不触发 Rust；含 `mechanics` 时调本机 `cargo` 编译 `wasm32-unknown-unknown`，把真实 `sha256` 写进包内 `plugin.json`。
   - 构建采用 staging + 目录原子替换：失败的构建**不会破坏上一次成功发布的 `build/<pid>/`**。草稿 Plan（`reviewed: false`）允许 `build` 预览目录，但过不了 `doctor`/`package`。
6. **唯一交付闸门 doctor**：`python scripts/df_content.py doctor <plan.json> --work-dir <工作目录> [--license-file <LICENSE文件>] [--plugin-dir <目录> ...] [--fix]`
   - 跑产品 `validate_module_package`、组合预检、归档安装边界冒烟；有 `mechanics` 时还跑真宿主沙箱 hook + WebAPI `confirm_sandbox` 确认闸 + 合成 DND 战斗 `ruleset_submit_intent` + 幂等重放 + `action_bar` 投影冒烟。
   - `--fix` 只做白名单内机械规范化（补 `schema_version`/`minimum_version` 等显式默认值、补跨包 `requires_plugins` 项、补 `patches[].contribution_id`），**绝不改 `license`、`kind`、Patch `operations` 或 `provenance.reviewed`**。
   - 每次运行（包括失败）都会覆盖写入 `<work-dir>/doctor.json`；`doctor.json` 绑定 Plan 摘要与包目录摘要。改完 Plan 或包内文件后必须重跑 `doctor`。
   - 单独跑冒烟（不替代 doctor 落盘语义时可配合查看）：`python scripts/df_content.py smoke <plan.json> --work-dir <工作目录>`（写 `smoke_report.json`）。
7. **打包 `.dfplugin`**：
   `python scripts/df_content.py package <plan.json> --work-dir <工作目录> [-o <输出.dfplugin>] [--overwrite]`
   仅当最新 `doctor.json` 为 `ok: true` 且 Plan 摘要、`build/<pid>` 目录摘要都未变时才打包；打包后还会跑产品 `validate_package_archive`，失败会立即删除刚生成的坏包。默认拒绝覆盖已有 zip。

## 2. 权威文档锚点（不要背字段表，查这里）

引用主仓文档（在 `main` 分支上）时按以下**真实章节标题**定位；本工具分支基座若早于 #1558，本地分支上的指南标题可能还是旧版，以 `main` 上标题和 `describe-schema` 为准：

- `docs/plugins/EXTENDING_CN.md`（#1558 重写版）：
  - `## A. 内容包` 下：`### 跑通第一个包`、`### 按需填写清单`、`### 查一个怪物需要哪些字段`、`### 给包增加新能力`、`### 给遗物添加数据 · kind: "content"`、`### 把遗物显示在角色栏 · kind: "views"`、`### 让玩家执行动作 · kind: "mechanics"`
  - Patch 与组合：`### 新增变体还是修改原记录`（含 `#### 为什么预览拒绝安装`）、`### 怎么写版本要求`
  - 锁档与热更：`### 更新内容包后，为什么存档变成了只读？`（含 `#### 主持人如何确认改用新版`）
- `docs/plugins/MECHANICS_ABI_CN.md`（ABI v1）：
  - `## 2. 清单声明`、`## 4. 数据编码`、`## 5. Guest 二进制与内存约定`、`## 6. 请求信封与 hook`（`6.1`–`6.5`）、`## 7. 状态`、`## 8. Effect 信封`、`## 9. RNG`、`## 10. 预算与上限`、`## 11. 幂等、重放与事务`

补充速查笔记见 `references/authoring-notes.md`；工具错误码/警告/索引提示完整对照表见 `references/error-codes.md`（由测试与源码 AST 校验双向一致）。宿主产品校验器返回的产品 token（如 `definition_patch_*`）与沙箱运行时 token 不在该工具字面量表内时，以 `MECHANICS_ABI_CN.md` §12 诊断码与主仓 `EXTENDING_CN.md` 说明为准。
