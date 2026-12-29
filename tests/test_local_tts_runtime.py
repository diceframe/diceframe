"""Managed offline TTS runtime (sherpa-onnx) install and probe contract.

These tests never run a real production ``pip install``: installation is driven
through an injected plan that runs a tiny local script, and probing goes through
an injected fake so no wheel or network is required.
"""

from __future__ import annotations

import asyncio
import json
import sys
import sysconfig
import time
from pathlib import Path

import pytest

from src.tts import runtime_install
from src.tts.local_models import LocalKokoroModelManager
from src.tts.runtime_install import (
    InstallPlan,
    LocalTtsRuntimeError,
    LocalTtsRuntimeOwner,
    ProbeOutcome,
    STATE_FAILED,
    STATE_INSTALLING,
    STATE_MISSING,
    STATE_READY,
    STATE_RESTART_REQUIRED,
    STATE_UNUSABLE,
    platform_support,
    redact_secrets,
)


PACKAGE_SCRIPT = """
import pathlib, sys
target = pathlib.Path(sys.argv[1])
version = sys.argv[2] if len(sys.argv) > 2 else "{version}"
(target / "sherpa_onnx").mkdir(parents=True, exist_ok=True)
(target / "sherpa_onnx" / "__init__.py").write_text("", encoding="utf-8")
for name in ("sherpa_onnx", "sherpa_onnx_core"):
    info = target / (name + "-" + version + ".dist-info")
    info.mkdir(parents=True, exist_ok=True)
    (info / "METADATA").write_text("Metadata-Version: 2.1\\nName: " + name + "\\nVersion: " + version + "\\n", encoding="utf-8")
"""


def _package_plan(version: str = runtime_install.PINNED_RUNTIME_VERSION, extra: tuple[str, ...] = ()):
    script = PACKAGE_SCRIPT.format(version=version)

    def build(root: Path, pinned: str) -> InstallPlan:
        staging = root / f".staging-test-{pinned}"
        return InstallPlan(
            command=(sys.executable, "-c", script, str(staging), *extra),
            staging_dir=staging,
            version=pinned,
            timeout=30.0,
        )

    return build


def _sleeping_plan(seconds: float, marker: Path | None = None):
    def build(root: Path, pinned: str) -> InstallPlan:
        staging = root / f".staging-sleep-{pinned}"
        script = f"import time; time.sleep({seconds})"
        if marker is not None:
            script += f"; open({str(marker)!r}, 'w').write('done')"
        return InstallPlan(
            command=(sys.executable, "-c", script),
            staging_dir=staging,
            version=pinned,
            timeout=30.0,
        )

    return build


def _ok_probe(*_args) -> ProbeOutcome:
    return ProbeOutcome(True, "ok", version=runtime_install.PINNED_RUNTIME_VERSION, sample_rate=24000)


#: A stand-in ``sherpa_onnx`` package that satisfies the probe's API surface but
#: never performs inference (no model directory is passed for API-only probes).
_FAKE_RUNTIME_API = """
__version__ = "{version}"

class _Config:
    def __init__(self, *args, **kwargs):
        for key, value in kwargs.items():
            setattr(self, key, value)

class OfflineTts:
    def __init__(self, config):
        self.config = config

    def generate(self, text, sid=0, speed=1.0):
        raise RuntimeError("this fake package cannot synthesize")

OfflineTtsConfig = _Config
OfflineTtsModelConfig = _Config
OfflineTtsKokoroModelConfig = _Config
"""


def _write_runtime_package(root: Path, body: str) -> Path:
    package = root / "sherpa_onnx"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(body, encoding="utf-8")
    return root


def _write_pip_package(staging: Path, version: str) -> None:
    """Materialize what a successful pinned ``pip --target`` run leaves behind."""

    package = staging / "sherpa_onnx"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    for name in ("sherpa_onnx", "sherpa_onnx_core"):
        info = staging / f"{name}-{version}.dist-info"
        info.mkdir(parents=True, exist_ok=True)
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8"
        )


