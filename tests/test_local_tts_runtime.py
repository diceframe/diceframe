"""One-click offline TTS runtime install (sherpa-onnx) contract."""

from __future__ import annotations

import subprocess

import pytest

from src.tts import local_models


def _completed(returncode: int) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout="", stderr="boom" if returncode else "")


def test_install_runtime_success(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return _completed(0)

    monkeypatch.setattr(local_models.subprocess, "run", fake_run)
    monkeypatch.setattr(local_models, "_runtime_install_target", lambda: None)
    monkeypatch.setattr(
        local_models, "check_local_tts_runtime",
        lambda: local_models.LocalTtsRuntimeInfo(available=True, detail="ready"),
    )
    result = local_models.install_local_tts_runtime()
    assert result["ok"] is True
    assert result["runtime_available"] is True
    assert calls[0][:4] == [local_models.sys.executable, "-m", "pip", "install"]
    assert "sherpa-onnx" in calls[0]
    assert "--target" not in calls[0]


def test_install_runtime_docker_targets_vendored_site_packages(monkeypatch, tmp_path):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return _completed(0)

    monkeypatch.setattr(local_models.subprocess, "run", fake_run)
    monkeypatch.setenv("TRPG_INSTALL_MODE", "docker-managed")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setattr(
        local_models, "check_local_tts_runtime",
        lambda: local_models.LocalTtsRuntimeInfo(available=True, detail="ready"),
    )
    local_models.install_local_tts_runtime()
    assert "--target" in calls[0]
    assert calls[0][calls[0].index("--target") + 1] == str(tmp_path)


def test_install_runtime_failure_surfaces(monkeypatch):
    monkeypatch.setattr(local_models.subprocess, "run", lambda *a, **k: _completed(1))
    monkeypatch.setattr(local_models, "_runtime_install_target", lambda: None)
    with pytest.raises(local_models.LocalTtsModelError):
        local_models.install_local_tts_runtime()