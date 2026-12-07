"""掷骰的熵只能来自一个地方。

玩家要"自己掷骰"，前提是每个骰值都能追溯到同一个熵入口。一旦某个模块自己
new 一个随机源，那颗骰就游离在审计之外——而且不会报错，只是从"玩家的骰"
悄悄变成"系统的骰"。所以这条守卫看的是**语法结构**而不是字符串：

* ``random.randint(...)`` 这类模块级调用，AST 上是 ``Call(Attribute(Name))``；
* ``from random import SystemRandom`` 是 ``ImportFrom``，``SystemRandom`` 别名再调用是 ``Call``；
* 注释里写"不要构造 SystemRandom()"（``dice_rng.server_rng`` 的说明正是这么写的）
  不会被误伤——字符串匹配做不到这一点。

已知不覆盖：``__import__("random")`` 与 ``getattr(random, "randint")`` 这类
动态反射。它们在这份代码里没有出现，也不该出现；真出现时由 review 拦，而不是
假装守卫能拦。写清楚盲区，比让下一个人以为它滴水不漏要好。
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "src" / "rulesets" / "dnd2024"

#: 不产生骰值的随机：director 的遭遇抽样要的是一份*可播种*的 ``random.Random``
#: 以便确定性测试，换成系统熵反而是退化。按 ``(文件, 违规形态)`` 精确豁免而非整文件
#: 跳过，避免同文件后续误加 ``random.randint()`` 或 ``SystemRandom()`` 逃逸。
#: 新增一条必须说明为什么这颗随机数不是骰子；这份名单只减不增。
#:
#: ``wilderness_turn`` 是本 PR 之后由 main 引入的（#1047）：它和
#: ``wilderness_encounter`` 同族，都是"滚一行表格、抽候选"，不掷 d20。
#: 守卫在 CI 上先红了一次才发现的——这正是它该做的事：每出现一个新的自建
#: 随机源，都要有人回答一次"这是不是骰子"。
ALLOWED_NON_DICE_OFFENCES: dict[str, frozenset[str]] = {
    "director/wilderness_encounter.py": frozenset({"random.Random()"}),
    "director/wilderness_turn.py": frozenset({"random.Random()"}),
}

#: ``random`` 模块上会产生随机值的方法。
_DIRECT_CALLS: frozenset[str] = frozenset({
    "randint", "randrange", "randbytes", "getrandbits",
    "choice", "choices", "sample", "shuffle",
})

#: ``random`` 模块中不允许直接导入的符号（含构造器与采样函数）。
_FORBIDDEN_RANDOM_IMPORTS: frozenset[str] = _DIRECT_CALLS | {"Random", "SystemRandom"}

#: ``secrets`` 模块中可充当掷骰来源的方法。
_SECRETS_CALLS: frozenset[str] = frozenset({
    "randbelow", "randbits", "choice",
})


def _module_aliases(tree: ast.AST, module_name: str) -> set[str]:
    aliases: set[str] = {module_name}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == module_name:
                    aliases.add(alias.asname or alias.name)
    return aliases


def _on_module(node: ast.expr, aliases: set[str]) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in aliases
    )


def _offences(tree: ast.AST) -> list[tuple[int, str]]:
    random_aliases = _module_aliases(tree, "random")
    secrets_aliases = _module_aliases(tree, "secrets")
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "random":
            for alias in node.names:
                if alias.name in _FORBIDDEN_RANDOM_IMPORTS or alias.name == "*":
                    found.append((node.lineno, f"from random import {alias.name}"))
        elif isinstance(node, ast.ImportFrom) and node.module == "secrets":
            for alias in node.names:
                if alias.name in _SECRETS_CALLS or alias.name == "*":
                    found.append((node.lineno, f"from secrets import {alias.name}"))
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if _on_module(func, random_aliases) and func.attr in _FORBIDDEN_RANDOM_IMPORTS:
            found.append((node.lineno, f"random.{func.attr}()"))
        elif _on_module(func, secrets_aliases) and func.attr in _SECRETS_CALLS:
            found.append((node.lineno, f"secrets.{func.attr}()"))
        elif isinstance(func, ast.Name) and func.id == "SystemRandom":
            found.append((node.lineno, "SystemRandom()"))
        elif isinstance(func, ast.Attribute) and func.attr == "SystemRandom":
            found.append((node.lineno, "*.SystemRandom()"))
    return found


def test_dice_entropy_comes_from_one_place() -> None:
    offenders: dict[str, list[tuple[int, str]]] = {}
    for path in sorted(ROOT.rglob("*.py")):
        relative = path.relative_to(ROOT).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:  # pragma: no cover - 语法错误由 ruff 负责
            continue
        allowed = ALLOWED_NON_DICE_OFFENCES.get(relative, frozenset())
        found = [
            (lineno, desc) for lineno, desc in _offences(tree)
            if desc not in allowed
        ]
        if found:
            offenders[relative] = found

    assert offenders == {}, (
        "掷骰的熵只能来自 dice_rng.server_rng() 或调用方注入的 rng。"
        "模块内自建随机源会让这颗骰脱离审计，也让后续接入玩家熵时漏掉它。"
        f"违规位置：{offenders}"
    )


def test_entropy_guard_catches_common_import_and_alias_variants() -> None:
    samples = {
        "from random import randint\nx = randint(1, 20)\n": "from random import randint",
        "import random as r\nx = r.randint(1, 20)\n": "random.randint()",
        "import secrets as s\nx = s.randbelow(20)\n": "secrets.randbelow()",
        "from secrets import choice\nx = choice([1, 2])\n": "from secrets import choice",
    }
    for code, expected in samples.items():
        offences = [desc for _, desc in _offences(ast.parse(code))]
        assert expected in offences, (code, offences)

    docstring_only = '"""不要构造 SystemRandom() 或调用 random.randint(1, 20)。"""\n'
    assert _offences(ast.parse(docstring_only)) == []