def _publish(owner: LocalTtsRuntimeOwner, directory: Path) -> None:
    owner._write_json_atomic(
        owner.pointer_path,
        {"schema": 1, "version": runtime_install.PINNED_RUNTIME_VERSION, "path": directory.name},
    )


@pytest.fixture(autouse=True)
def _no_environment_runtime(monkeypatch):
    monkeypatch.setattr(runtime_install, "environment_runtime_present", lambda: False)


def _owner(tmp_path: Path, **kwargs) -> LocalTtsRuntimeOwner:
    kwargs.setdefault("plan_builder", _package_plan())
    kwargs.setdefault("probe_fn", _ok_probe)
    return LocalTtsRuntimeOwner(tmp_path / "runtime" / "tts", **kwargs)


# --------------------------------------------------------------------- platform


@pytest.mark.parametrize(
    ("name", "machine", "version", "glibc", "expected"),
    [
        ("win32", "AMD64", (3, 11), None, True),
        ("win32", "ARM64", (3, 12), None, True),
        ("linux", "x86_64", (3, 11), (2, 36), True),
        ("linux", "aarch64", (3, 13), (2, 28), True),
        ("darwin", "arm64", (3, 11), None, True),
        ("darwin", "x86_64", (3, 10), None, True),
        ("win32", "AMD64", (3, 14), None, False),  # no verified cp314 wheel
        ("win32", "AMD64", (3, 9), None, False),
        ("linux", "riscv64", (3, 11), (2, 36), False),
        ("freebsd", "x86_64", (3, 11), None, False),
    ],
)
def test_platform_support_matches_verified_wheels(name, machine, version, glibc, expected):
    support = platform_support(platform_name=name, machine=machine, python_version=version, glibc=glibc)
    assert support.supported is expected


def test_linux_without_glibc_is_unsupported(monkeypatch):
    monkeypatch.setattr(runtime_install, "_glibc_version", lambda: None)
    support = platform_support(platform_name="linux", machine="x86_64", python_version=(3, 12), glibc=None)
    assert support.supported is False


def test_pinned_version_is_exact_and_has_no_upgrade_flag(tmp_path: Path):
    owner = _owner(tmp_path, plan_builder=None)
    plan = owner._build_pip_plan()
    command = plan.command
    assert f"{runtime_install.RUNTIME_PACKAGE}=={runtime_install.PINNED_RUNTIME_VERSION}" in command
    assert f"sherpa-onnx-core=={runtime_install.PINNED_RUNTIME_VERSION}" in command
    assert "--only-binary=:all:" in command
    assert "--upgrade" not in command
    assert "--user" not in command
    target = command[command.index("--target") + 1]
    assert Path(target).parent == owner.root
    assert plan.staging_dir.parent == owner.root


def test_redact_secrets_removes_inline_credentials():
    text = "Looking in indexes: https://user:pa55@proxy.local/simple and https://plain.example/simple"
    cleaned = redact_secrets(text)
    assert "pa55" not in cleaned
    assert "user:" not in cleaned
    assert "plain.example" in cleaned


# ---------------------------------------------------------------------- install


@pytest.mark.asyncio
async def test_install_publishes_pinned_runtime_and_caches_ready_probe(tmp_path: Path):
    calls: list[Path | None] = []

    def probe(runtime_dir, model_dir, timeout):
        calls.append(runtime_dir)
        return _ok_probe()

    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=_package_plan(), probe_fn=probe)

    result = await owner.install()

    assert result["ok"] is True
    assert result["runtime_state"] == STATE_READY
    assert result["runtime_version"] == runtime_install.PINNED_RUNTIME_VERSION
    pointer = owner.read_pointer()
    assert pointer["version"] == runtime_install.PINNED_RUNTIME_VERSION
    active = owner.active_dir()
    assert active is not None and active.name == pointer["path"]
    assert (active / "sherpa_onnx").is_dir()
    # Nothing was installed outside the dedicated runtime root.
    assert sorted(child.name for child in owner.root.iterdir()) == sorted(
        [runtime_install.POINTER_FILE, runtime_install.STATE_FILE, pointer["path"]]
    )
    state = owner.read_install_state()
    assert state["status"] == STATE_READY
    # The staged probe ran inside the staging directory, not the live one.
    assert calls and calls[0] != active

    before = len(calls)
    status = owner.status()
    assert status.state == STATE_READY
    assert len(calls) == before, "status must reuse the cached probe verdict"


