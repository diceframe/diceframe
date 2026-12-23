# Ruleset runtime conformance runner (contract v1 draft)

面向 `ruleset-runtime` 规则包作者的独立一致性套件：只依赖 Python 标准库，
不需要安装宿主或导入 `src`，规则包用自己的运行时进程即可自证。

所遵循的契约仍处于 **v1 草案**阶段，分类与不变式来源见
[`docs/rulesets/CONTRACT_LEDGER.md`](../../docs/rulesets/CONTRACT_LEDGER.md) 的
§2、§4、§8。

## 用法

```bash
# 用包内 plugin.json 的 entrypoint 启动运行时，自动读取 contributes.rules 里的首个规则模板
python tools/ruleset_conformance/runner.py \
  --manifest tools/ruleset_conformance/reference_pack/plugin.json

# 显式指定命令与规则模板；--json 输出机器可读报告
python tools/ruleset_conformance/runner.py \
  --manifest path/to/plugin.json \
  --command "{python} runtime/server.py" \
  --rule path/to/rules/main.json --json
```

- `--manifest` 提供 `ruleset_runtime` 声明（`runtime_id`、`runtime_version`、
  `contract_version`、`capabilities`）与默认 `entrypoint`/规则模板；
  未提供 manifest 时按完整 v1 核心契约断言身份与能力。
- `--cwd` 默认是 manifest 所在目录（插件包根目录）；`{python}` 展开为当前
  解释器，`{plugin_dir}` 展开为 manifest 目录。
- `--draft` / `--intent` 可覆盖角色草稿与意图夹具。
- 退出码：`0` 全部通过（允许按能力声明跳过）、`1` 有检查失败、`2` 启动或
  输入配置错误。

## 检查项

| 检查 ID | 断言 |
| --- | --- |
| `protocol.describe_experience` | `describe_experience` 返回对象，响应回显 `request_id` |
| `protocol.rejects_unknown_operation` | 未知操作返回 `ok: false` 与错误信息，进程仍可继续服务 |
| `identity.game_binding` | 声明 `versioned_state` 时 `game_binding` 给出完整绑定字段，身份与 manifest 一致，`contract_version`（若返回）与声明一致 |
| `projection.gameplay_view` / `projection.build_llm_view` | 两个投影操作返回对象 |
| `determinism.same_process` | 相同请求重复调用结果一致 |
| `determinism.restart` | 重启进程后读操作结果不变（运行时不得持有隐藏跨请求状态） |
| `capabilities.sequential` | 声明 `sequential_checks` / `composite_action` 时 `validate_sequential_plan` 返回对象 |
| `capabilities.narrative_checks` | 声明 `narrative_checks` 时 `resolve_narrative_checks` 返回列表 |
| `capabilities.automatic_intents` | 声明 `automatic_intents` 时 `next_automatic_intent` 返回对象或 `null` |
| `intent.event_batch_lifecycle` | 声明 `authoritative_intents` 时：`available_intents` → `resolve_intent` 产出 `event_batch` → `apply_event_batch` 首次 `applied: true`、重放 `applied: false, replayed: true` → 投影仍可用 |
| `state.migrate_state` | `migrate_state` 返回对象 |

套件**不**校验规则数值、内容数据或具体规则语义；那属于规则包自己的测试。
本套件也不替代宿主侧的事务、回执账本、超时与绑定校验测试。

## 参考最小运行时

`reference_pack/` 是一个可安装的 `ruleset-runtime` 插件包示例，也是套件的默认
验收对象：

- 全操作只依赖请求 payload 中的实例状态，不持有跨请求状态；
- `apply_event_batch` 校验 `expected_version` 递增并按 `batch_id` 拒绝重复应用；
- 规则模板 `rules/reference_minimal.json` 绑定 `reference:minimal`。

它不包含任何具体规则集内容，只用于证明契约形状可被包外实现。
