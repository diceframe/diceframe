from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

from scripts import start_webui


def test_frontend_built_checks_referenced_v3_assets(monkeypatch, tmp_path: Path):
    static_dir = tmp_path / "static-v3"
    assets_dir = static_dir / "assets"
    assets_dir.mkdir(parents=True)
    index_path = static_dir / "index.html"
    index_path.write_text('<script src="./assets/app.js"></script>', encoding="utf-8")
    (assets_dir / "app.js").touch()
    monkeypatch.setattr(start_webui, "STATIC_DIR", static_dir)
    monkeypatch.setattr(start_webui, "FRONTEND_DIR", tmp_path / "frontend-v3")
    monkeypatch.setattr(start_webui, "_frontend_source_mtime", lambda: 0.0)

    assert start_webui.frontend_built()

    (assets_dir / "app.js").unlink()
    assert not start_webui.frontend_built()


def test_ensure_frontend_repairs_an_incomplete_node_modules(monkeypatch, tmp_path: Path):
    frontend_dir = tmp_path / "frontend-v3"
    (frontend_dir / "node_modules").mkdir(parents=True)
    monkeypatch.setattr(start_webui, "FRONTEND_DIR", frontend_dir)
    monkeypatch.setattr(start_webui, "frontend_built", lambda: False)
    monkeypatch.setattr(start_webui.shutil, "which", lambda name: "npm.cmd")

    commands: list[list[str]] = []
    monkeypatch.setattr(
        start_webui,
        "run",
        lambda command, cwd: commands.append(command) or 0,
    )

    assert start_webui.ensure_frontend() == 0
    assert commands == [
        ["npm.cmd", "ci", "--legacy-peer-deps", "--include=dev"],
        ["npm.cmd", "run", "build"],
    ]


def test_ensure_frontend_repairs_missing_declared_package(monkeypatch, tmp_path: Path):
    frontend_dir = tmp_path / "frontend-v3"
    bin_dir = frontend_dir / "node_modules" / ".bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "vue-tsc.cmd").touch()
    (bin_dir / "vite.cmd").touch()
    (frontend_dir / "package.json").write_text(
        '{"dependencies": {"driver.js": "^1.0.0"}}',
        encoding="utf-8",
    )
    monkeypatch.setattr(start_webui, "FRONTEND_DIR", frontend_dir)
    monkeypatch.setattr(start_webui, "frontend_built", lambda: False)
    monkeypatch.setattr(start_webui.shutil, "which", lambda name: "npm.cmd")

    commands: list[list[str]] = []
    monkeypatch.setattr(
        start_webui,
        "run",
        lambda command, cwd: commands.append(command) or 0,
    )

    assert start_webui.ensure_frontend() == 0
    assert commands == [
        ["npm.cmd", "ci", "--legacy-peer-deps", "--include=dev"],
        ["npm.cmd", "run", "build"],
    ]
