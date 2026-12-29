"""Offline stdio contract checks for the optional QQ companion examples."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "plugins" / "examples"


def rpc(plugin, data_dir, *requests):
    env = os.environ.copy()
    env.update(
        PYTHONPATH=str(ROOT),
        PYTHONUTF8="1",
        DICEFRAME_PLUGIN_DATA_DIR=str(data_dir),
        DICEFRAME_DND_RULES_ROOT=str(data_dir),
        TRPG_API_BASE="",
        TRPG_BOT_TOKEN="",
    )
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params})
        for i, (method, params) in enumerate(requests, 1)
    ]
    entry = EXAMPLES / plugin / "main.py"
    bootstrap = (
        "import runpy, sys; sys.path[:0] = sys.argv[1:3]; "
        "runpy.run_path(sys.argv[3], run_name='__main__')"
    )
    result = subprocess.run(
        [sys.executable, "-c", bootstrap, str(ROOT), str(entry.parent), str(entry)],
        input="\n".join(lines) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=15,
        cwd=ROOT,
        env=env,
    )
    assert result.stdout.strip(), result.stderr
    return {row["id"]: row for row in map(json.loads, result.stdout.splitlines())}


@pytest.mark.parametrize(
    ("plugin", "key"),
    [
        ("dnd5e-rules", "tools"),
        ("dnd5e-rules-qq", "bridge_extensions"),
        ("shop-catalog", "bridge_extensions"),
        ("trpg-enhancer", "bridge_extensions"),
    ],
)
def test_examples_initialize_without_local_rule_content(plugin, key, tmp_path):
    response = rpc(plugin, tmp_path, ("initialize", {"protocol_version": 1}))[1]
    assert response["result"][key]
    assert not (tmp_path / "rules.sqlite3").exists()


def test_rule_tool_reports_missing_local_index_without_creating_one(tmp_path):
    response = rpc("dnd5e-rules", tmp_path, ("tool.call", {
        "name": "search_rules", "arguments": {"query": "synthetic"}, "context": {},
    }))[1]
    assert response["result"]["data"] == {"status": "unavailable", "hits": []}
    assert not (tmp_path / "rules.sqlite3").exists()


def test_qq_rules_require_group_mention_and_handle_missing_index(tmp_path):
    def command(mentioned, scope):
        return "bridge.apply", {
            "name": "dnd-rules-command",
            "stage": "before_message",
            "payload": {"kind": "command", "platform": "qq", "scope": scope,
                        "mentioned_bot": mentioned, "text": "/查规 样例术语"},
        }

    responses = rpc("dnd5e-rules-qq", tmp_path, command(False, "group"), command(False, "private"))
    assert not responses[1]["result"]["handled"]
    assert responses[2]["result"]["handled"]
    assert "暂不可用" in str(responses[2]["result"]["outputs"])
    assert not (tmp_path / "rules.sqlite3").exists()
