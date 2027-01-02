"""Inventory generator for the ruleset runtime contract ledger.

The ledger in ``docs/rulesets/CONTRACT_LEDGER.md`` records which interfaces
count as ruleset-contract candidates.  Its appendix is generated from the
source tree so the inventory cannot silently drift: run this script after
changing ``src/rulesets/contracts.py``, ``remote_adapter.py``, the capability
dataclass, or when a core module starts importing ``src.rulesets.dnd2024``.

Read-only by default; ``--write`` updates only the block between the two
markers in the ledger document.
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC_PATH = Path("docs/rulesets/CONTRACT_LEDGER.md")
BEGIN_MARKER = "<!-- BEGIN GENERATED INVENTORY -->"
END_MARKER = "<!-- END GENERATED INVENTORY -->"

# Reviewed classification.  Every Protocol in contracts.py must appear here:
# the architecture test fails on unknown or unclassified protocols so adding a
# new Protocol forces an explicit ledger decision.
PROTOCOL_GROUPS: dict[str, str] = {
    # v1 core candidates: every professional runtime is expected to implement
    # these; the set is frozen only after the conformance suite proves it.
    "RulesetRuntime": "core-v1",
    "VersionedStateRuntime": "core-v1",
    "AdventureBindingMigrationRuntime": "core-v1",
    # Optional extensions grouped by family; each is capability-gated or only
    # called when implemented, and stays out of the v1 mandatory surface.
    "AuthoritativeIntentHooks": "extension/session",
    "SequentialActionRuntime": "extension/session",
    "AutomaticIntentRuntime": "extension/session",
    "HostedIntentChoiceRuntime": "extension/session",
    "GameDetailProjectionRuntime": "extension/session",
    "IntentResultProjectionRuntime": "extension/session",
    "PublicTimelineProjectionRuntime": "extension/session",
    "CombatNarrativeRuntime": "extension/session",
    "DecisionPointRuntime": "extension/decision",
    "DecisionChoiceRuntime": "extension/decision",
    "DecisionContextRuntime": "extension/decision",
    "DecisionOutcomeRuntime": "extension/decision",
    "DecisionTurnControlRuntime": "extension/decision",
    "DecisionRoutingRuntime": "extension/decision",
    "EncounterObjectiveRuntime": "extension/decision",
    "DecisionFallbackPolicy": "extension/decision",
    "NarrativeHealthRuntime": "extension/narrative",
    "NarrativeStatePolicyRuntime": "extension/narrative",
    "NarrativeCombatSignalRuntime": "extension/narrative",
    "NarrativeCheckPolicyRuntime": "extension/narrative",
    "NarrativeCheckResolverRuntime": "extension/narrative",
    "NarrativeAdvancementRuntime": "extension/narrative",
    "NarrativeDirectorRuntime": "extension/narrative",
    "NarrativeDirectorAutomationRuntime": "extension/narrative",
    "NarrativeDirectorPlanningRuntime": "extension/narrative",
    "NarrativeProfileRuntime": "extension/narrative",
    "TemporaryEncounterPlannerRuntime": "extension/narrative",
    "CharacterStateReconciliationRuntime": "extension/character",
    "CharacterAdjustmentRefreshRuntime": "extension/character",
    "CharacterItemPreparationRuntime": "extension/character",
    "CharacterItemReferenceRuntime": "extension/character",
    "CharacterItemConditionRuntime": "extension/character",
    "CharacterWorkbenchRuntime": "extension/character",
    "CharacterRevivalRuntime": "extension/character",
    "CharacterDeathStateRuntime": "extension/character",
    "LiveAdvancementPolicyRuntime": "extension/character",
    "LiveAdvancementTransactionRuntime": "extension/character",
    "PlayerJoinRuntime": "extension/character",
    "RunFinaleRuntime": "extension/turn",
    "CurrentSceneRuntime": "extension/turn",
    "CheckModePolicyRuntime": "extension/turn",
    "RunLifecycleRuntime": "extension/turn",
}

# Capability bits that gate a protocol explicitly.  Protocols without an entry
# are called whenever the runtime implements them (presence-gated), or are part
# of the v1 core surface.
CAPABILITY_GATES: dict[str, str] = {
    "VersionedStateRuntime": "versioned_state",
    "AuthoritativeIntentHooks": "authoritative_intents",
    "SequentialActionRuntime": "sequential_checks / composite_action",
    "AutomaticIntentRuntime": "automatic_intents",
    "NarrativeCheckResolverRuntime": "narrative_checks",
    "CharacterWorkbenchRuntime": "character_workbench",
}


@dataclass(frozen=True)
class ProtocolInfo:
    name: str
    methods: tuple[str, ...]
    attributes: tuple[str, ...]


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


def _is_protocol(node: ast.ClassDef) -> bool:
    return any(
        (isinstance(base, ast.Name) and base.id == "Protocol")
        or (isinstance(base, ast.Attribute) and base.attr == "Protocol")
        for base in node.bases
    )


def scan_protocols(root: Path) -> list[ProtocolInfo]:
    tree = _parse(root / "src/rulesets/contracts.py")
    protocols: list[ProtocolInfo] = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or not _is_protocol(node):
            continue
        methods: list[str] = []
        attributes: list[str] = []
        for child in node.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                methods.append(child.name)
            elif isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
                attributes.append(child.target.id)
        protocols.append(ProtocolInfo(node.name, tuple(methods), tuple(attributes)))
    return protocols


def scan_contract_dataclasses(root: Path) -> list[str]:
    tree = _parse(root / "src/rulesets/contracts.py")
    names: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and not _is_protocol(node):
            names.append(node.name)
    return names


def scan_capabilities(root: Path) -> list[tuple[str, str]]:
    tree = _parse(root / "src/rulesets/contracts.py")
    fields: list[tuple[str, str]] = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or node.name != "RulesetCapabilities":
            continue
        for child in node.body:
            if isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
                default = ast.unparse(child.value) if child.value is not None else "?"
                fields.append((child.target.id, default))
    return fields


def _defined_methods(paths: list[Path]) -> set[str]:
    methods: set[str] = set()
    for path in paths:
        tree = _parse(path)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                methods.add(node.name)
    return methods


def scan_remote_operations(root: Path) -> list[str]:
    tree = _parse(root / "src/rulesets/remote_adapter.py")
    operations: list[str] = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or node.name != "RemoteRulesetRuntimeAdapter":
            continue
        for child in node.body:
            if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            calls_rpc = any(
                isinstance(sub, ast.Call)
                and isinstance(sub.func, ast.Attribute)
                and sub.func.attr == "_call"
                and isinstance(sub.func.value, ast.Name)
                and sub.func.value.id == "self"
                for sub in ast.walk(child)
            )
            if calls_rpc:
                operations.append(child.name)
    return operations


def scan_dnd_imports(root: Path) -> list[tuple[str, tuple[str, ...]]]:
    """Core files (outside the in-tree runtime) that import dnd2024 code."""

    results: list[tuple[str, tuple[str, ...]]] = []
    for path in sorted((root / "src").rglob("*.py")):
        relative = _relative(root, path)
        if relative.startswith("src/rulesets/dnd2024/"):
            continue
        tree = _parse(path)
        targets: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "dnd2024" in alias.name:
                        targets.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                for alias in node.names:
                    if "dnd2024" in module:
                        targets.add(f"{module}.{alias.name}")
                    elif "dnd2024" in alias.name:
                        targets.add(f"{module}.{alias.name}".lstrip("."))
        if targets:
            results.append((relative, tuple(sorted(targets))))
    return results


def render_inventory(root: Path) -> str:
    protocols = scan_protocols(root)
    dataclasses_ = scan_contract_dataclasses(root)
    capabilities = scan_capabilities(root)
    operations = scan_remote_operations(root)
    imports = scan_dnd_imports(root)

    dnd_methods = _defined_methods(sorted((root / "src/rulesets/dnd2024").rglob("*.py")))
    legacy_methods = _defined_methods([root / "src/rulesets/legacy_adapter.py"])
    remote_methods = _defined_methods([root / "src/rulesets/remote_adapter.py"])

    def coverage(methods: tuple[str, ...], defined: set[str]) -> str:
        hit = sum(1 for method in methods if method in defined)
        return f"{hit}/{len(methods)}" if hit else "—"

    lines: list[str] = []
    lines.append("### 数量快照（自动生成）")
    lines.append("")
    total_methods = sum(len(protocol.methods) for protocol in protocols)
    lines.append(f"- `contracts.py` 类：{len(protocols) + len(dataclasses_)} 个，其中 Protocol {len(protocols)} 个（方法合计 {total_methods} 个），dataclass {len(dataclasses_)} 个（{'、'.join(dataclasses_)}）")
    lines.append(f"- `RulesetCapabilities` 字段：{len(capabilities)} 个")
    lines.append(f"- `RemoteRulesetRuntimeAdapter` JSON RPC operation：{len(operations)} 个")
    lines.append(f"- 核心源码直接 import dnd2024 的文件：{len(imports)} 个")
    lines.append("")
    lines.append("### Protocol 清单（自动生成）")
    lines.append("")
    lines.append("分类为人工判定（见正文），方法、实现覆盖与 gate 来自源码扫描；`实现覆盖` 表示该文件内定义了该协议多少个方法，`—` 表示 0。")
    lines.append("")
    lines.append("| 协议 | 分组 | 成员 | capability gate | Dnd2024 | Legacy | Remote |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for protocol in protocols:
        members = list(protocol.methods)
        if protocol.attributes:
            members = [f"属性:{name}" for name in protocol.attributes] + members
        member_text = ", ".join(f"`{name}`" for name in members)
        group = PROTOCOL_GROUPS.get(protocol.name, "未分类")
        gate = CAPABILITY_GATES.get(protocol.name, "—")
        lines.append(
            f"| `{protocol.name}` | {group} | {member_text} | {gate} | "
            f"{coverage(protocol.methods, dnd_methods)} | "
            f"{coverage(protocol.methods, legacy_methods)} | "
            f"{coverage(protocol.methods, remote_methods)} |"
        )
    lines.append("")
    lines.append("### RulesetCapabilities 字段（自动生成）")
    lines.append("")
    lines.append("| 字段 | 默认值 |")
    lines.append("| --- | --- |")
    for name, default in capabilities:
        lines.append(f"| `{name}` | `{default}` |")
    lines.append("")
    lines.append("### Remote JSON RPC operation（自动生成）")
    lines.append("")
    lines.append(", ".join(f"`{op}`" for op in operations))
    lines.append("")
    lines.append("### 核心源码对 dnd2024 的直接 import（自动生成）")
    lines.append("")
    lines.append("| 文件 | 导入目标 |")
    lines.append("| --- | --- |")
    for relative, targets in imports:
        lines.append(f"| `{relative}` | {', '.join(f'`{target}`' for target in targets)} |")
    lines.append("")
    return "\n".join(lines)


def render_document(root: Path, document: str) -> str:
    if BEGIN_MARKER not in document or END_MARKER not in document:
        raise ValueError("ledger document is missing generated-block markers")
    before, rest = document.split(BEGIN_MARKER, 1)
    _, after = rest.split(END_MARKER, 1)
    generated = render_inventory(root).strip("\n")
    return f"{before}{BEGIN_MARKER}\n{generated}\n{END_MARKER}{after}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="update the generated block in the ledger")
    args = parser.parse_args()
    path = ROOT / DOC_PATH
    if args.write:
        document = path.read_text(encoding="utf-8")
        path.write_text(render_document(ROOT, document), encoding="utf-8", newline="\n")
        print(f"updated {DOC_PATH}")
        return 0
    print(render_inventory(ROOT), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