@pytest.mark.asyncio
async def test_repeat_install_replaces_runtime_without_leaving_backups(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=_package_plan(), probe_fn=_ok_probe)
    first = await owner.install()
    assert first["ok"] is True
    old_dir = owner.active_dir()

    second = await owner.install()

    assert second["ok"] is True
    assert old_dir is not None
    names = [child.name for child in owner.root.iterdir()]
    assert not [name for name in names if name.startswith((".staging-", ".previous-"))]
    assert [name for name in names if name.startswith(runtime_install.RUNTIME_DIR_PREFIX)] == [old_dir.name]


@pytest.mark.asyncio
async def test_install_rejects_wrong_pinned_version_and_keeps_previous_runtime(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=_package_plan(), probe_fn=_ok_probe)
    await owner.install()
    previous = owner.read_pointer()

    broken = LocalTtsRuntimeOwner(
        tmp_path / "rt",
        plan_builder=_package_plan(version="9.9.9"),
        probe_fn=_ok_probe,
    )
    with pytest.raises(runtime_install.LocalTtsRuntimeError) as excinfo:
        await broken.install()

    assert "9.9.9" in str(excinfo.value)
    assert owner.read_pointer() == previous
    assert owner.active_dir() is not None
    state = owner.read_install_state()
    assert state["status"] == STATE_FAILED
    assert state["active_version"] == runtime_install.PINNED_RUNTIME_VERSION
    assert not [child for child in owner.root.iterdir() if child.name.startswith(".staging-")]


@pytest.mark.asyncio
async def test_half_install_probe_failure_never_switches_pointer(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=_package_plan(), probe_fn=_ok_probe)
    await owner.install()
    previous = owner.read_pointer()

    def broken_probe(runtime_dir, model_dir, timeout):
        return ProbeOutcome(False, "import", error="DLL load failed")

    broken = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=_package_plan(), probe_fn=broken_probe)
    with pytest.raises(LocalTtsRuntimeError) as excinfo:
        await broken.install()

    assert "DLL load failed" in str(excinfo.value)
    assert broken.read_pointer() == previous


@pytest.mark.asyncio
async def test_install_fails_closed_on_unsupported_platform(tmp_path: Path, monkeypatch):
    spawned: list[tuple[str, ...]] = []

    def plan(root: Path, pinned: str) -> InstallPlan:
        spawned.append((pinned,))
        return _package_plan()(root, pinned)

    monkeypatch.setattr(
        runtime_install, "platform_support",
        lambda **_kwargs: runtime_install.PlatformSupport(False, "win32-amd64-cp314", "python-minor"),
    )
    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=plan, probe_fn=_ok_probe)

    with pytest.raises(LocalTtsRuntimeError) as excinfo:
        await owner.install()

    assert "win32-amd64-cp314" in str(excinfo.value)
    assert spawned == []
    assert owner.read_pointer() == {}
    assert owner.read_install_state()["status"] == STATE_FAILED
    assert not (owner.root / f"{runtime_install.RUNTIME_DIR_PREFIX}{runtime_install.PINNED_RUNTIME_VERSION}").exists()


@pytest.mark.asyncio
async def test_install_fails_closed_when_target_is_not_writable(tmp_path: Path):
    (tmp_path / "blocked").write_text("not a directory", encoding="utf-8")
    planned: list[str] = []

    def plan(root: Path, pinned: str) -> InstallPlan:
        planned.append(pinned)
        return _package_plan()(root, pinned)

    owner = LocalTtsRuntimeOwner(tmp_path / "blocked" / "rt", plan_builder=plan, probe_fn=_ok_probe)
    with pytest.raises(LocalTtsRuntimeError):
        await owner.install()
    assert planned == []


