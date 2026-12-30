# Mechanics Demo（合成示例包）

`mechanics-demo` 是一个**全合成**的 `content-pack` 示例，用来演示 DiceFrame 内容机制沙箱（host ABI v1）的最小接入方式。全部由默认拒绝（fail closed）的宿主沙箱执行；包内没有真实规则书内容。

## 它包含什么

```text
mechanics-demo/
├── plugin.json            # content-pack 清单：显式 mechanics 贡献 + mechanics.execute 权限
├── config.schema.json     # enabled 开关（默认关闭）
├── mechanics/
│   ├── demo.wasm          # 提交的编译产物（sha256 固定在 plugin.json）
│   ├── src/demo.wat       # 可读的 WAT 源
│   └── build.py           # 用 wasmtime 从 WAT 重建并核对摘要
├── README_CN.md
└── README_EN.md
```

## 四个 hook 的行为

| hook | 输入 | 返回 |
|---|---|---|
| `derive` | `{"entity": "<ref>"}` | `{"ok": true, "derived": {"strike_bonus": 2}}` → 宿主投影为 `module:mechanics-demo:demo-mechanics.strike_bonus = 2` |
| `available_actions` | `{"scope": "actor"}` | 提供动作 `strike`（`intent_schema` 要求 `target` 字符串）→ 宿主投影为 `module:mechanics-demo:demo-mechanics.strike` |
| `resolve` | `{"intent": {"type": "mechanics.action", "action": "module:mechanics-demo:demo-mechanics.strike", "params": {"target": "<目标 ref>"}}}` | 读取 `params.target` 作为目标 ref（例如战斗中的 `"enemy:<敌人 id>"`），调用一次 `df.rng_i32(1, 6)`（宿主记录回执），返回一条 `deal_damage` effect（该目标，2 点）与一次 `game` 作用域 state 写入 `{"strikes": 1}`；目标是否存在、是否可见由宿主与规则 runtime 校验 |
| `on_event` | `{"event": {"type": "<event>", "payload": {...}}}` | 写入 `game` 作用域 state `{"events": 1}` |

`derive` / `available_actions` 是只读投影：不写存档、不留 action 记录；`resolve` / `on_event` 是写 hook：经 staged transaction 原子提交，同一 `action_id` 重放直接返回已记录结果。

## 启用流程与信任假设

1. 安装后插件默认 `enabled: false`。
2. 该包带显式 `mechanics` 贡献，风险档为 `sandbox`，更新策略为 `notify`（永不自动更新）。
3. 在插件配置里把 `enabled` 打开并保存时，界面会要求显式确认；服务端要求请求体带 `"confirm_sandbox": true`，否则返回 `mechanics_enable_confirmation_required`。
4. 宿主未安装可选依赖 `wasmtime` 时，启用与执行都会被拒绝（`mechanics_host_unavailable`）。
5. **作者代码只在服务端沙箱内运行**：guest 能看到宿主传入的裁剪快照（`state.canonical`、`state.pack` 与 `input`），不能访问网络、文件或系统时钟，不能直接修改游戏状态，随机数只能经 `df.rng_i32` 由宿主记录并计费。

## 重建与校验

```bash
# 需要可选依赖 wasmtime==51.0.0
python plugins/examples/mechanics-demo/mechanics/build.py          # 只核对：WAT 编译结果 == demo.wasm 且 sha256 匹配
python plugins/examples/mechanics-demo/mechanics/build.py --write  # 修改 WAT 后重建 wasm 并更新 plugin.json 摘要
python scripts/validate_content_module.py plugins/examples/mechanics-demo --json
```

更完整的契约（清单字段、请求/响应闭集、状态与预算上限、18 个诊断码、effect 目标与启用子集）见 `docs/plugins/MECHANICS_ABI_CN.md`。
