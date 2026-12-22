#!/usr/bin/env python3
"""半自动 dogfood：起一份干净的本地实例，按固定任务清单计时并记录卡点。

只做「环境 + 任务清单 + 计时/人工记录」，不驱动浏览器（浏览器交互交给测试者）。
日志写在本地且不进仓库。用法：

    python scripts/dev/dogfood_workbench.py --task A
    python scripts/dev/dogfood_workbench.py --task all --out ~/dogfood/mage.md
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
import webbrowser
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.prepare_e2e_data import prepare_e2e_data
from scripts.run_v3_e2e import HOST, PORT, _keep_server_log, _port_is_open, _remove_tree, _wait_until_ready

TASKS: dict[str, tuple[str, str]] = {
    "A": (
        "全新建卡：建一个 1 级法师并进第一幕",
        "观察点：5 秒内是否知道「这是什么 / 下一步做什么」；建卡完成耗时；卡点/犹豫/想放弃的瞬间。",
    ),
    "B": (
        "升级：把一个 3 级角色升到 4 级",
        "观察点：目标等级是否清楚；属性/专长/法术待补选择是否顺畅；升级后是否想回角色卡查看。",
    ),
    "C": (
        "法术：找到一个法术、看懂它并替换已选法术",
        "观察点：法术页停留时间；是否要反复展开/翻页；替换流程是否明确。",
    ),
    "D": (
        "天命骰 + 四格人设：建一个 1 级法师并检查手册",
        "观察点：书签翻页、建议卡、留白与首幕引用是否让人想继续了解角色。",
    ),
}


def _prompt(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def _run_task(code: str, title: str, note: str) -> dict[str, object]:
    print(f"\n=== 任务 {code}：{title} ===")
    print(note)
    _prompt("准备好后按 Enter 开始计时……")
    started = time.monotonic()
    note_text = ""
    while True:
        answer = _prompt("完成/放弃后按 Enter；输入 s 标记「卡住/犹豫」并写备注：")
        if answer.lower() == "s":
            note_text = _prompt("卡在哪里 / 为什么犹豫：")
            continue
        break
    elapsed = round(time.monotonic() - started, 1)
    outcome = _prompt("结果（默认 完成；输入 a 表示 放弃）：")
    finished = outcome.lower() != "a"
    print(f"用时 {elapsed}s，{'完成' if finished else '放弃'}")
    return {
        "code": code,
        "title": title,
        "elapsed": elapsed,
        "finished": finished,
        "note": note_text,
    }


def _write_log(path: Path, rows: list[dict[str, object]], env_note: str) -> None:
    lines = [
        f"# CWB 自测日志 {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
        f"- 环境：{env_note}",
        "- 说明：耗时与卡点由测试者手工记录；仅本地留档，不进仓库。",
        "",
        "| 任务 | 内容 | 耗时(s) | 结果 | 卡点/备注 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        note = str(row.get("note") or "").replace("|", "/").replace("\n", " ")
        lines.append(
            f"| {row['code']} | {row['title']} | {row['elapsed']} | "
            f"{'完成' if row['finished'] else '放弃'} | {note} |"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", default="all", help="A | B | C | D | all（默认 all）")
    parser.add_argument("--out", default="", help="Markdown 日志输出路径（默认 ~/diceframe-dogfood/）")
    parser.add_argument("--url-only", action="store_true", help="只打印任务清单与用法，不启动服务")
    parser.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()

    codes = list(TASKS) if args.task == "all" else [args.task.upper()]
    unknown = [code for code in codes if code not in TASKS]
    if unknown:
        print(f"未知任务：{', '.join(unknown)}（可选 A/B/C/D/all）", file=sys.stderr)
        return 2
    if args.url_only:
        for code in codes:
            title, note = TASKS[code]
            print(f"{code}. {title}\n   {note}")
        return 0

    if _port_is_open():
        print(f"端口 {PORT} 已被占用；请先停掉现有 DiceFrame 实例，或设置 TRPG_E2E_PORT。", file=sys.stderr)
        return 2

    temp_name = Path(tempfile.mkdtemp(prefix="diceframe-dogfood-"))
    server: subprocess.Popen[bytes] | None = None
    env_note = f"临时实例 http://{HOST}:{PORT}（数据目录 {temp_name}，退出后清理）"
    try:
        data_dir = temp_name / "data"
        prepare_e2e_data(data_dir)
        log_file = temp_name / "server.log"
        env = os.environ.copy()
        env["TRPG_DATA_DIR"] = str(data_dir)
        env["DICEFRAME_E2E_DATA_DIR"] = str(data_dir)
        env["TRPG_WEB_PORT"] = str(PORT)
        env["DICEFRAME_ABUSE_WRITE_PER_IP_LIMIT"] = "300"
        with log_file.open("w", encoding="utf-8") as output:
            server = subprocess.Popen(
                [sys.executable, str(ROOT / "web_server.py")],
                cwd=ROOT,
                env=env,
                stdout=output,
                stderr=subprocess.STDOUT,
            )
            _wait_until_ready(server, log_file)
            url = f"http://{HOST}:{PORT}/"
            token_file = data_dir / "access_token.txt"
            print(f"\n干净实例已就绪：{url}")
            if token_file.is_file():
                print(f"访问密码（data/access_token.txt）：{token_file.read_text(encoding='utf-8').strip()}")
            if not args.no_open:
                webbrowser.open(url)

            rows = [_run_task(code, *TASKS[code]) for code in codes]
    finally:
        if server is not None and server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
        try:
            _keep_server_log(temp_name / "server.log")
        except OSError:
            pass
        _remove_tree(temp_name)

    out = Path(args.out) if args.out else Path.home() / "diceframe-dogfood" / (
        f"dogfood-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
    )
    _write_log(out, rows, env_note)
    print(f"\n日志已写入：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
