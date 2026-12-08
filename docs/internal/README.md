# Internal maintainer documents

简体中文说明：本目录是维护者内部工作区，只有本 README 随公共仓库分发。施工计划、
设计草案、带日期的任务书与核查记录不进入本仓库，也不构成对外契约；维护者之间共享
此类文档请使用独立分支（先例：`docs/dnd2024-s0-specs`）或私有渠道，不要把它们重新
纳入追踪。

`docs/internal/` is a quarantined maintainer workspace:

- Only this README is tracked. Plans, dated design drafts, task specs and review
  records live in maintainer checkouts and private channels only; the rest of
  this directory is untracked via `.gitignore` (`docs/internal/*`).
- These documents describe **local, possibly unreleased** work. Branch names,
  PR ordering, token/step budgets and unfinished boundaries are internal
  coordination details, not product announcements or release commitments.
- Nothing here is a public contract. The [architecture documents](../ARCHITECTURE_EN.md),
  [engineering rules](../ENGINEERING_RULES.md), [accepted ADRs](../adr/README.md)
  and the content/plugin contracts under `docs/` remain the only authoritative
  references.
- Do not link internal documents from player-facing guides, the website or the
  public documentation repository (`diceframe-content`), and do not present an
  unmerged feature they describe as available.
- To share maintainer-only specs across machines, use a dedicated branch
  (precedent: `docs/dnd2024-s0-specs`) or a private repository; do not re-track
  files under this directory.
