# 创作工坊 Agent 改造方案：稿件层（Manuscript Layer）

- 状态：草案（待评审）
- 日期：2026-11-30
- 涉及模块：`src/creator/`、`src/adventures/script_import.py`、`src/webui/services/assistant_*`、`frontend-v2/src/features/creator/`
- 不涉及：DiceFrame 之外的产品形态、dsh 底座迁移（见文末「明确不做」）

## 一、现状与根因

工坊现在的模型是：Agent 直接编辑插件包（`plugin.json` + `adventures/<dir>/content/*.json`）。

这条路有三个结构性后果：

1. **编辑编译产物。** Agent 每次写入都要「先读全文 → 全量替换」，因为 `creator_project_update` 的契约是整文件替换。模型最不擅长的正是「无损重写整个文件」。
2. **读取放大。** 空工程或未变更工程索引不变，重复读取触发空转检测（`CreatorReadProgress`），表现为「已暂停」死循环。2026-11-30 的 PR #925 已缓解（先提示后暂停），但那是症状。
3. **交互是工具日志，不是作品。** 右栏是 JSON 文件编辑器和「高级编辑」，聊天区刷满「读取工程文件」。用户看到的不是稿子。

**平台其实已经会读小说**：`src/adventures/script_import.py:20` 的 `parse_script` 接受 Markdown，`##` 为章、`###` 为场景、`GM:` 为备注，产出 adventure graph v2（`adventure.json` / `manifest.json` / `locales/...`）。工坊却没有用它。

## 二、目标形态

四个体验支柱，对应「像 agent 产物」：

| 支柱 | 具体表现 |
|---|---|
| 制品为中心 | 中栏是稿子与行级 diff，不是聊天记录 |
| 任务式自主 | 一句目标 → 计划卡 → 连续执行 → 变更清单；不是每步一问 |
| 可审阅 | 每处改动可采纳/改写/忽略，冲突显式报告 |
| 可回滚 | 任意一次任务可整体撤销到上一版本 |

## 三、架构

### 3.1 工程文件布局（新工程）

```
plugin.json                 # 包元数据，Agent 很少改
manuscript/
  vol-1/
    01-码头夜谈.md
    02-修船厂/
      2.1-线人.md
bible/                      # 可选，P2
  characters.md
```

- **工程内不存编译产物。** JSON 只在构建时生成，不进入 `files`，从结构上杜绝「Agent 改 JSON」。
- `plugin.json` 保留原契约（`creator/projects.py` 的 `validate` 依赖它）。

### 3.2 编译契约

新增 `src/creator/manuscript.py`：

```python
def compile_project(files: dict[str, str]) -> CompileResult
# CompileResult: {ok, files: {pack 路径: 内容}, warnings, references}
```

规则：

1. 逐个 `manuscript/**/*.md` 调 `parse_script(text.encode('utf-8'), f'{stem}.md', runtime_requirement, locale)`（与 `prepare_text_adventure` 的调用方式一致）。
2. 输出映射到 `adventures/<directory_id>/`：`adventure.json`、`manifest.json`、`locales/<locale>/adventure.json`（与 `AdventureBundleLoader._entities` 的根布局一致）。
3. 同名 `directory_id` 冲突 → fail closed，报错不合并。
4. 编译结果与 `plugin.json` 合并后，走**现有** `CreatorProjectStore.build()`；`package_check` 校验不变。
5. 编译是纯函数，同输入同输出（构建回执的确定性依赖这一点）。

### 3.3 工具面

| 工具 | 状态 | 说明 |
|---|---|---|
| `creator_project_read_file` | 保留 | 读取稿件区间，沿用 `file_hash`/`revision` 契约 |
| `creator_manuscript_create` | 新增 | 新建稿件的整文件写入（仅新路径） |
| `creator_manuscript_patch` | 新增 | `{path, file_hash, edits:[{start,end,replacement}]}` 区间替换，一次调用一个原子 revision |
| `creator_project_compile` | 新增 | dry-run 编译，返回 warnings/references，不落盘 |
| `creator_project_update` | 收窄 | 只允许非 `manuscript/` 路径；稿件路径直接拒绝，错误里指向 `manuscript_patch` |

`manuscript_patch` 必须带 `file_hash`：不匹配即拒绝并返回当前 hash，沿用现有「先读再写」的安全契约，但代价从「读全文」降到「读目标区间」。

**归属**：新工具放新文件 `src/webui/services/assistant_creator_manuscript_tools.py`，不继续堆进 `assistant_agent.py`（1268 行）。

### 3.4 审批模型

复用现有授权机制（`assistant_authorization.py` 的 `permits`，`grant['mode'] == 'task'`）：

- 任务开始时一次授权：「允许本轮修改稿件」。授权内 `manuscript_patch/create` 标记为 `automatic`，不再逐个弹审批。
- **仍需逐次确认**的：`creator_project_update`（元数据）、build、submission。
- 每个任务记录 `checkpoint`（受影响文件的旧内容），支持「撤销本轮」。

