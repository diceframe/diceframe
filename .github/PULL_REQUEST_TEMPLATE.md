## Summary / 变更摘要

<!--
What problem does this PR solve? Describe the behavior changes rather than listing every edited file.
这次改动解决什么问题？请描述行为变化，不需要复述所有修改的文件。
-->

## Why / 变更原因

<!--
Why is this change needed? Keep it brief for straightforward bug fixes.
为什么需要这样改？如果是明显的 Bug 修复，可以简短说明。
-->

## Impact / 影响范围

Select only the areas actually affected / 只勾选实际受影响的项目：

- [ ] API / 接口契约
- [ ] Persisted Data / Save / Database / 持久化数据、存档或数据库
- [ ] Migration / 数据迁移
- [ ] Compatibility / Breaking Change / 兼容性或破坏性变更
- [ ] Security / Permission / Privacy / 安全、权限或隐私边界
- [ ] Multiplayer / Actor / Turn Authority / 多人联机、角色或回合权威性
- [ ] Ruleset Mechanics / 规则机制
- [ ] Architecture / Dependency Boundary / 架构或依赖边界
- [ ] Plugin / Content / Extension Contract / 插件、内容或扩展契约
- [ ] UI only / 仅界面改动

## Module / Boundary / 所属模块与边界

<!--
Which feature, service, runtime, or contract does this change primarily belong to?
If touching a known large orchestrator or legacy hotspot:
- Is this a small change within its existing responsibility, or a new independent responsibility?
- If implemented in place temporarily, what is the reason?
Write N/A for pure docs or minor styling tweaks.

这个改动主要属于哪个功能、服务、运行时或契约？
如果修改的是已知大型编排层或历史热点文件：
- 这是原有职责内的小改动，还是新增了一个独立职责？
- 如果暂时原地实现，原因是什么？
纯文档或样式微调可写 N/A。
-->

N/A

## Design / Migration Notes / 设计与迁移说明

<!--
Write N/A for routine bug fixes or small features.
- For architectural changes, briefly describe Current -> Proposed.
- For persisted data or breaking changes, describe the migration, compatibility, version boundary, or explicit rejection strategy.

普通 Bug 修复或小功能可写 N/A。
- 若涉及架构变化，请简述“现状 -> 方案”。
- 若涉及持久化数据或破坏性变更，请说明迁移、兼容、版本边界或明确的拒绝策略。
-->

N/A

## Validation / 验证方式

<!--
List tests actually run or added. Do not claim tests that were not run.
列出实际运行或新增的测试，不要勾选未实际执行的项目。
-->

- [ ] Relevant backend tests / 相关后端测试
- [ ] Relevant frontend tests / 相关前端测试
- [ ] Build / typecheck where applicable / 构建与类型检查（如适用）
- [ ] Architecture / security checks where applicable / 架构与安全检查（如适用）
- [ ] Manual verification where meaningful / 必要的手动验证

## Contract Check / 契约检查

- [ ] User data will not be silently overwritten or lost / 用户数据不会被无意覆盖或丢失
- [ ] Permission and private data boundaries are preserved / 权限与隐私数据边界未退化
- [ ] Legacy references are handled if persisted identity changed / 若修改了持久化标识，已处理旧引用
- [ ] Corresponding tests are updated for critical product contracts (see `docs/ENGINEERING_RULES.md` §15) / 若修改关键产品契约，已更新对应测试（见 `docs/ENGINEERING_RULES.md` §15）
- [ ] `docs/ARCHITECTURE_*.md` is updated if architectural facts changed / 若架构事实发生变化，已更新 `docs/ARCHITECTURE_*.md`

<!--
Leave inapplicable items unchecked. This checklist highlights risk areas rather than requiring every box to be checked.
不适用的项可以保持未勾选；此清单用于提示风险面，不要求每个 PR 全部勾满。
-->