@pytest.mark.asyncio
async def test_timeout_kills_installer_and_records_diagnosable_state(tmp_path: Path):
    marker = tmp_path / "installer-finished.txt"
    owner = LocalTtsRuntimeOwner(
        tmp_path / "rt", plan_builder=_sleeping_plan(3.0, marker=marker), probe_fn=_ok_probe,
    )

    started = time.monotonic()
    with pytest.raises(LocalTtsRuntimeError) as excinfo:
        await owner.install(timeout=1.0)
    elapsed = time.monotonic() - started

    assert elapsed < 15
    assert "timed out" in str(excinfo.value).lower() or "超时" in str(excinfo.value)
    state = owner.read_install_state()
    assert state["status"] == STATE_FAILED
    assert state["phase"] in {"install", "cancelled"}
    assert state["installing_pid"] > 0
    assert owner.read_pointer() == {}
    assert owner.installing is False
    # If the installer had survived the timeout it would have written its marker.
    await asyncio.sleep(3.5)
    assert marker.exists() is False


@pytest.mark.asyncio
async def test_shutdown_cancels_running_installer(tmp_path: Path):
    marker = tmp_path / "installer-finished.txt"
    owner = LocalTtsRuntimeOwner(
        tmp_path / "rt", plan_builder=_sleeping_plan(2.0, marker=marker), probe_fn=_ok_probe,
    )
    task = asyncio.create_task(owner.install())
    await asyncio.sleep(0.4)
    assert owner.installing is True

    owner.cancel_install_sync()
    with pytest.raises((asyncio.CancelledError, LocalTtsRuntimeError)):
        await asyncio.wait_for(task, timeout=15)

    assert owner.installing is False
    await asyncio.sleep(2.5)
    assert marker.exists() is False
    assert owner.read_pointer() == {}


@pytest.mark.asyncio
async def test_concurrent_install_requests_run_the_installer_once(tmp_path: Path):
    counter = tmp_path / "spawns.txt"

    def plan(root: Path, pinned: str) -> InstallPlan:
        staging = root / f".staging-once-{pinned}"
        script = (
            "import pathlib, sys\n"
            f"pathlib.Path({str(counter)!r}).open('a').write('x')\n"
            "import time; time.sleep(0.3)\n"
            + PACKAGE_SCRIPT.format(version=pinned).split("\n", 2)[2]
        )
        return InstallPlan((sys.executable, "-c", script, str(staging)), staging, pinned, 30.0)

    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=plan, probe_fn=_ok_probe)

    results = await asyncio.gather(owner.install(), owner.install(), owner.install())

    assert all(result["ok"] for result in results)
    assert counter.read_text(encoding="utf-8") == "x"
    assert results[0]["runtime_version"] == runtime_install.PINNED_RUNTIME_VERSION


@pytest.mark.asyncio
async def test_cancelled_http_wait_does_not_start_a_second_install(tmp_path: Path):
    counter = tmp_path / "spawns.txt"

    def plan(root: Path, pinned: str) -> InstallPlan:
        staging = root / f".staging-cancel-{pinned}"
        script = (
            "import pathlib, sys\n"
            f"pathlib.Path({str(counter)!r}).open('a').write('x')\n"
            "import time; time.sleep(0.6)\n"
            + PACKAGE_SCRIPT.format(version=pinned).split("\n", 2)[2]
        )
        return InstallPlan((sys.executable, "-c", script, str(staging)), staging, pinned, 30.0)

    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=plan, probe_fn=_ok_probe)

    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(owner.install(), timeout=0.2)

    # The installer itself must survive the cancelled waiter and stay single.
    result = await asyncio.wait_for(owner.install(), timeout=20)
    assert result["ok"] is True
    assert counter.read_text(encoding="utf-8") == "x"
    assert owner.installing is False



# ----------------------------------------------------------------------- probe


@pytest.mark.asyncio
async def test_status_without_any_runtime_is_missing_and_probes_nothing(tmp_path: Path):
    def boom(*_args):
        raise AssertionError("no runtime candidate must not spawn a probe")

    owner = LocalTtsRuntimeOwner(tmp_path / "rt", probe_fn=boom)
    status = owner.status()
    assert status.state == STATE_MISSING
    assert status.available is False
    assert status.installable is True