预期效果：一次「扩写本章」= 1 次授权，而不是每场景 1 次。

### 3.5 前端

`CreatorStudioView.vue` 改为三栏壳，新组件放 `frontend-v2/src/features/creator/manuscript/`：

| 组件 | 职责 | 预估 |
|---|---|---|
| `ManuscriptTree.vue` | 标题解析成章/场景树，点击定位 | ~250 行 |
| `ManuscriptReader.vue` | 阅读视图，挂 diff 层 | ~300 行 |
| `DiffBlock.vue` | 行级 diff + 采纳/改写/忽略 | ~200 行 |
| `ManuscriptEditor.vue` | v1 用等宽 textarea + 预览，不引入富文本 | ~200 行 |
| `TaskRail.vue` | 任务进度、待确认项、撤销 | ~200 行 |

- 结构树由 Markdown 标题生成，不引入新数据模型。
- 「读取工程文件 详情」这类工具行折叠成一行「参考 N 个文件」。
- 依赖只加 `diff`（行级算法）；不引入 TipTap/Monaco。

合计前端约 1,200–1,500 行，后端约 800–1,200 行。

## 四、分阶段

### P0：稿件层打通（1.5–2 周）

- `compile_project` + `creator_project_compile`
- `manuscript_create/patch` + `creator_project_update` 收窄
- 任务级授权
- 前端：树 + 阅读 + diff + 编辑器（最小版）
- 新工程模板：三幕大纲 + 空白章文件

**验收**

- 空工程到「第一章第一场成稿」≤ 3 次模型调用，无暂停。
- 一次扩写任务只需 1 次授权。
- `build` 产出与手工放置 JSON 的包在 `package_check` 上等价。
- `-k creator` 全绿；新增编译、patch 冲突、撤销用例。

### P1：任务感（约 1 周）

- 计划卡（开工前列出将写/改的章节）、变更清单
- 长任务可中断续写；checkpoint 撤销
- 工具日志折叠、进度条

### P2：结构与生态（按需）

- `bible/` 人物/地点卡片，从稿件引用抽取
- 富文本编辑器替换 textarea
- MCP server：把稿件与工程工具按 MCP 暴露，供外部 agent 使用（不改变主体验）

## 五、兼容与迁移

- 现有 JSON 工程标记 `layout: 'pack'`，**继续走旧路径**，不自动迁移（migration correctness > completeness）。
- 新工程默认 `layout: 'manuscript'`。
- 反向迁移（pack → manuscript）只做显式的、用户确认的 `creator_manuscript_import`，放在 P2；未实现前，稿件工具对 pack 工程直接拒绝并给出说明。
- `plugin.json`、`.dfplugin` 打包、`package_check` 契约不变。

## 六、测试

按 `docs/ENGINEERING_RULES.md` §15：

- 编译器：单章/多章/重复 id/空稿件/非 UTF-8 → 明确错误；确定性（同输入同 sha256）。
- patch：`file_hash` 不匹配、区间越界、revision 过期 → 拒绝且不落盘。
- 授权：任务模式内免审批，任务外仍审批；build/submission 永远审批。
- 回滚：撤销后 `revision` 递增、内容与 checkpoint 一致。
- 兼容：pack 工程调用稿件工具被拒绝，旧路径行为不变。
- 前端：树结构解析、diff 渲染、采纳/忽略交互的单测。

## 七、风险

| 风险 | 对策 |
|---|---|
| `parse_script` 目前把散文压进 scene description，结构表达力有限 | 编译器作为独立模块 + 版本化契约；先按现状编译，后续再扩展 md 语法 |
| 并发编辑同一稿件 | `file_hash` + `expected_revision` 双重校验，冲突报错不自动合并 |
| 多语言稿件 | P0 单 locale；`locales/` 映射预留，P2 再支持 |
| 前端 diff 性能 | 按场景分块渲染，单块超过阈值走折叠 |

## 八、明确不做

- **不做 dsh 底座迁移。** 它是进程级 runtime，替换等于重写会话/审批/事件流，且 preview 会 break；本方案的 MCP 输出（P2）保留了未来接入的口子。
- **不做实体工具（章节/NPC 的 upsert）。** 先在稿件层验证需求，P2 再按实际痛点决定。
- **不做富文本 v1。** 行级 Markdown 编辑的模型成功率最高，先拿它换体验。

## 九、工时

| 阶段 | 后端 | 前端 | 合计 |
|---|---|---|---|
| P0 | 3–5 天 | 5–7 天 | 1.5–2 周 |
| P1 | 2–3 天 | 3–4 天 | 约 1 周 |
| P2 | 按需 | 按需 | 按需 |

代码增量约为现有体量的 3–5%（Python 214k / 前端 96k），且 P0 完成后可删除 `CreatorStudioView` 中的 JSON 文件编辑面板与消息式 diff 相关代码。