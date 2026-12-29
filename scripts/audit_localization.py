"""巡检后端用户可见文案的本地化缺口（ADR-0015 §8）。

这个脚本不做一次清账，只做两件事：

1. **机制目录逐文件 ratchet**。`src/engine/` 与 `src/rulesets/` 是机械代码，
   其中的中日文字面量要么是待迁文案、要么是机制表（如 `constants.py` 的关键词
   表）；两者都不许增长，出现新的机械文件也直接失败。
2. **全仓 CJK 字面量按包 ratchet**。`scripts/localization_baseline.json` 记录
   当前数量，只允许减少；完成一处迁移就把基线调低。计数口径是**字面量出现
   次数**，不是行数：按行去重会让结果随 Python 版本变化（3.11 把相邻 f-string
   的每段都报成首行行号），而棘轮必须只受源码影响。

用法::

    python scripts/audit_localization.py                 # PR 门禁：CJK 字面量棘轮
    python scripts/audit_localization.py --strict-parity # 发版门禁：棘轮 + 中英 100% 齐平 + 错误码与静态引用全覆盖（别名 --strict）
    python scripts/audit_localization.py --missing       # 列出待补齐的后端 en / zh-CN 缺译键
    python scripts/audit_localization.py --write-baseline
    # 亦可通过环境变量 DICEFRAME_STRICT_LOCALES=1 启用严格发版模式
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = ROOT / "scripts" / "localization_baseline.json"
BACKEND_LOCALES_DIR = ROOT / "src" / "localization" / "locales"
CORE_BACKEND_LOCALES = ("zh-CN", "en")
_BACKEND_PLACEHOLDER_RE = re.compile(r"%\{([^}]+)\}")
#: 机械目录：这里的 CJK 字面量是本地化回归，不是待翻译文案。
MECHANICS_DIRS = ("src/engine", "src/rulesets")
#: 机械目录里允许出现 CJK 的地方，全部是已登记的语言资源或兼容边界。
_ALLOWED_MECHANICS_PATHS = (
    "src/engine/check_verdict.py",
    "src/engine/intent/locales/",
    "src/engine/language.py",
)


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in text)


def _docstring_ids(tree: ast.AST) -> set[int]:
    """Values that are docstrings, not runtime literals."""

    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def cjk_literals(path: Path) -> list[int]:
    """Runtime string literals containing CJK, one entry per occurrence.

    计数口径是「字面量出现次数」，不是「出现行数」。按行去重会让同一份代码在
    不同解释器上给出不同数字：相邻 f-string 隐式拼接时，3.11 把每个部分都报成
    首行的行号（``set()`` 后少算），3.12+ 按各自行号上报。实测同一棵树在
    3.11 / 3.12 / 3.13 上按行去重分别得到 3046 / 3133 / —，按出现次数都是 4071。
    棘轮必须只受源码影响，否则 3.12+ 的开发者会看到与自身改动无关的红灯。
    """

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)  # 被扫描文件自身的转义告警
        tree = ast.parse(path.read_bytes().decode("utf-8-sig"))
    skip = _docstring_ids(tree)
    lines: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if id(node) in skip or not _has_cjk(node.value):
            continue
        lines.append(node.lineno)
    return sorted(lines)


def _package(rel: str) -> str:
    parts = rel.split("/")
    return "/".join(parts[:3]) if len(parts) > 3 else rel.rsplit("/", 1)[0]


def scan() -> tuple[dict[str, int], dict[str, int]]:
    counts: dict[str, int] = {}
    mechanics: dict[str, int] = {}
    for path in sorted((ROOT / "src").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        count = len(cjk_literals(path))
        if not count:
            continue
        counts[_package(rel)] = counts.get(_package(rel), 0) + count
        if rel.startswith(MECHANICS_DIRS) and not rel.startswith(_ALLOWED_MECHANICS_PATHS):
            mechanics[rel] = count
    return counts, mechanics


def load_baseline() -> dict[str, dict[str, int]]:
    if not BASELINE_PATH.exists():
        return {"packages": {}, "mechanics": {}}
    data = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    return {
        "packages": {str(k): int(v) for k, v in data.get("packages", {}).items()},
        "mechanics": {str(k): int(v) for k, v in data.get("mechanics", {}).items()},
    }


def _flatten_yaml(value: object, *, path_label: str, prefix: str = "") -> tuple[dict[str, str], list[str]]:
    flat: dict[str, str] = {}
    errors: list[str] = []
    if not isinstance(value, dict):
        errors.append(f"{path_label}:{prefix or '<root>'}: expected mapping, got {type(value).__name__}")
        return flat, errors
    if not value:
        errors.append(f"{path_label}:{prefix or '<root>'}: empty mapping is not allowed")
        return flat, errors
    for key, child in value.items():
        full = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(child, dict):
            sub_flat, sub_errors = _flatten_yaml(child, path_label=path_label, prefix=full)
            flat.update(sub_flat)
            errors.extend(sub_errors)
        elif isinstance(child, str):
            if not child.strip():
                errors.append(f"{path_label}:{full}: empty or whitespace string")
            flat[full] = child
        else:
            errors.append(f"{path_label}:{full}: expected non-empty string, got {type(child).__name__}")
    return flat, errors


def _registered_error_codes(src_root: Path) -> set[str]:
    errors_py = src_root / "webui" / "errors.py"
    if not errors_py.is_file():
        return set()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(errors_py.read_bytes().decode("utf-8-sig"))
    for node in tree.body:
        target_id = None
        value_node = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target_id = node.targets[0].id
            value_node = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_id = node.target.id
            value_node = node.value
        if target_id == "ERROR_CODE_MAP" and value_node is not None:
            raw = ast.literal_eval(value_node)
            if isinstance(raw, dict):
                return {str(v) for v in raw.values()}
    return set()


def _literal_t_keys(src_root: Path) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for path in sorted(src_root.rglob("*.py")):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(path.read_bytes().decode("utf-8-sig"))
        local_names = {
            alias.asname or alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module == "src.localization.messages"
            for alias in node.names
            if alias.name == "t"
        }
        if not local_names:
            continue
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in local_names
                and node.args
            ):
                continue
            first = node.args[0]
            branches = [first.body, first.orelse] if isinstance(first, ast.IfExp) else [first]
            for branch in branches:
                if isinstance(branch, ast.Constant) and isinstance(branch.value, str):
                    found.append((f"{path.relative_to(src_root.parent).as_posix()}:{node.lineno}", branch.value))
    return found


def audit_backend_catalog_parity(
    *,
    strict: bool = False,
    locales_dir: Path | None = None,
    check_source_refs: bool | None = None,
) -> tuple[list[str], dict[str, list[str]]]:
    """Validate backend YAML catalogs under ``src/localization/locales/``.

    In PR mode (``strict=False``): each namespace must define at least one core
    locale (``zh-CN`` or ``en``), every leaf must be a non-empty string, and keys
    present in multiple locales must declare identical ``%{placeholder}`` sets.
    In release mode (``strict=True``): ``zh-CN`` and ``en`` must have 100% file
    and key parity across every namespace, and (when scanning the real repo)
    every registered ``ERROR_CODE_MAP`` code and static ``t(...)`` call must
    resolve in both ``zh-CN`` and ``en``.
    """

    import yaml

    root_dir = locales_dir or BACKEND_LOCALES_DIR
    errors: list[str] = []
    gaps: dict[str, list[str]] = {"en": [], "zh-CN": []}
    if not root_dir.is_dir():
        return [f"Missing backend locales directory: {root_dir}"], gaps

    by_namespace: dict[str, dict[str, dict[str, str]]] = {}
    full_keys_by_locale: dict[str, set[str]] = {loc: set() for loc in CORE_BACKEND_LOCALES}
    for path in sorted(root_dir.rglob("*.yml")):
        parts = path.name.split(".")
        if len(parts) != 3:
            errors.append(f"Invalid backend locale filename (expected <module>.<locale>.yml): {path.name}")
            continue
        namespace = ".".join((*path.relative_to(root_dir).parts[:-1], parts[0]))
        locale = parts[1]
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or list(data) != [locale]:
            errors.append(f"{path.name}: top-level key must be [{locale!r}]")
            continue
        entries, flat_errors = _flatten_yaml(data[locale], path_label=f"{namespace}({locale})")
        errors.extend(flat_errors)
        by_namespace.setdefault(namespace, {})[locale] = entries
        if locale in full_keys_by_locale:
            full_keys_by_locale[locale].update(f"{namespace}.{k}" for k in entries)

    for namespace, tables in sorted(by_namespace.items()):
        present_core = [loc for loc in CORE_BACKEND_LOCALES if loc in tables]
        if not present_core:
            errors.append(f"{namespace}: must define at least one core locale ({', '.join(CORE_BACKEND_LOCALES)})")
            continue
        zh_table = tables.get("zh-CN") or {}
        en_table = tables.get("en") or {}
        missing_en = sorted(set(zh_table) - set(en_table))
        missing_zh = sorted(set(en_table) - set(zh_table))
        gaps["en"].extend(f"{namespace}.{k}" for k in missing_en)
        gaps["zh-CN"].extend(f"{namespace}.{k}" for k in missing_zh)
        if strict:
            if "en" not in tables:
                errors.append(f"{namespace}: missing core locale file en")
            elif missing_en:
                errors.append(f"{namespace}: {len(missing_en)} key(s) missing in en: {', '.join(missing_en[:10])}")
            if "zh-CN" not in tables:
                errors.append(f"{namespace}: missing core locale file zh-CN")
            elif missing_zh:
                errors.append(f"{namespace}: {len(missing_zh)} key(s) missing in zh-CN: {', '.join(missing_zh[:10])}")

        # Placeholder parity across every locale that defines the same key.
        all_keys = sorted({k for table in tables.values() for k in table})
        for key in all_keys:
            ref_locale = next((loc for loc in ("en", "zh-CN", *sorted(tables)) if key in tables.get(loc, {})), None)
            if ref_locale is None:
                continue
            expected_ph = set(_BACKEND_PLACEHOLDER_RE.findall(tables[ref_locale][key]))
            for locale, table in tables.items():
                if key not in table or locale == ref_locale:
                    continue
                actual_ph = set(_BACKEND_PLACEHOLDER_RE.findall(table[key]))
                if actual_ph != expected_ph:
                    errors.append(
                        f"{namespace}.{key}: placeholder mismatch between {ref_locale} "
                        f"({sorted(expected_ph)}) and {locale} ({sorted(actual_ph)})"
                    )

    verify_refs = (locales_dir is None) if check_source_refs is None else check_source_refs
    if verify_refs:
        src_root = ROOT / "src"
        registered_codes = _registered_error_codes(src_root)
        if strict:
            for loc in CORE_BACKEND_LOCALES:
                missing_codes = sorted(c for c in registered_codes if f"webui.errors.{c}" not in full_keys_by_locale[loc])
                if missing_codes:
                    errors.append(f"webui.errors ({loc}): missing ERROR_CODE_MAP entries: {', '.join(missing_codes[:10])}")
        else:
            union_keys = full_keys_by_locale["zh-CN"] | full_keys_by_locale["en"]
            missing_codes = sorted(c for c in registered_codes if f"webui.errors.{c}" not in union_keys)
            if missing_codes:
                errors.append(f"webui.errors: ERROR_CODE_MAP entries missing from all core locales: {', '.join(missing_codes[:10])}")

        for where, key in _literal_t_keys(src_root):
            in_loc = {
                loc: any(k == key or k.startswith(f"{key}.") for k in full_keys_by_locale[loc])
                for loc in CORE_BACKEND_LOCALES
            }
            if strict:
                missing_locs = [loc for loc in CORE_BACKEND_LOCALES if not in_loc[loc]]
                if missing_locs:
                    errors.append(f"{where}: `{key}` missing from core locale(s) {', '.join(missing_locs)}")
            elif not any(in_loc.values()):
                errors.append(f"{where}: `{key}` not defined in any core locale")

    return errors, gaps


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backend localization ratchet & catalog parity audit.")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--write-baseline", action="store_true",
        help="Rewrite scripts/localization_baseline.json with current CJK counts.",
    )
    mode_group.add_argument(
        "--strict-parity", "--strict", dest="strict_parity", action="store_true",
        help="Enforce strict zh-CN/en catalog parity, ERROR_CODE_MAP and static t(...) coverage (release gate).",
    )
    mode_group.add_argument(
        "--missing", action="store_true",
        help="List backend catalog keys present in one core locale and pending in the other.",
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = _parse_args(argv)
    if args.missing:
        errors, gaps = audit_backend_catalog_parity(strict=False, check_source_refs=False)
        if errors:
            for err in errors:
                print(f"  - {err}")
            return 1
        for target in ("en", "zh-CN"):
            missing = gaps[target]
            print(f"Backend missing in {target} ({len(missing)}):")
            for key in missing:
                print(f"  {key}")
        return 0

    counts, mechanics = scan()
    total = sum(counts.values())
    if args.write_baseline:
        BASELINE_PATH.write_text(
            json.dumps(
                {
                    "note": (
                        "ADR-0015 §8 ratchet: runtime CJK string literals, counted per "
                        "literal occurrence (not per line). Only decrease."
                    ),
                    "metric": "cjk-literal-occurrences",
                    "packages": dict(sorted(counts.items())),
                    "mechanics": dict(sorted(mechanics.items())),
                    "total": total,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(
            f"wrote {BASELINE_PATH.relative_to(ROOT)}: {len(counts)} packages, "
            f"{len(mechanics)} mechanics files, {total} literals"
        )
        return 0

    baseline = load_baseline()
    problems = 0
    grown_mechanics = {
        name: (baseline["mechanics"].get(name, 0), count)
        for name, count in mechanics.items()
        if count > baseline["mechanics"].get(name, 0)
    }
    grown = {
        name: (baseline["packages"].get(name, 0), count)
        for name, count in counts.items()
        if count > baseline["packages"].get(name, 0)
    }
    print("Backend localisation audit:")
    print(
        f"  runtime CJK literals: now={total} "
        f"baseline={sum(baseline['packages'].values())}"
    )
    for name, (was, now) in sorted(grown_mechanics.items()):
        print(f"  - {name}: {was} -> {now} [mechanics]")
        problems += 1
    for name, (was, now) in sorted(grown.items()):
        print(f"  - {name}: {was} -> {now}")
        problems += 1
    if args.strict_parity or os.environ.get("DICEFRAME_STRICT_LOCALES") == "1":
        parity_errors, _ = audit_backend_catalog_parity(strict=True)
        for err in parity_errors:
            print(f"  - [parity] {err}")
            problems += 1
        if not parity_errors:
            print("  backend catalog core parity (zh-CN == en + error codes + static refs): OK")
    if problems:
        print("Move user-facing text to src/localization/locales/ (or intent/locales/) instead.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))