@pytest.mark.asyncio
async def test_installed_runtime_with_broken_import_is_unusable_not_ready(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(
        tmp_path / "rt", plan_builder=_package_plan(),
        probe_fn=lambda *_: ProbeOutcome(False, "import", error="ImportError: libonnxruntime.so"),
    )
    root = owner.version_dir()
    staging = root.parent / ".staging-manual"
    (staging / "sherpa_onnx").mkdir(parents=True)
    staging.rename(root)
    owner._write_json_atomic(
        owner.pointer_path,
        {"schema": 1, "version": runtime_install.PINNED_RUNTIME_VERSION, "path": root.name},
    )

    status = owner.status()

    assert status.state == STATE_UNUSABLE
    assert status.available is False
    assert "libonnxruntime" in status.error


@pytest.mark.asyncio
async def test_stale_worker_generation_reports_restart_required(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=_package_plan(), probe_fn=_ok_probe)
    await owner.install()
    current = owner.generation()

    status = owner.status(worker_generation="sherpa-onnx-old:1")

    assert current
    assert status.state == STATE_RESTART_REQUIRED
    assert status.available is True


@pytest.mark.asyncio
async def test_status_reports_installing_while_installer_runs(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=_sleeping_plan(5), probe_fn=_ok_probe)
    task = asyncio.create_task(owner.install())
    await asyncio.sleep(0.3)

    status = owner.status()
    assert status.state == STATE_INSTALLING
    assert status.installing is True
    assert status.available is False

    owner.cancel_install_sync()
    with pytest.raises((asyncio.CancelledError, LocalTtsRuntimeError)):
        await asyncio.wait_for(task, timeout=15)


def test_worker_command_injects_runtime_before_the_module(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(tmp_path / "rt")
    root = owner.version_dir()
    (root / "sherpa_onnx").mkdir(parents=True)
    owner._write_json_atomic(
        owner.pointer_path,
        {"schema": 1, "version": runtime_install.PINNED_RUNTIME_VERSION, "path": root.name},
    )

    command = owner.worker_command(tmp_path / "model", host="127.0.0.1", port=1234)

    assert command[0] == owner.python
    assert command[1] == "-B"
    assert command[2] == "-c"
    assert command[4] == str(root)
    assert command[5:7] == ["--model-dir", str(tmp_path / "model")]
    assert "--model-dir" in command and str(1234) in command


def test_pointer_outside_root_is_ignored(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(tmp_path / "rt")
    outside = tmp_path / "elsewhere"
    (outside / "sherpa_onnx").mkdir(parents=True)
    owner._write_json_atomic(
        owner.pointer_path,
        {"schema": 1, "version": runtime_install.PINNED_RUNTIME_VERSION, "path": "../elsewhere"},
    )
    assert owner.active_dir() is None
    assert owner.generation() == ""


# -------------------------------------------------------- deployment layouts


def test_runtime_root_lives_in_the_data_dir_not_the_model_or_interpreter_tree(tmp_path: Path):
    data = (tmp_path / "data").resolve()
    models = data / "models" / "tts"

    root = runtime_install.runtime_root(models)

    # Docker mounts ``/app/data`` as a volume and portable packages ship a
    # read-only install tree, so the runtime must live beside the models.
    assert root == data / "runtime" / "tts"
    assert not str(root).startswith(str(models))
    owner = LocalTtsRuntimeOwner(root)
    plan = owner._build_pip_plan()
    target = Path(plan.command[plan.command.index("--target") + 1]).resolve()
    assert target == plan.staging_dir.resolve()
    assert owner.root in target.parents
    for key in ("purelib", "platlib", "scripts", "data"):
        interpreter_path = Path(sysconfig.get_paths()[key]).resolve()
        assert interpreter_path != target.parent, f"install target must not be the interpreter's {key}"


def test_worker_bootstrap_injects_the_runtime_instead_of_pythonpath(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(tmp_path / "rt")
    root = owner.version_dir()
    (root / "sherpa_onnx").mkdir(parents=True)
    _publish(owner, root)

    command = owner.worker_command(tmp_path / "model", host="127.0.0.1", port=1234)

    assert "PYTHONPATH" not in " ".join(command)
    # The embedded Windows Python pins sys.path via its ``._pth`` file and
    # ignores PYTHONPATH, so the runtime is injected in-process before the module.
    assert command[1:3] == ["-B", "-c"]
    assert "sys.path.insert(0, runtime)" in command[3]
    assert command[4] == str(root)


# ------------------------------------------------------------- real probe


@pytest.mark.asyncio
async def test_real_probe_distinguishes_broken_import_missing_api_and_usable(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(tmp_path / "rt")

    broken = _write_runtime_package(tmp_path / "broken", 'raise ImportError("libonnxruntime.so missing")')
    outcome = owner._run_probe(broken, None, 60)
    assert outcome.ok is False
    assert outcome.stage == "import"
    assert "libonnxruntime" in outcome.error

    incomplete = _write_runtime_package(tmp_path / "incomplete", '__version__ = "1.13.8"\n')
    outcome = owner._run_probe(incomplete, None, 60)
    assert outcome.ok is False
    assert outcome.stage == "api"
    assert "missing:" in outcome.error

    usable = _write_runtime_package(
        tmp_path / "usable", _FAKE_RUNTIME_API.format(version=runtime_install.PINNED_RUNTIME_VERSION)
    )
    outcome = owner._run_probe(usable, None, 60)
    assert outcome.ok is True
    assert outcome.stage == "ok"
    assert outcome.version == runtime_install.PINNED_RUNTIME_VERSION


def test_real_probe_is_bounded(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(tmp_path / "rt")
    hanging = _write_runtime_package(tmp_path / "hanging", "import time\ntime.sleep(120)\n")

    started = time.monotonic()
    outcome = owner._run_probe(hanging, None, 0.1)
    elapsed = time.monotonic() - started

    assert outcome.ok is False
    assert outcome.stage == "timeout"
    # ``_run_probe`` clamps the bound to a 5s floor; it never waits for the child.
    assert elapsed < 20


def test_status_uses_the_real_probe_and_reports_the_runtime_version(tmp_path: Path):
    owner = LocalTtsRuntimeOwner(tmp_path / "rt")
    root = owner.version_dir()
    _write_runtime_package(root, _FAKE_RUNTIME_API.format(version=runtime_install.PINNED_RUNTIME_VERSION))
    _publish(owner, root)

    status = owner.status()

    assert status.state == STATE_READY
    assert status.available is True
    assert status.version == runtime_install.PINNED_RUNTIME_VERSION
    assert status.origin == "managed"


def test_environment_runtime_is_probed_once_and_reported_as_environment_origin(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(runtime_install, "environment_runtime_present", lambda: True)
    probed: list[Path | None] = []

    def probe(runtime_dir, model_dir, timeout):
        probed.append(runtime_dir)
        return _ok_probe()

    owner = LocalTtsRuntimeOwner(tmp_path / "rt", probe_fn=probe)

    first = owner.status()
    second = owner.status()

    assert first.state == STATE_READY
    assert first.origin == "environment"
    assert second.origin == "environment"
    assert probed == [None], "a usable environment runtime is probed once, then cached"


# ----------------------------------------------------- install self-checks


@pytest.mark.asyncio
async def test_install_skips_inference_probe_without_downloaded_model(tmp_path: Path):
    model_dirs: list[Path | None] = []

    def probe(runtime_dir, model_dir, timeout):
        model_dirs.append(model_dir)
        return _ok_probe()

    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=_package_plan(), probe_fn=probe)

    await owner.install()
    model = tmp_path / "model"
    model.mkdir()
    await owner.install(model_dir=model)

    assert model_dirs[0] is None
    assert model_dirs[-1] == model


@pytest.mark.asyncio
async def test_install_without_pip_fails_closed_when_direct_wheel_fallback_fails(tmp_path: Path, monkeypatch):
    class _MissingPip:
        returncode = 1
        stdout = ""
        stderr = "No module named pip"

    async def _offline_wheels(*_args, **_kwargs):
        raise RuntimeError("offline mirror error")

    monkeypatch.setattr(runtime_install.subprocess, "run", lambda *_args, **_kwargs: _MissingPip())
    monkeypatch.setattr("src.tts.wheel_installer.install_wheels_direct", _offline_wheels)
    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=None, probe_fn=_ok_probe)

    with pytest.raises(LocalTtsRuntimeError) as excinfo:
        await owner.install()

    assert "offline mirror error" in str(excinfo.value)
    assert owner.read_pointer() == {}
    assert owner.read_install_state()["status"] == STATE_FAILED
    assert not owner.version_dir().exists()


@pytest.mark.asyncio
async def test_installer_diagnostics_redact_credentials(tmp_path: Path):
    def plan(root: Path, pinned: str) -> InstallPlan:
        staging = root / ".staging-secret"
        script = "import sys; sys.stderr.write('Looking in indexes: https://bob:sekret@proxy.local/simple'); raise SystemExit(1)"
        return InstallPlan((sys.executable, "-c", script), staging, pinned, 30.0)

    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=plan, probe_fn=_ok_probe)

    with pytest.raises(LocalTtsRuntimeError) as excinfo:
        await owner.install()

    assert "sekret" not in str(excinfo.value)
    assert "proxy.local" in str(excinfo.value)
    assert "sekret" not in owner.read_install_state()["error"]


@pytest.mark.asyncio
async def test_default_plan_pip_check_does_not_block_the_event_loop(tmp_path: Path, monkeypatch):
    owner = LocalTtsRuntimeOwner(tmp_path / "rt", plan_builder=None, probe_fn=_ok_probe)

    def slow_pip_check() -> None:
        time.sleep(0.6)

    async def fake_spawn(plan: InstallPlan, *, timeout: float) -> None:
        _write_pip_package(plan.staging_dir, plan.version)

    monkeypatch.setattr(owner, "_ensure_pip_available", slow_pip_check)
    monkeypatch.setattr(owner, "_spawn_and_wait", fake_spawn)

    gaps: list[float] = []
    last = time.monotonic()
    done = asyncio.Event()

    async def ticker() -> None:
        nonlocal last
        while not done.is_set():
            await asyncio.sleep(0.02)
            now = time.monotonic()
            gaps.append(now - last)
            last = now

    watcher = asyncio.create_task(ticker())
    try:
        result = await owner.install()
    finally:
        done.set()
        await watcher

    assert result["ok"] is True
    # ``python -m pip --version`` ran off the loop: no stall longer than a tick.
    assert gaps and max(gaps) < 0.4, f"event loop stalled for {max(gaps):.2f}s"


@pytest.mark.asyncio
async def test_manager_install_runtime_skips_inference_until_model_is_installed(tmp_path: Path):
    probed_models: list[Path | None] = []

    def probe(runtime_dir, model_dir, timeout):
        probed_models.append(model_dir)
        return _ok_probe()

    runtime = LocalTtsRuntimeOwner(
        tmp_path / "data" / "runtime" / "tts", plan_builder=_package_plan(), probe_fn=probe,
    )
    manager = LocalKokoroModelManager(tmp_path / "data" / "models" / "tts", runtime=runtime)

    result = await manager.install_runtime()

    assert result["ok"] is True
    assert runtime.root == (tmp_path / "data" / "runtime" / "tts").resolve()
    assert probed_models == [None], "no weights means no inference self-test"

@pytest.mark.asyncio
async def test_status_remains_installable_when_pip_is_missing_on_supported_platform(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(runtime_install, "pip_available", lambda: False)
    owner = LocalTtsRuntimeOwner(tmp_path / "rt", probe_fn=lambda *_: _ok_probe())

    status = owner.status()

    assert status.state == STATE_MISSING
    assert status.installable is True


@pytest.mark.asyncio
async def test_status_marks_runtime_uninstallable_on_unsupported_platform(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        runtime_install,
        "platform_support",
        lambda **_: runtime_install.PlatformSupport(False, "linux-musl-cp311", "libc"),
    )
    owner = LocalTtsRuntimeOwner(tmp_path / "rt", probe_fn=lambda *_: _ok_probe())

    status = owner.status()

    assert status.state == STATE_MISSING
    assert status.installable is False
